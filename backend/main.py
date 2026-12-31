import asyncio
import json
import os
import queue
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .auth import (
    check_login_rate_limit,
    clear_login_failures,
    create_session_token,
    get_env_admin_password,
    hash_password,
    is_admin_configured,
    is_auth_enabled,
    record_login_failure,
    require_admin,
    verify_admin_credentials,
)
from .data_utils import (
    ALLOWED_TABLES,
    compute_active_days,
    compute_invalid_2h_starts,
    format_slot_label,
    get_or_create_settings,
    is_faculty_slot_available,
    load_entities_dict,
    parse_and_validate_csv,
    parse_faculty_availability,
    run_precheck,
    seed_from_csv_if_empty,
    split_csv_list,
)
from .db import (
    AdminAccount,
    Course,
    Faculty,
    Lab,
    Room,
    SessionLocal,
    Subject,
    TimetableAssignment,
    TimetableVersion,
    get_db,
    init_db,
)
from .excel_export import build_row_timeline, generate_excel_bytes
from .solver import solve_timetable_ortools

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
SAMPLES_DIR = os.path.join(DATA_DIR, "samples")
DIST_DIR = os.path.join(BASE_DIR, "dist")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


# --- In-memory solver job registry ---
class SolverJob:
    def __init__(self, job_id: str, mode: str, label: str):
        self.job_id = job_id
        self.mode = mode
        self.label = label
        self.cancel_event = threading.Event()
        self.accept_best_event = threading.Event()
        self.log_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self.logs: List[str] = []
        self.status = "running"  # running | completed | failed | cancelled
        self.version_id: Optional[int] = None
        self.error: str = ""

    def emit_log(self, msg: str) -> None:
        self.logs.append(msg)
        self.log_queue.put({"type": "log", "message": msg})

    def emit_progress(self, solutions: int, objective: int, elapsed: float) -> None:
        self.log_queue.put({
            "type": "progress",
            "solutions": solutions,
            "objective": objective,
            "elapsed": round(elapsed, 1),
        })

    def finish(
        self,
        status_val: str,
        version_id: Optional[int] = None,
        error: str = "",
        metrics: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.status = status_val
        self.version_id = version_id
        self.error = error
        self.log_queue.put({
            "type": "done",
            "status": status_val,
            "version_id": version_id,
            "error": error,
            "metrics": metrics or {},
        })
        self.log_queue.put(None)


_jobs_lock = threading.Lock()
_active_jobs: Dict[str, SolverJob] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as db:
        seed_from_csv_if_empty(db, DATA_DIR)
    yield


app = FastAPI(title="Quantum Scheduler API", version="6.0.0", lifespan=lifespan)

raw_origins = os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:8000,http://127.0.0.1:3000")
allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# --- Pydantic Schemas ---
class AuthPasswordPayload(BaseModel):
    password: str = Field(..., min_length=4, max_length=128)


class SlotItem(BaseModel):
    start: str = Field(..., min_length=4, max_length=5)
    end: str = Field(..., min_length=4, max_length=5)
    label: Optional[str] = None


class BreakItem(BaseModel):
    after_slot: int = Field(..., ge=0, le=20)
    name: str = Field(..., min_length=1, max_length=60)
    start: str = Field(..., min_length=4, max_length=5)
    end: str = Field(..., min_length=4, max_length=5)
    label: Optional[str] = None


class SettingsPayload(BaseModel):
    working_days: List[str] = Field(..., min_length=1)
    saturday_mode: str = Field(..., pattern="^(Off|Half Day|Full Day)$")
    slots: List[SlotItem] = Field(..., min_length=1, max_length=14)
    breaks: List[BreakItem] = Field(default_factory=list, max_length=8)
    solver_time_limit: int = Field(120, ge=10, le=600)
    max_classes_per_day_faculty: int = Field(5, ge=1, le=12)
    max_classes_per_week_faculty: int = Field(25, ge=1, le=60)
    max_lab_hours_per_day_course: int = Field(3, ge=0, le=10)
    max_daily_lectures_per_subject: int = Field(1, ge=1, le=6)
    max_gap_hours_per_day_course: int = Field(1, ge=0, le=6)
    min_classes_per_day_course: int = Field(1, ge=0, le=6)


class SolverStartPayload(BaseModel):
    mode: str = Field("compact", pattern="^(compact|flexible)$")
    label: Optional[str] = Field(None, max_length=160)


class VersionUpdatePayload(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[str] = Field(None, pattern="^(Draft|Published)$")


class FacultyAvailabilityPayload(BaseModel):
    mode: str = Field("default", pattern="^(default|custom)$")
    faculty_type: str = Field("Regular", pattern="^(Regular|Visiting)$")
    earliest_slot: int = Field(0, ge=0, le=20)
    latest_slot: Optional[int] = Field(None, ge=0, le=20)
    unavailable_days: List[str] = Field(default_factory=list)
    unavailable_slots: Dict[str, List[int]] = Field(default_factory=dict)


class MovePreviewPayload(BaseModel):
    assignment_id: int
    target_day: int = Field(..., ge=0, le=6)
    target_slot: int = Field(..., ge=0, le=20)
    view_kind: str = Field("course", pattern="^(course|faculty|lab)$")
    entity_id: str = Field(..., min_length=1, max_length=100)


class MoveExecutePayload(MovePreviewPayload):
    force: bool = False


# --- Public Health Route ---
@app.get("/api/health")
def health_check():
    return {"status": "ok", "version": "6.0.0"}


# --- Auth Routes ---
@app.get("/api/auth/status")
def auth_status(request: Request, db: Session = Depends(get_db)):
    from .auth import extract_bearer_token, verify_session_token

    enabled = is_auth_enabled()
    configured = is_admin_configured(db)
    if not enabled:
        return {
            "auth_enabled": False,
            "configured": configured,
            "env_managed": bool(get_env_admin_password()),
            "authenticated": True,
            "username": "admin",
        }
    token = extract_bearer_token(request)
    payload = verify_session_token(token or "")
    return {
        "auth_enabled": True,
        "configured": configured,
        "env_managed": bool(get_env_admin_password()),
        "authenticated": payload is not None,
        "username": payload.get("sub") if payload else None,
    }


@app.post("/api/auth/setup")
def auth_setup(body: AuthPasswordPayload, db: Session = Depends(get_db)):
    if is_admin_configured(db):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin password is already configured.",
        )
    account = AdminAccount(id=1, username="admin", password_hash=hash_password(body.password))
    db.add(account)
    db.commit()
    token = create_session_token("admin")
    return {"token": token, "username": "admin"}


@app.post("/api/auth/login")
def auth_login(body: AuthPasswordPayload, request: Request, db: Session = Depends(get_db)):
    if not is_admin_configured(db):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin password has not been set up yet.",
        )
    client_ip = request.client.host if request.client else "unknown"
    check_login_rate_limit(client_ip)
    if not verify_admin_credentials(db, body.password):
        record_login_failure(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin password.",
        )
    clear_login_failures(client_ip)
    token = create_session_token("admin")
    return {"token": token, "username": "admin"}


@app.post("/api/auth/logout")
def auth_logout():
    return {"ok": True}


# --- Entity Data & CRUD Routes ---
def _validate_table_name(table_name: str) -> str:
    if table_name not in ALLOWED_TABLES:
        raise HTTPException(status_code=400, detail=f"Invalid table '{table_name}'.")
    return table_name


@app.get("/api/data/{table_name}", dependencies=[Depends(require_admin)])
def get_table_data(table_name: str, db: Session = Depends(get_db)):
    table = _validate_table_name(table_name)
    return load_entities_dict(db)[table]


@app.post("/api/data/{table_name}", dependencies=[Depends(require_admin)])
def create_row(table_name: str, payload: Dict[str, Any], db: Session = Depends(get_db)):
    table = _validate_table_name(table_name)
    try:
        if table == "courses":
            cid = str(payload.get("course_id", "")).strip()
            cname = str(payload.get("course_name", "")).strip()
            if not cid or not cname:
                raise HTTPException(400, "course_id and course_name are required.")
            if db.query(Course).filter(Course.course_id == cid).first():
                raise HTTPException(409, f"Course '{cid}' already exists.")
            db.add(Course(course_id=cid, course_name=cname))

        elif table == "subjects":
            cid = str(payload.get("course_id", "")).strip()
            sid = str(payload.get("subject_id", "")).strip()
            sname = str(payload.get("subject_name", "")).strip()
            if not cid or not sid or not sname:
                raise HTTPException(400, "course_id, subject_id, and subject_name are required.")
            if not db.query(Course).filter(Course.course_id == cid).first():
                raise HTTPException(400, f"Course '{cid}' does not exist.")
            if db.query(Subject).filter(Subject.course_id == cid, Subject.subject_id == sid).first():
                raise HTTPException(409, f"Subject '{sid}' already exists for course '{cid}'.")
            db.add(Subject(
                course_id=cid,
                subject_id=sid,
                subject_name=sname,
                lecture_hours=max(0, int(payload.get("lecture_hours", 0))),
                lab_hours=max(0, int(payload.get("lab_hours", 0))),
                is_elective=str(payload.get("is_elective", "N")).strip().upper() or "N",
                elective_group=str(payload.get("elective_group", "")).strip(),
                is_core="Y" if str(payload.get("is_core", "N")).strip().upper() == "Y" else "N",
            ))

        elif table == "faculty":
            fid = str(payload.get("faculty_id", "")).strip()
            fname = str(payload.get("faculty_name", "")).strip()
            subs = ", ".join(split_csv_list(payload.get("subjects", "")))
            if not fid or not fname:
                raise HTTPException(400, "faculty_id and faculty_name are required.")
            if db.query(Faculty).filter(Faculty.faculty_id == fid).first():
                raise HTTPException(409, f"Faculty '{fid}' already exists.")
            db.add(Faculty(faculty_id=fid, faculty_name=fname, subjects=subs))

        elif table == "rooms":
            rid = str(payload.get("room_id", "")).strip()
            if not rid:
                raise HTTPException(400, "room_id is required.")
            if db.query(Room).filter(Room.room_id == rid).first():
                raise HTTPException(409, f"Room '{rid}' already exists.")
            db.add(Room(
                room_id=rid,
                capacity=max(1, int(payload.get("capacity", 40))),
                course_id=str(payload.get("course_id", "")).strip(),
            ))

        elif table == "labs":
            lid = str(payload.get("lab_id", "")).strip()
            if not lid:
                raise HTTPException(400, "lab_id is required.")
            if db.query(Lab).filter(Lab.lab_id == lid).first():
                raise HTTPException(409, f"Lab '{lid}' already exists.")
            db.add(Lab(
                lab_id=lid,
                subject_id=", ".join(split_csv_list(payload.get("subject_id", ""))),
                capacity=max(1, int(payload.get("capacity", 40))),
            ))

        db.commit()
        return {"ok": True, "rows": load_entities_dict(db)[table]}
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(400, f"Could not create record: {exc}")


@app.put("/api/data/{table_name}", dependencies=[Depends(require_admin)])
def update_row(table_name: str, payload: Dict[str, Any], db: Session = Depends(get_db)):
    table = _validate_table_name(table_name)
    try:
        if table == "courses":
            cid = str(payload.get("course_id", "")).strip()
            row = db.query(Course).filter(Course.course_id == cid).first()
            if not row:
                raise HTTPException(404, f"Course '{cid}' not found.")
            row.course_name = str(payload.get("course_name", row.course_name)).strip()

        elif table == "subjects":
            cid = str(payload.get("course_id", "")).strip()
            sid = str(payload.get("subject_id", "")).strip()
            row = db.query(Subject).filter(Subject.course_id == cid, Subject.subject_id == sid).first()
            if not row:
                raise HTTPException(404, f"Subject '{sid}' in '{cid}' not found.")
            row.subject_name = str(payload.get("subject_name", row.subject_name)).strip()
            row.lecture_hours = max(0, int(payload.get("lecture_hours", row.lecture_hours)))
            row.lab_hours = max(0, int(payload.get("lab_hours", row.lab_hours)))
            row.is_elective = str(payload.get("is_elective", row.is_elective)).strip().upper() or "N"
            row.elective_group = str(payload.get("elective_group", row.elective_group)).strip()
            row.is_core = "Y" if str(payload.get("is_core", getattr(row, "is_core", "N"))).strip().upper() == "Y" else "N"

        elif table == "faculty":
            fid = str(payload.get("faculty_id", "")).strip()
            row = db.query(Faculty).filter(Faculty.faculty_id == fid).first()
            if not row:
                raise HTTPException(404, f"Faculty '{fid}' not found.")
            row.faculty_name = str(payload.get("faculty_name", row.faculty_name)).strip()
            row.subjects = ", ".join(split_csv_list(payload.get("subjects", row.subjects)))

        elif table == "rooms":
            rid = str(payload.get("room_id", "")).strip()
            row = db.query(Room).filter(Room.room_id == rid).first()
            if not row:
                raise HTTPException(404, f"Room '{rid}' not found.")
            row.capacity = max(1, int(payload.get("capacity", row.capacity)))
            row.course_id = str(payload.get("course_id", "")).strip()

        elif table == "labs":
            lid = str(payload.get("lab_id", "")).strip()
            row = db.query(Lab).filter(Lab.lab_id == lid).first()
            if not row:
                raise HTTPException(404, f"Lab '{lid}' not found.")
            row.subject_id = ", ".join(split_csv_list(payload.get("subject_id", row.subject_id)))
            row.capacity = max(1, int(payload.get("capacity", row.capacity)))

        db.commit()
        return {"ok": True, "rows": load_entities_dict(db)[table]}
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(400, f"Could not update record: {exc}")


@app.delete("/api/data/{table_name}", dependencies=[Depends(require_admin)])
def delete_row(table_name: str, request: Request, db: Session = Depends(get_db)):
    table = _validate_table_name(table_name)
    qp = request.query_params
    if table == "courses":
        cid = qp.get("course_id", "").strip()
        row = db.query(Course).filter(Course.course_id == cid).first()
    elif table == "subjects":
        cid = qp.get("course_id", "").strip()
        sid = qp.get("subject_id", "").strip()
        row = db.query(Subject).filter(Subject.course_id == cid, Subject.subject_id == sid).first()
    elif table == "faculty":
        fid = qp.get("faculty_id", "").strip()
        row = db.query(Faculty).filter(Faculty.faculty_id == fid).first()
    elif table == "rooms":
        rid = qp.get("room_id", "").strip()
        row = db.query(Room).filter(Room.room_id == rid).first()
    else:
        lid = qp.get("lab_id", "").strip()
        row = db.query(Lab).filter(Lab.lab_id == lid).first()

    if not row:
        raise HTTPException(404, "Record not found.")
    db.delete(row)
    db.commit()
    return {"ok": True, "rows": load_entities_dict(db)[table]}


@app.put("/api/faculty/{faculty_id}/availability", dependencies=[Depends(require_admin)])
def update_faculty_availability(
    faculty_id: str,
    body: FacultyAvailabilityPayload,
    db: Session = Depends(get_db),
):
    row = db.query(Faculty).filter(Faculty.faculty_id == faculty_id.strip()).first()
    if not row:
        raise HTTPException(404, f"Faculty '{faculty_id}' not found.")
    if body.mode == "default":
        row.availability_json = ""
    else:
        if body.latest_slot is not None and body.latest_slot < body.earliest_slot:
            raise HTTPException(400, "Latest available slot cannot be earlier than earliest available slot.")
        normalized = parse_faculty_availability(body.model_dump())
        row.availability_json = json.dumps(normalized)
    db.commit()
    return {
        "ok": True,
        "faculty_id": row.faculty_id,
        "availability": parse_faculty_availability(row.availability_json),
        "rows": load_entities_dict(db)["faculty"],
    }


# --- CSV Dry-Run Preview & Import ---
@app.post("/api/upload/{table_name}/preview", dependencies=[Depends(require_admin)])
async def preview_csv_upload(table_name: str, file: UploadFile = File(...)):
    table = _validate_table_name(table_name)
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "CSV file exceeds 5 MB limit.")
    return parse_and_validate_csv(table, raw)


@app.post("/api/upload/{table_name}", dependencies=[Depends(require_admin)])
async def upload_csv(table_name: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    table = _validate_table_name(table_name)
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "CSV file exceeds 5 MB limit.")
    parsed = parse_and_validate_csv(table, raw)
    if parsed["errors"]:
        raise HTTPException(400, "; ".join(parsed["errors"]))

    model_map = {
        "courses": Course,
        "subjects": Subject,
        "faculty": Faculty,
        "rooms": Room,
        "labs": Lab,
    }
    model = model_map[table]
    try:
        saved_fac_avail = {}
        saved_sub_core = {}
        if table == "faculty":
            saved_fac_avail = {f.faculty_id: f.availability_json for f in db.query(Faculty).all() if f.availability_json}
        elif table == "subjects":
            saved_sub_core = {
                (s.course_id, s.subject_id): getattr(s, "is_core", "N") or "N"
                for s in db.query(Subject).all()
            }

        db.query(model).delete()
        rows_to_insert = parsed["valid_rows"]
        if table == "subjects":
            valid_cids = {c.course_id for c in db.query(Course).all()}
            filtered = [r for r in rows_to_insert if r["course_id"] in valid_cids]
            dropped = len(rows_to_insert) - len(filtered)
            if dropped > 0:
                parsed["warnings"].append(
                    f"Excluded {dropped} subject row(s) referencing courses not yet in Courses table."
                )
            has_core_col = b"is_core" in raw.splitlines()[0].lower() if raw else False
            for r in filtered:
                if not has_core_col and (r["course_id"], r["subject_id"]) in saved_sub_core:
                    r["is_core"] = saved_sub_core[(r["course_id"], r["subject_id"])]
            rows_to_insert = filtered
        elif table == "faculty":
            for r in rows_to_insert:
                if r["faculty_id"] in saved_fac_avail:
                    r["availability_json"] = saved_fac_avail[r["faculty_id"]]

        for row in rows_to_insert:
            db.add(model(**row))
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(400, f"Database import failed: {exc}")

    return {
        "ok": True,
        "imported": len(rows_to_insert),
        "skipped": len(parsed["skipped_rows"]),
        "warnings": parsed["warnings"],
        "rows": load_entities_dict(db)[table],
    }


@app.get("/api/samples/{table_name}")
def download_sample_csv(table_name: str):
    table = _validate_table_name(table_name)
    base_real = os.path.realpath(SAMPLES_DIR)
    candidate = os.path.realpath(os.path.join(SAMPLES_DIR, f"{table}.csv"))
    if not candidate.startswith(base_real + os.sep) or not os.path.exists(candidate):
        raise HTTPException(404, "Sample CSV not found.")
    return FileResponse(candidate, filename=f"{table}.csv", media_type="text/csv")


# --- Pre-Check & Settings ---
@app.get("/api/precheck", dependencies=[Depends(require_admin)])
def get_precheck(db: Session = Depends(get_db)):
    entities = load_entities_dict(db)
    settings = get_or_create_settings(db).to_dict()
    return run_precheck(entities, settings)


@app.get("/api/settings", dependencies=[Depends(require_admin)])
def get_settings(db: Session = Depends(get_db)):
    return get_or_create_settings(db).to_dict()


@app.put("/api/settings", dependencies=[Depends(require_admin)])
def update_settings(body: SettingsPayload, db: Session = Depends(get_db)):
    allowed_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"}
    days = [d for d in body.working_days if d in allowed_days]
    if not days:
        raise HTTPException(400, "At least one valid working day is required.")

    slots_out = []
    for idx, sl in enumerate(body.slots):
        slots_out.append({
            "index": idx,
            "start": sl.start,
            "end": sl.end,
            "label": (sl.label or format_slot_label(sl.start, sl.end)).strip(),
        })

    breaks_out = []
    for br in body.breaks:
        if br.after_slot > len(slots_out):
            raise HTTPException(400, f"Break '{br.name}' references slot #{br.after_slot}, which exceeds {len(slots_out)} slots.")
        breaks_out.append({
            "after_slot": br.after_slot,
            "name": br.name.strip(),
            "start": br.start,
            "end": br.end,
            "label": (br.label or format_slot_label(br.start, br.end)).strip(),
        })

    s = get_or_create_settings(db)
    s.working_days_json = json.dumps(days)
    s.saturday_mode = body.saturday_mode
    s.slots_json = json.dumps(slots_out)
    s.breaks_json = json.dumps(breaks_out)
    s.solver_time_limit = body.solver_time_limit
    s.max_classes_per_day_faculty = body.max_classes_per_day_faculty
    s.max_classes_per_week_faculty = body.max_classes_per_week_faculty
    s.max_lab_hours_per_day_course = body.max_lab_hours_per_day_course
    s.max_daily_lectures_per_subject = body.max_daily_lectures_per_subject
    s.max_gap_hours_per_day_course = body.max_gap_hours_per_day_course
    s.min_classes_per_day_course = body.min_classes_per_day_course
    db.commit()
    db.refresh(s)
    return s.to_dict()


# --- In-Process Async Solver & SSE Streaming ---
def _run_solver_job(job: SolverJob, entities: Dict[str, Any], settings: Dict[str, Any]) -> None:
    try:
        result = solve_timetable_ortools(
            entities=entities,
            settings=settings,
            mode=job.mode,
            log_fn=job.emit_log,
            cancel_event=job.cancel_event,
            accept_best_event=job.accept_best_event,
            progress_fn=job.emit_progress,
        )
        if result["cancelled"]:
            job.finish("cancelled", error=result["error"])
            return
        if not result["success"]:
            job.finish("failed", error=result["error"], metrics=result.get("metrics"))
            return

        metrics = result.get("metrics") or {}
        effective_mode = metrics.get("effective_mode", job.mode)

        with SessionLocal() as db:
            count = db.query(TimetableVersion).count()
            mode_tag = (
                "Best-Effort"
                if effective_mode == "best_effort"
                else effective_mode.title()
            )
            label = job.label or f"Schedule #{count + 1} ({mode_tag})"
            ver = TimetableVersion(
                label=label,
                status="Draft",
                mode=effective_mode,
                settings_snapshot_json=json.dumps(settings),
                workload_report_json=json.dumps(result["workload_report"]),
                metrics_json=json.dumps(metrics),
                entities_snapshot_json=json.dumps(entities),
                solver_logs="\n".join(job.logs),
            )
            db.add(ver)
            db.flush()
            for a in result["assignments"]:
                db.add(TimetableAssignment(version_id=ver.id, **a))
            db.commit()
            version_id = ver.id

        job.emit_log(f"Saved snapshot '{label}' (ID #{version_id}).")
        job.finish("completed", version_id=version_id, metrics=metrics)
    except Exception as exc:
        job.emit_log(f"Unexpected solver error: {exc}")
        job.finish("failed", error=str(exc))


@app.post("/api/solver/start", dependencies=[Depends(require_admin)])
def start_solver(body: SolverStartPayload, db: Session = Depends(get_db)):
    with _jobs_lock:
        if any(j.status == "running" for j in _active_jobs.values()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A timetable generation job is already running. Wait for it to finish or cancel it first.",
            )
        # Prune oldest completed jobs to prevent unbounded memory growth
        finished_ids = [jid for jid, j in _active_jobs.items() if j.status != "running"]
        while len(finished_ids) > 20:
            _active_jobs.pop(finished_ids.pop(0), None)

        entities = load_entities_dict(db)
        settings = get_or_create_settings(db).to_dict()
        job_id = uuid.uuid4().hex[:12]
        job = SolverJob(job_id=job_id, mode=body.mode, label=(body.label or "").strip())
        _active_jobs[job_id] = job

    t = threading.Thread(target=_run_solver_job, args=(job, entities, settings), daemon=True)
    t.start()
    return {"job_id": job_id, "status": "running"}


@app.get("/api/solver/stream/{job_id}", dependencies=[Depends(require_admin)])
async def stream_solver_logs(job_id: str):
    with _jobs_lock:
        job = _active_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Solver job not found.")

    async def event_gen():
        loop = asyncio.get_running_loop()
        while True:
            try:
                item = await loop.run_in_executor(None, lambda: job.log_queue.get(timeout=1.0))
            except queue.Empty:
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/solver/cancel/{job_id}", dependencies=[Depends(require_admin)])
def cancel_solver(job_id: str):
    with _jobs_lock:
        job = _active_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Solver job not found.")
    job.cancel_event.set()
    return {"ok": True, "job_id": job_id}


@app.post("/api/solver/stop-and-save/{job_id}", dependencies=[Depends(require_admin)])
def stop_and_save_solver(job_id: str):
    with _jobs_lock:
        job = _active_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Solver job not found.")
    job.accept_best_event.set()
    return {"ok": True, "job_id": job_id}


# --- Saved Timetable Versions & Color-Formatted Excel Exports ---
def _serialize_version_summary(v: TimetableVersion) -> Dict[str, Any]:
    return {
        "id": v.id,
        "label": v.label,
        "status": v.status,
        "mode": v.mode,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "metrics": json.loads(v.metrics_json or "{}"),
        "workload_report": json.loads(v.workload_report_json or "[]"),
    }


@app.get("/api/versions", dependencies=[Depends(require_admin)])
def list_versions(db: Session = Depends(get_db)):
    versions = db.query(TimetableVersion).order_by(TimetableVersion.created_at.desc()).all()
    return [_serialize_version_summary(v) for v in versions]


@app.get("/api/versions/{version_id}", dependencies=[Depends(require_admin)])
def get_version_detail(version_id: int, db: Session = Depends(get_db)):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    settings = json.loads(v.settings_snapshot_json)
    entities = json.loads(v.entities_snapshot_json) if v.entities_snapshot_json else load_entities_dict(db)
    assignments = [
        {
            "id": a.id,
            "course_id": a.course_id,
            "subject_id": a.subject_id,
            "faculty_id": a.faculty_id,
            "day_index": a.day_index,
            "slot_index": a.slot_index,
            "duration": a.duration,
            "location_id": a.location_id,
            "session_type": a.session_type,
        }
        for a in v.assignments
    ]
    active_days, _ = compute_active_days(settings)
    return {
        **_serialize_version_summary(v),
        "settings": settings,
        "entities": entities,
        "active_days": active_days,
        "timeline": build_row_timeline(settings),
        "assignments": assignments,
        "solver_logs": v.solver_logs,
    }


def _evaluate_move_or_swap(
    version: TimetableVersion,
    entities: Dict[str, Any],
    settings: Dict[str, Any],
    payload: MovePreviewPayload,
    db: Session,
) -> Dict[str, Any]:
    """Validate dragging an assignment to (target_day, target_slot) in the current view."""
    all_a = list(version.assignments)
    src = next((a for a in all_a if a.id == payload.assignment_id), None)
    if not src:
        raise HTTPException(404, "Source class session not found.")

    active_days, sat_slot_limit = compute_active_days(settings)
    slots = settings.get("slots", [])
    num_slots = len(slots)
    if payload.target_day < 0 or payload.target_day >= len(active_days):
        raise HTTPException(400, "Invalid target day.")

    invalid_2h = compute_invalid_2h_starts(settings)
    course_name = {c["course_id"]: c["course_name"] for c in entities.get("courses", [])}
    fac_name = {f["faculty_id"]: f["faculty_name"] for f in entities.get("faculty", [])}
    sub_name = {(s["course_id"], s["subject_id"]): s["subject_name"] for s in entities.get("subjects", [])}

    # Prefer live DB faculty availability so visiting/commuter timing updates apply immediately
    fac_avail_map = {
        f.faculty_id: parse_faculty_availability(f.availability_json)
        for f in db.query(Faculty).all()
    }

    def slot_label(s_idx: int) -> str:
        if 0 <= s_idx < num_slots:
            return slots[s_idx].get("label") or f"Slot {s_idx + 1}"
        return f"Slot {s_idx + 1}"

    def desc(a: TimetableAssignment) -> str:
        sn = sub_name.get((a.course_id, a.subject_id), a.subject_id)
        return f"{sn} ({a.course_id}, {fac_name.get(a.faculty_id, a.faculty_id)}, @{a.location_id})"

    def matches_view(a: TimetableAssignment) -> bool:
        if payload.view_kind == "course":
            return a.course_id == payload.entity_id
        if payload.view_kind == "faculty":
            return a.faculty_id == payload.entity_id
        return "Lab" in a.session_type and a.location_id == payload.entity_id

    # Locate optional target session to swap within the same active view grid
    swap_target = None
    for a in all_a:
        if a.id == src.id or not matches_view(a):
            continue
        if a.day_index == payload.target_day and a.slot_index <= payload.target_slot < a.slot_index + a.duration:
            swap_target = a
            break

    # No-op drop back on itself
    if src.day_index == payload.target_day and src.slot_index == payload.target_slot:
        return {
            "action": "noop",
            "can_apply": True,
            "hard_conflicts": [],
            "warnings": [],
            "source_summary": desc(src),
            "target_summary": None,
            "target_slot_label": f"{active_days[payload.target_day]} · {slot_label(payload.target_slot)}",
            "swap_target_id": None,
        }

    src_new_day, src_new_slot = payload.target_day, payload.target_slot
    tgt_new_day, tgt_new_slot = src.day_index, src.slot_index

    hard_conflicts: List[str] = []
    warnings: List[str] = []

    planned = [(src, src_new_day, src_new_slot)]
    if swap_target is not None:
        planned.append((swap_target, tgt_new_day, tgt_new_slot))

    moved_ids = {p[0].id for p in planned}
    unaffected = [a for a in all_a if a.id not in moved_ids]

    def day_cap(d_idx: int) -> int:
        if sat_slot_limit > 0 and active_days[d_idx] == "Saturday":
            return sat_slot_limit
        return num_slots

    def overlaps(slot_a: int, dur_a: int, slot_b: int, dur_b: int) -> bool:
        return not (slot_a + dur_a <= slot_b or slot_b + dur_b <= slot_a)

    # 1. Bounds, break crossing & faculty availability checks
    for item, nd, ns in planned:
        d_name = active_days[nd]
        cap = day_cap(nd)
        if ns < 0 or ns + item.duration > cap:
            hard_conflicts.append(
                f"Time boundary: {desc(item)} ({item.duration}h) does not fit starting at {d_name} {slot_label(ns)}."
            )
            continue
        if item.duration == 2 and ns in invalid_2h:
            hard_conflicts.append(
                f"Break overlap: 2-hour lab {desc(item)} cannot cross a break starting at {d_name} {slot_label(ns)}."
            )
        avail = fac_avail_map.get(item.faculty_id)
        for off in range(item.duration):
            if not is_faculty_slot_available(avail, d_name, ns + off):
                ftype = (avail or {}).get("faculty_type", "Regular")
                hard_conflicts.append(
                    f"Faculty unavailable ({ftype}): {fac_name.get(item.faculty_id, item.faculty_id)} is marked unavailable on {d_name} at {slot_label(ns + off)}."
                )

    # 2. Clashes against unaffected sessions
    for item, nd, ns in planned:
        d_name = active_days[nd]
        for other in unaffected:
            if other.day_index != nd:
                continue
            if not overlaps(ns, item.duration, other.slot_index, other.duration):
                continue
            if other.faculty_id == item.faculty_id:
                hard_conflicts.append(
                    f"Faculty clash: {fac_name.get(item.faculty_id, item.faculty_id)} is already teaching {desc(other)} on {d_name} at {slot_label(other.slot_index)}."
                )
            if other.course_id == item.course_id:
                hard_conflicts.append(
                    f"Course clash: {course_name.get(item.course_id, item.course_id)} already has {desc(other)} on {d_name} at {slot_label(other.slot_index)}."
                )
            if other.location_id == item.location_id:
                hard_conflicts.append(
                    f"Room/Lab clash: @{item.location_id} is occupied by {desc(other)} on {d_name} at {slot_label(other.slot_index)}."
                )

    # 3. Clash between swapped pair itself (possible if durations differ, e.g., 2h <-> 1h)
    if swap_target is not None:
        if src_new_day == tgt_new_day and overlaps(src_new_slot, src.duration, tgt_new_slot, swap_target.duration):
            hard_conflicts.append(
                f"Overlap during swap: {desc(src)} ({src.duration}h) overlaps {desc(swap_target)} ({swap_target.duration}h)."
            )

    # 4. Soft warnings: faculty daily load & duplicate lecture on same day
    max_fac_day = int(settings.get("max_classes_per_day_faculty", 5))
    max_lec_sub = int(settings.get("max_daily_lectures_per_subject", 1))
    projected = unaffected + [
        # lightweight proxy objects for warning math
        type("P", (), {
            "course_id": a.course_id,
            "subject_id": a.subject_id,
            "faculty_id": a.faculty_id,
            "day_index": nd,
            "duration": a.duration,
            "session_type": a.session_type,
        })()
        for a, nd, _ in planned
    ]
    checked_fac_days = set()
    checked_cs_days = set()
    for item, nd, _ in planned:
        if (item.faculty_id, nd) not in checked_fac_days:
            checked_fac_days.add((item.faculty_id, nd))
            total_h = sum(x.duration for x in projected if x.faculty_id == item.faculty_id and x.day_index == nd)
            if total_h > max_fac_day:
                warnings.append(
                    f"Faculty daily load: {fac_name.get(item.faculty_id, item.faculty_id)} would teach {total_h} hrs on {active_days[nd]} (limit {max_fac_day})."
                )
        if item.session_type == "Lecture" and (item.course_id, item.subject_id, nd) not in checked_cs_days:
            checked_cs_days.add((item.course_id, item.subject_id, nd))
            cnt = sum(
                1 for x in projected
                if x.course_id == item.course_id and x.subject_id == item.subject_id and x.day_index == nd and x.session_type == "Lecture"
            )
            if cnt > max_lec_sub:
                warnings.append(
                    f"Multiple lectures: {sub_name.get((item.course_id, item.subject_id), item.subject_id)} ({item.course_id}) would occur {cnt} times on {active_days[nd]}."
                )

    return {
        "action": "swap" if swap_target is not None else "move",
        "can_apply": len(hard_conflicts) == 0,
        "hard_conflicts": hard_conflicts,
        "warnings": warnings,
        "source_summary": desc(src),
        "target_summary": desc(swap_target) if swap_target is not None else None,
        "target_slot_label": f"{active_days[payload.target_day]} · {slot_label(payload.target_slot)}",
        "swap_target_id": swap_target.id if swap_target is not None else None,
    }


@app.post("/api/versions/{version_id}/move-preview", dependencies=[Depends(require_admin)])
def preview_move_assignment(
    version_id: int,
    body: MovePreviewPayload,
    db: Session = Depends(get_db),
):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    settings = json.loads(v.settings_snapshot_json)
    entities = json.loads(v.entities_snapshot_json) if v.entities_snapshot_json else load_entities_dict(db)
    return _evaluate_move_or_swap(v, entities, settings, body, db)


@app.post("/api/versions/{version_id}/move", dependencies=[Depends(require_admin)])
def apply_move_assignment(
    version_id: int,
    body: MoveExecutePayload,
    db: Session = Depends(get_db),
):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    settings = json.loads(v.settings_snapshot_json)
    entities = json.loads(v.entities_snapshot_json) if v.entities_snapshot_json else load_entities_dict(db)
    check = _evaluate_move_or_swap(v, entities, settings, body, db)

    if check["action"] == "noop":
        return {"ok": True, "check": check}
    if not check["can_apply"] and not body.force:
        raise HTTPException(status_code=409, detail=json.dumps(check))

    src = db.query(TimetableAssignment).filter(
        TimetableAssignment.id == body.assignment_id,
        TimetableAssignment.version_id == version_id,
    ).first()
    if not src:
        raise HTTPException(404, "Source assignment not found.")

    old_day, old_slot = src.day_index, src.slot_index
    swap_id = check["swap_target_id"]
    if swap_id is not None:
        tgt = db.query(TimetableAssignment).filter(
            TimetableAssignment.id == swap_id,
            TimetableAssignment.version_id == version_id,
        ).first()
        if tgt:
            tgt.day_index = old_day
            tgt.slot_index = old_slot

    src.day_index = body.target_day
    src.slot_index = body.target_slot
    db.commit()
    return {"ok": True, "check": check}


@app.patch("/api/versions/{version_id}", dependencies=[Depends(require_admin)])
def update_version(version_id: int, body: VersionUpdatePayload, db: Session = Depends(get_db)):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    if body.label is not None:
        cleaned = body.label.strip()
        if not cleaned:
            raise HTTPException(400, "Version label cannot be empty.")
        v.label = cleaned
    if body.status is not None:
        v.status = body.status
    db.commit()
    db.refresh(v)
    return _serialize_version_summary(v)


@app.delete("/api/versions/{version_id}", dependencies=[Depends(require_admin)])
def delete_version(version_id: int, db: Session = Depends(get_db)):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    db.delete(v)
    db.commit()
    return {"ok": True}


@app.post("/api/versions/{version_id}/restore", dependencies=[Depends(require_admin)])
def restore_version_settings(version_id: int, db: Session = Depends(get_db)):
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")
    snap = json.loads(v.settings_snapshot_json)
    s = get_or_create_settings(db)
    s.working_days_json = json.dumps(snap.get("working_days", []))
    s.saturday_mode = snap.get("saturday_mode", "Off")
    s.slots_json = json.dumps(snap.get("slots", []))
    s.breaks_json = json.dumps(snap.get("breaks", []))
    s.solver_time_limit = int(snap.get("solver_time_limit", 120))
    s.max_classes_per_day_faculty = int(snap.get("max_classes_per_day_faculty", 5))
    s.max_classes_per_week_faculty = int(snap.get("max_classes_per_week_faculty", 25))
    s.max_lab_hours_per_day_course = int(snap.get("max_lab_hours_per_day_course", 3))
    s.max_daily_lectures_per_subject = int(snap.get("max_daily_lectures_per_subject", 1))
    s.max_gap_hours_per_day_course = int(snap.get("max_gap_hours_per_day_course", 1))
    s.min_classes_per_day_course = int(snap.get("min_classes_per_day_course", 1))
    db.commit()
    return {"ok": True, "settings": s.to_dict()}


@app.get("/api/versions/{version_id}/export/{kind}", dependencies=[Depends(require_admin)])
def export_version_excel(version_id: int, kind: str, db: Session = Depends(get_db)):
    if kind not in ("course", "faculty", "lab"):
        raise HTTPException(400, "Export kind must be course, faculty, or lab.")
    v = db.query(TimetableVersion).filter(TimetableVersion.id == version_id).first()
    if not v:
        raise HTTPException(404, "Version not found.")

    settings = json.loads(v.settings_snapshot_json)
    entities = json.loads(v.entities_snapshot_json) if v.entities_snapshot_json else load_entities_dict(db)
    assignments = [
        {
            "course_id": a.course_id,
            "subject_id": a.subject_id,
            "faculty_id": a.faculty_id,
            "day_index": a.day_index,
            "slot_index": a.slot_index,
            "duration": a.duration,
            "location_id": a.location_id,
            "session_type": a.session_type,
        }
        for a in v.assignments
    ]
    xlsx_bytes = generate_excel_bytes(kind, entities, settings, assignments)
    filename = f"{kind}_timetable_v{v.id}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Static SPA Serving (for Docker / Render / Railway single-service deploy) ---
if os.path.isdir(os.path.join(DIST_DIR, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST_DIR, "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "API route not found.")
    if os.path.isdir(DIST_DIR):
        base_real = os.path.realpath(DIST_DIR)
        candidate = os.path.realpath(os.path.join(DIST_DIR, full_path))
        if candidate.startswith(base_real + os.sep) and os.path.isfile(candidate):
            return FileResponse(candidate)
        index_path = os.path.join(DIST_DIR, "index.html")
        if os.path.isfile(index_path):
            return FileResponse(index_path)
    return JSONResponse({"message": "Quantum Scheduler API is running. Build frontend to serve UI."})
