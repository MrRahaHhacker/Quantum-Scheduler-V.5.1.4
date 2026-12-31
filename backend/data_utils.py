import csv
import io
import json
import os
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from .db import AppSettings, Course, DEFAULT_SETTINGS, Faculty, Lab, Room, Subject

REQUIRED_COLUMNS: Dict[str, List[str]] = {
    "courses": ["course_id", "course_name"],
    "subjects": ["subject_id", "subject_name", "course_id", "lecture_hours", "lab_hours"],
    "faculty": ["faculty_id", "faculty_name", "subjects"],
    "rooms": ["room_id", "capacity"],
    "labs": ["lab_id", "subject_id", "capacity"],
}

ALLOWED_TABLES = set(REQUIRED_COLUMNS.keys())


def split_csv_list(raw: Any) -> List[str]:
    if raw is None:
        return []
    return [item.strip() for item in str(raw).split(",") if item.strip()]


def parse_non_neg_int(raw: Any, default: int = 0) -> int:
    try:
        val = int(float(str(raw).strip()))
        return val if val >= 0 else default
    except Exception:
        return default


def format_slot_label(start: str, end: str) -> str:
    """Convert 24h HH:MM times into readable HH:MM - HH:MM labels matching legacy Excel output."""
    def fmt(t: str) -> str:
        t = (t or "").strip()
        if ":" not in t:
            return t
        hh_s, mm_s = t.split(":", 1)
        try:
            hh = int(hh_s)
            mm = int(mm_s)
            if hh > 12:
                hh -= 12
            elif hh == 0:
                hh = 12
            return f"{hh:02d}:{mm:02d}"
        except Exception:
            return t

    return f"{fmt(start)} - {fmt(end)}"


def parse_and_validate_csv(table_name: str, raw_bytes: bytes) -> Dict[str, Any]:
    if table_name not in ALLOWED_TABLES:
        raise ValueError(f"Unsupported table '{table_name}'.")

    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {
            "table": table_name,
            "valid_rows": [],
            "skipped_rows": [],
            "warnings": ["CSV file is empty or missing header row."],
            "errors": ["Missing CSV header row."],
        }

    headers = [h.strip() for h in reader.fieldnames if h is not None]
    missing = [col for col in REQUIRED_COLUMNS[table_name] if col not in headers]
    if missing:
        return {
            "table": table_name,
            "valid_rows": [],
            "skipped_rows": [],
            "warnings": [],
            "errors": [f"Missing required column(s): {', '.join(missing)}"],
        }

    valid_rows: List[Dict[str, Any]] = []
    skipped_rows: List[Dict[str, Any]] = []
    warnings: List[str] = []
    seen_keys = set()
    trimmed_count = 0

    for line_no, raw_row in enumerate(reader, start=2):
        row = {k.strip(): (v if v is not None else "") for k, v in raw_row.items() if k is not None}

        if table_name == "courses":
            cid_raw = row.get("course_id", "")
            cname_raw = row.get("course_name", "")
            cid = cid_raw.strip()
            cname = cname_raw.strip()
            if cid != cid_raw or cname != cname_raw:
                trimmed_count += 1
            if not cid or cid.startswith("##"):
                skipped_rows.append({"line": line_no, "reason": "Empty or comment row", "raw": cid})
                continue
            if cid in seen_keys:
                skipped_rows.append({"line": line_no, "reason": f"Duplicate course_id '{cid}'", "raw": cid})
                warnings.append(f"Line {line_no}: duplicate course_id '{cid}' removed.")
                continue
            seen_keys.add(cid)
            valid_rows.append({"course_id": cid, "course_name": cname or cid})

        elif table_name == "subjects":
            sid_raw = row.get("subject_id", "")
            sname_raw = row.get("subject_name", "")
            cid_raw = row.get("course_id", "")
            sid, sname, cid = sid_raw.strip(), sname_raw.strip(), cid_raw.strip()
            if sid != sid_raw or sname != sname_raw or cid != cid_raw:
                trimmed_count += 1
            if not sid or sid.startswith("##") or not cid:
                skipped_rows.append({"line": line_no, "reason": "Comment or incomplete row", "raw": sid or "(blank)"})
                continue
            key = (cid, sid)
            if key in seen_keys:
                skipped_rows.append({"line": line_no, "reason": f"Duplicate ({cid}, {sid})", "raw": sid})
                warnings.append(f"Line {line_no}: duplicate subject '{sid}' for course '{cid}' removed.")
                continue
            seen_keys.add(key)
            valid_rows.append({
                "course_id": cid,
                "subject_id": sid,
                "subject_name": sname or sid,
                "lecture_hours": parse_non_neg_int(row.get("lecture_hours", 0)),
                "lab_hours": parse_non_neg_int(row.get("lab_hours", 0)),
                "is_elective": (row.get("is_elective", "N") or "N").strip().upper() or "N",
                "elective_group": (row.get("elective_group", "") or "").strip(),
                "is_core": "Y" if (row.get("is_core", "N") or "N").strip().upper() == "Y" else "N",
            })

        elif table_name == "faculty":
            fid_raw = row.get("faculty_id", "")
            fname_raw = row.get("faculty_name", "")
            fid, fname = fid_raw.strip(), fname_raw.strip()
            subs = ", ".join(split_csv_list(row.get("subjects", "")))
            if fid != fid_raw or fname != fname_raw:
                trimmed_count += 1
            if not fid or fid.startswith("##"):
                skipped_rows.append({"line": line_no, "reason": "Empty or comment row", "raw": fid})
                continue
            if fid in seen_keys:
                skipped_rows.append({"line": line_no, "reason": f"Duplicate faculty_id '{fid}'", "raw": fid})
                warnings.append(f"Line {line_no}: duplicate faculty_id '{fid}' removed.")
                continue
            seen_keys.add(fid)
            valid_rows.append({"faculty_id": fid, "faculty_name": fname or fid, "subjects": subs})

        elif table_name == "rooms":
            rid_raw = row.get("room_id", "")
            cid_raw = row.get("course_id", "")
            rid, cid = rid_raw.strip(), cid_raw.strip()
            if rid != rid_raw or cid != cid_raw:
                trimmed_count += 1
            if not rid or rid.startswith("##"):
                skipped_rows.append({"line": line_no, "reason": "Empty or comment row", "raw": rid})
                continue
            if rid in seen_keys:
                skipped_rows.append({"line": line_no, "reason": f"Duplicate room_id '{rid}'", "raw": rid})
                warnings.append(f"Line {line_no}: duplicate room_id '{rid}' removed.")
                continue
            seen_keys.add(rid)
            valid_rows.append({
                "room_id": rid,
                "capacity": parse_non_neg_int(row.get("capacity", 40), default=40) or 40,
                "course_id": cid,
            })

        elif table_name == "labs":
            lid_raw = row.get("lab_id", "")
            lid = lid_raw.strip()
            sids = ", ".join(split_csv_list(row.get("subject_id", "")))
            if lid != lid_raw:
                trimmed_count += 1
            if not lid or lid.startswith("##"):
                skipped_rows.append({"line": line_no, "reason": "Empty or comment row", "raw": lid})
                continue
            if lid in seen_keys:
                skipped_rows.append({"line": line_no, "reason": f"Duplicate lab_id '{lid}'", "raw": lid})
                warnings.append(f"Line {line_no}: duplicate lab_id '{lid}' removed.")
                continue
            seen_keys.add(lid)
            valid_rows.append({
                "lab_id": lid,
                "subject_id": sids,
                "capacity": parse_non_neg_int(row.get("capacity", 40), default=40) or 40,
            })

    if trimmed_count > 0:
        warnings.append(f"Trimmed leading/trailing whitespace in {trimmed_count} row(s).")
    if skipped_rows:
        warnings.append(f"Skipped {len(skipped_rows)} comment, blank, or duplicate row(s).")

    return {
        "table": table_name,
        "valid_rows": valid_rows,
        "skipped_rows": skipped_rows,
        "warnings": warnings,
        "errors": [],
    }


def get_or_create_settings(db: Session) -> AppSettings:
    s = db.query(AppSettings).filter(AppSettings.id == 1).first()
    if not s:
        import json
        s = AppSettings(
            id=1,
            working_days_json=json.dumps(DEFAULT_SETTINGS["working_days"]),
            saturday_mode=DEFAULT_SETTINGS["saturday_mode"],
            slots_json=json.dumps(DEFAULT_SETTINGS["slots"]),
            breaks_json=json.dumps(DEFAULT_SETTINGS["breaks"]),
            solver_time_limit=DEFAULT_SETTINGS["solver_time_limit"],
            max_classes_per_day_faculty=DEFAULT_SETTINGS["max_classes_per_day_faculty"],
            max_classes_per_week_faculty=DEFAULT_SETTINGS["max_classes_per_week_faculty"],
            max_lab_hours_per_day_course=DEFAULT_SETTINGS["max_lab_hours_per_day_course"],
            max_daily_lectures_per_subject=DEFAULT_SETTINGS["max_daily_lectures_per_subject"],
            max_gap_hours_per_day_course=DEFAULT_SETTINGS["max_gap_hours_per_day_course"],
            min_classes_per_day_course=DEFAULT_SETTINGS["min_classes_per_day_course"],
        )
        db.add(s)
        db.commit()
        db.refresh(s)
    return s


def parse_faculty_availability(raw: Any) -> Dict[str, Any]:
    """Normalize per-faculty availability JSON. Missing/empty defaults to all days and slots."""
    base = {
        "mode": "default",
        "faculty_type": "Regular",
        "earliest_slot": 0,
        "latest_slot": None,
        "unavailable_days": [],
        "unavailable_slots": {},
    }
    if not raw:
        return base
    try:
        data = raw if isinstance(raw, dict) else json.loads(str(raw))
        if not isinstance(data, dict):
            return base
    except Exception:
        return base

    mode = "custom" if data.get("mode") == "custom" else "default"
    fac_type = "Visiting" if data.get("faculty_type") == "Visiting" else "Regular"
    earliest = max(0, parse_non_neg_int(data.get("earliest_slot", 0), 0))
    latest_raw = data.get("latest_slot")
    latest: Optional[int] = None
    if latest_raw is not None and str(latest_raw).strip() != "":
        latest = max(0, parse_non_neg_int(latest_raw, 0))
    unavail_days = [str(d).strip() for d in (data.get("unavailable_days") or []) if str(d).strip()]
    unavail_slots_clean: Dict[str, List[int]] = {}
    for day_key, slot_list in (data.get("unavailable_slots") or {}).items():
        if isinstance(slot_list, list):
            unavail_slots_clean[str(day_key).strip()] = sorted({
                int(s) for s in slot_list if isinstance(s, int) or str(s).isdigit()
            })

    return {
        "mode": mode,
        "faculty_type": fac_type,
        "earliest_slot": earliest,
        "latest_slot": latest,
        "unavailable_days": unavail_days,
        "unavailable_slots": unavail_slots_clean,
    }


def is_faculty_slot_available(availability: Optional[Dict[str, Any]], day_name: str, slot_index: int) -> bool:
    """Return True if a faculty member can teach at (day_name, slot_index)."""
    if not availability or availability.get("mode") != "custom":
        return True
    if day_name in (availability.get("unavailable_days") or []):
        return False
    earliest = int(availability.get("earliest_slot") or 0)
    if slot_index < earliest:
        return False
    latest = availability.get("latest_slot")
    if latest is not None and slot_index > int(latest):
        return False
    blocked = (availability.get("unavailable_slots") or {}).get(day_name) or []
    if slot_index in blocked:
        return False
    return True


def count_faculty_available_slots(availability: Optional[Dict[str, Any]], settings: Dict[str, Any]) -> int:
    active_days, sat_slot_limit = compute_active_days(settings)
    num_slots = len(settings.get("slots", []))
    total = 0
    for day_name in active_days:
        cap = sat_slot_limit if (sat_slot_limit > 0 and day_name == "Saturday") else num_slots
        for s in range(cap):
            if is_faculty_slot_available(availability, day_name, s):
                total += 1
    return total


def load_entities_dict(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    courses = [{"course_id": c.course_id, "course_name": c.course_name} for c in db.query(Course).order_by(Course.course_id).all()]
    subjects = [
        {
            "course_id": s.course_id,
            "subject_id": s.subject_id,
            "subject_name": s.subject_name,
            "lecture_hours": s.lecture_hours,
            "lab_hours": s.lab_hours,
            "is_elective": s.is_elective,
            "elective_group": s.elective_group,
            "is_core": getattr(s, "is_core", "N") or "N",
        }
        for s in db.query(Subject).order_by(Subject.course_id, Subject.subject_id).all()
    ]
    faculty = [
        {
            "faculty_id": f.faculty_id,
            "faculty_name": f.faculty_name,
            "subjects": f.subjects,
            "availability": parse_faculty_availability(f.availability_json),
        }
        for f in db.query(Faculty).order_by(Faculty.faculty_id).all()
    ]
    rooms = [{"room_id": r.room_id, "capacity": r.capacity, "course_id": r.course_id or ""} for r in db.query(Room).order_by(Room.room_id).all()]
    labs = [{"lab_id": l.lab_id, "subject_id": l.subject_id, "capacity": l.capacity} for l in db.query(Lab).order_by(Lab.lab_id).all()]
    return {
        "courses": courses,
        "subjects": subjects,
        "faculty": faculty,
        "rooms": rooms,
        "labs": labs,
    }


def seed_from_csv_if_empty(db: Session, data_dir: str = "data") -> None:
    get_or_create_settings(db)
    if db.query(Course).count() > 0:
        return

    for table_name, model in [
        ("courses", Course),
        ("subjects", Subject),
        ("faculty", Faculty),
        ("rooms", Room),
        ("labs", Lab),
    ]:
        path = os.path.join(data_dir, f"{table_name}.csv")
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            parsed = parse_and_validate_csv(table_name, f.read())
        if parsed["errors"]:
            continue
        if table_name == "subjects":
            valid_course_ids = {c.course_id for c in db.query(Course).all()}
            rows = [r for r in parsed["valid_rows"] if r["course_id"] in valid_course_ids]
        else:
            rows = parsed["valid_rows"]
        for row in rows:
            db.add(model(**row))
        db.commit()


def compute_active_days(settings: Dict[str, Any]) -> Tuple[List[str], int]:
    """Return ordered working days and Saturday slot cap (0 = full, >0 = half-day limit)."""
    ordered_week = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    selected = set(settings.get("working_days", ordered_week[:5]))
    sat_mode = settings.get("saturday_mode", "Off")
    if sat_mode == "Off":
        selected.discard("Saturday")
    elif sat_mode in ("Half Day", "Full Day"):
        selected.add("Saturday")
    days = [d for d in ordered_week if d in selected]
    if not days:
        days = ordered_week[:5]
    total_slots = len(settings.get("slots", []))
    sat_slot_limit = (total_slots + 1) // 2 if sat_mode == "Half Day" and "Saturday" in days else 0
    return days, sat_slot_limit


def compute_invalid_2h_starts(settings: Dict[str, Any]) -> set:
    """Any 2-hour lab cannot cross a break or run past the end of the day."""
    slots = settings.get("slots", [])
    breaks = settings.get("breaks", [])
    num_slots = len(slots)
    invalid = {num_slots - 1} if num_slots > 0 else set()
    for br in breaks:
        after_slot = parse_non_neg_int(br.get("after_slot", 0))
        # Break placed after 1-indexed slot N prevents a 2H lab starting at 0-indexed slot N-1
        if 1 <= after_slot < num_slots:
            invalid.add(after_slot - 1)
    return invalid


def run_precheck(entities: Dict[str, List[Dict[str, Any]]], settings: Dict[str, Any]) -> Dict[str, Any]:
    """Fast validation & workload analysis before starting OR-Tools."""
    courses = entities["courses"]
    subjects = entities["subjects"]
    faculty = entities["faculty"]
    rooms = entities["rooms"]
    labs = entities["labs"]

    active_days, sat_slot_limit = compute_active_days(settings)
    num_slots = len(settings.get("slots", []))
    weekly_slots_per_course = len(active_days) * num_slots - (
        (num_slots - sat_slot_limit) if sat_slot_limit > 0 else 0
    )

    blockers: List[str] = []
    warnings: List[str] = []
    faculty_est_hours: Dict[str, float] = defaultdict(float)
    faculty_subjects_map = {f["faculty_id"]: set(split_csv_list(f["subjects"])) for f in faculty}
    lab_subjects_map = {l["lab_id"]: set(split_csv_list(l["subject_id"])) for l in labs}
    course_ids = {c["course_id"] for c in courses}

    if not courses:
        blockers.append("No courses found. Add or upload courses first.")
    if not subjects:
        blockers.append("No subjects found. Add or upload subjects first.")
    if not faculty:
        blockers.append("No faculty found. Add or upload faculty first.")
    if not rooms:
        blockers.append("No classrooms found. Add or upload classrooms first.")
    if num_slots == 0:
        blockers.append("No daily time slots configured in Settings.")

    course_hours: Dict[str, int] = defaultdict(int)
    total_required_hours = 0

    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        if cid not in course_ids:
            blockers.append(f"Subject '{sid}' references unknown course '{cid}'.")
        lec = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        tot = lec + lab_h
        course_hours[cid] += tot
        total_required_hours += tot

        possible_fac = [fid for fid, sset in faculty_subjects_map.items() if sid in sset]
        if tot > 0 and not possible_fac:
            blockers.append(f"Subject '{sub['subject_name']}' ({sid}, {cid}) has no assigned faculty.")
        elif possible_fac:
            share = tot / len(possible_fac)
            for fid in possible_fac:
                faculty_est_hours[fid] += share

        if lab_h > 0:
            possible_labs = [lid for lid, sset in lab_subjects_map.items() if sid in sset]
            if not possible_labs:
                blockers.append(f"Lab subject '{sub['subject_name']}' ({sid}, {cid}) has no assigned lab room.")

        if lec > 0:
            has_dedicated = any((r.get("course_id") or "") == cid for r in rooms)
            has_general = any(not (r.get("course_id") or "") for r in rooms)
            if not has_dedicated and not has_general:
                blockers.append(f"Course '{cid}' has no dedicated or shared lecture room.")

    max_weekly = int(settings.get("max_classes_per_week_faculty", 25))
    faculty_workload_preview = []
    for f in faculty:
        fid = f["faculty_id"]
        avail = f.get("availability")
        avail_slots = count_faculty_available_slots(avail, settings)
        est = round(faculty_est_hours.get(fid, 0.0), 1)
        effective_limit = min(max_weekly, avail_slots)
        overloaded = est > effective_limit
        if avail and avail.get("mode") == "custom" and est > avail_slots:
            warnings.append(
                f"Visiting/custom faculty '{f['faculty_name']}' ({fid}) only has {avail_slots} available slots/wk for an estimated {est} hrs."
            )
        elif overloaded:
            warnings.append(
                f"Faculty '{f['faculty_name']}' ({fid}) estimated load is {est} hrs/wk (limit {max_weekly} hrs) — may still solve if shared subjects shift to peers."
            )
        faculty_workload_preview.append({
            "faculty_id": fid,
            "faculty_name": f["faculty_name"],
            "estimated_hours": est,
            "limit": max_weekly,
            "available_slots": avail_slots,
            "custom_timing": bool(avail and avail.get("mode") == "custom"),
            "faculty_type": (avail or {}).get("faculty_type", "Regular"),
            "overloaded": overloaded,
        })

    for cid, hrs in course_hours.items():
        if weekly_slots_per_course > 0 and hrs > weekly_slots_per_course:
            blockers.append(
                f"Course '{cid}' requires {hrs} hrs/wk, exceeding available {weekly_slots_per_course} weekly slots."
            )

    total_capacity = len(faculty) * max_weekly
    if total_required_hours > total_capacity:
        blockers.append(
            f"System-wide faculty capacity deficit: {total_required_hours} hrs needed vs {total_capacity} hrs available."
        )

    return {
        "ready": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "summary": {
            "courses": len(courses),
            "subjects": len(subjects),
            "faculty": len(faculty),
            "rooms": len(rooms),
            "labs": len(labs),
            "active_days": len(active_days),
            "slots_per_day": num_slots,
            "weekly_slots_per_course": weekly_slots_per_course,
            "total_required_hours": total_required_hours,
            "total_faculty_capacity": total_capacity,
        },
        "faculty_workload_preview": faculty_workload_preview,
    }
