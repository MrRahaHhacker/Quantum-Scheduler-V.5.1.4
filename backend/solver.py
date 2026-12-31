import collections
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from .data_utils import (
    compute_active_days,
    compute_invalid_2h_starts,
    is_faculty_slot_available,
    run_precheck,
    split_csv_list,
)


STAGNATION_STOP_SECONDS = 30.0
HEARTBEAT_LOG_SECONDS = 10.0


class _ProgressCallback(cp_model.CpSolverSolutionCallback):
    def __init__(
        self,
        log_fn: Callable[[str], None],
        cancel_event: threading.Event,
        accept_best_event: Optional[threading.Event] = None,
        progress_fn: Optional[Callable[[int, int, float], None]] = None,
    ):
        super().__init__()
        self._log_fn = log_fn
        self._cancel_event = cancel_event
        self._accept_best_event = accept_best_event
        self._progress_fn = progress_fn
        self.solutions = 0
        self.best_objective: Optional[int] = None
        self.last_solution_time = time.monotonic()
        self._last_log = 0.0

    def on_solution_callback(self):
        self.solutions += 1
        now = time.monotonic()
        self.last_solution_time = now
        obj = int(self.ObjectiveValue())
        self.best_objective = obj
        elapsed = self.WallTime()
        if self._progress_fn is not None:
            self._progress_fn(self.solutions, obj, elapsed)
        if self._cancel_event.is_set() or (
            self._accept_best_event is not None and self._accept_best_event.is_set()
        ):
            self.StopSearch()
            return
        if self.solutions == 1 or now - self._last_log >= 2.0:
            self._last_log = now
            self._log_fn(
                f"Feasible solution #{self.solutions} found "
                f"(objective: {obj}, elapsed: {elapsed:.1f}s)"
            )


def _safe_id(raw: str) -> str:
    return (
        str(raw)
        .replace(" ", "_")
        .replace("/", "_")
        .replace("&", "_")
        .replace(".", "_")
        .replace("-", "_")
    )


def _faculty_capacity_info(
    avail: Optional[Dict[str, Any]],
    active_days: List[str],
    sat_slot_limit: int,
    num_slots: int,
    max_fac_day: int,
    max_fac_week: int,
    invalid_2h_starts: set,
) -> Dict[str, Any]:
    day_slot_counts: List[int] = []
    valid_2h_windows = 0
    morning_blocked_days: List[str] = []
    for day_name in active_days:
        cap = sat_slot_limit if (sat_slot_limit > 0 and day_name == "Saturday") else num_slots
        free_slots = [s for s in range(cap) if is_faculty_slot_available(avail, day_name, s)]
        day_slot_counts.append(len(free_slots))
        if free_slots and free_slots[0] > 0:
            morning_blocked_days.append(f"{day_name} (starts slot {free_slots[0] + 1})")
        for s in range(cap - 1):
            if s in invalid_2h_starts:
                continue
            if s in free_slots and (s + 1) in free_slots:
                valid_2h_windows += 1

    total_free_slots = sum(day_slot_counts)
    daily_capped_sum = sum(min(max_fac_day, c) for c in day_slot_counts)
    effective_capacity = min(max_fac_week, daily_capped_sum)
    return {
        "total_free_slots": total_free_slots,
        "daily_capped_sum": daily_capped_sum,
        "effective_capacity": effective_capacity,
        "day_slot_counts": day_slot_counts,
        "valid_2h_windows": valid_2h_windows,
        "morning_blocked_days": morning_blocked_days,
    }


def _analyze_structural_issues(
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    active_days: List[str],
    sat_slot_limit: int,
    num_slots: int,
    invalid_2h_starts: set,
    fac_cap_map: Dict[str, Dict[str, Any]],
) -> List[Dict[str, str]]:
    """Detect exact structural root causes before/after solver infeasibility."""
    issues: List[Dict[str, str]] = []
    courses = entities["courses"]
    subjects = entities["subjects"]
    faculty = entities["faculty"]
    rooms = entities["rooms"]
    labs = entities["labs"]

    max_fac_day = int(settings.get("max_classes_per_day_faculty", 5))
    max_fac_week = int(settings.get("max_classes_per_week_faculty", 25))
    max_lab_day_course = int(settings.get("max_lab_hours_per_day_course", 3))
    max_daily_lec_sub = int(settings.get("max_daily_lectures_per_subject", 1))
    num_days = len(active_days)

    fac_name = {f["faculty_id"]: f["faculty_name"] for f in faculty}
    faculty_subjects_map = {f["faculty_id"]: set(split_csv_list(f["subjects"])) for f in faculty}
    lab_subjects_map = {l["lab_id"]: set(split_csv_list(l["subject_id"])) for l in labs}
    general_rooms = [r["room_id"] for r in rooms if not (r.get("course_id") or "").strip()]

    weekly_slots_per_course = sum(
        sat_slot_limit if (sat_slot_limit > 0 and d == "Saturday") else num_slots
        for d in active_days
    )
    valid_2h_per_week = sum(
        sum(
            1
            for s in range((sat_slot_limit if (sat_slot_limit > 0 and d == "Saturday") else num_slots) - 1)
            if s not in invalid_2h_starts
        )
        for d in active_days
    )

    course_total_h = collections.defaultdict(int)
    course_lab_h = collections.defaultdict(int)
    course_2h_blocks = collections.defaultdict(int)
    general_room_lec_h = 0
    dedicated_room_lec_h = collections.defaultdict(int)
    lab_group_demand = collections.defaultdict(int)
    fac_locked_demand = collections.defaultdict(int)
    fac_locked_2h = collections.defaultdict(int)
    fac_subset_demand = collections.defaultdict(int)

    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        sname = sub.get("subject_name") or sid
        lec_h = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        tot = lec_h + lab_h
        if tot == 0:
            continue

        course_total_h[cid] += tot
        course_lab_h[cid] += lab_h
        course_2h_blocks[cid] += lab_h // 2

        if lec_h > num_days * max_daily_lec_sub:
            issues.append({
                "severity": "error",
                "category": "daily_lecture_cap",
                "title": f"{sname} ({cid}) exceeds daily lecture cap",
                "reason": (
                    f"Needs {lec_h} lecture hrs/wk, but with {num_days} working days and "
                    f"max {max_daily_lec_sub} lecture/day/subject, at most {num_days * max_daily_lec_sub} fit."
                ),
                "suggestion": (
                    f"Increase 'Max Daily Lectures/Subject' in Settings to at least "
                    f"{(lec_h + num_days - 1) // num_days}, or enable Saturday."
                ),
            })

        if lab_h >= 2 and max_lab_day_course < 2:
            issues.append({
                "severity": "error",
                "category": "lab_day_cap",
                "title": f"2-hour lab blocked for {sname} ({cid})",
                "reason": (
                    f"Subject requires {lab_h} lab hrs (needs a 2-hour block), but "
                    f"'Max Lab Hours/Day (Course)' is set to {max_lab_day_course}."
                ),
                "suggestion": "Set 'Max Lab Hours/Day (Course)' to at least 2 in Settings.",
            })

        possible_fac = tuple(sorted(fid for fid, sset in faculty_subjects_map.items() if sid in sset))
        if not possible_fac:
            issues.append({
                "severity": "error",
                "category": "missing_faculty",
                "title": f"No faculty assigned for {sname} ({sid}, {cid})",
                "reason": f"{tot} hrs/wk cannot be scheduled because no faculty lists subject '{sid}'.",
                "suggestion": f"Go to Data Tables → Faculty and add '{sid}' to an eligible teacher.",
            })
        elif len(possible_fac) == 1:
            fid = possible_fac[0]
            fac_locked_demand[fid] += tot
            fac_locked_2h[fid] += lab_h // 2
        else:
            fac_subset_demand[possible_fac] += tot

        if lab_h > 0:
            possible_labs = tuple(sorted(lid for lid, sset in lab_subjects_map.items() if sid in sset))
            if not possible_labs:
                issues.append({
                    "severity": "error",
                    "category": "missing_lab",
                    "title": f"No lab room assigned for {sname} ({sid}, {cid})",
                    "reason": f"{lab_h} lab hrs/wk cannot be scheduled because no lab lists subject '{sid}'.",
                    "suggestion": f"Go to Data Tables → Labs and add '{sid}' to a suitable lab.",
                })
            else:
                lab_group_demand[possible_labs] += lab_h

        if lec_h > 0:
            dedicated = [r["room_id"] for r in rooms if (r.get("course_id") or "").strip() == cid]
            if dedicated:
                for rid in dedicated:
                    dedicated_room_lec_h[rid] += lec_h / len(dedicated)
            elif general_rooms:
                general_room_lec_h += lec_h
            else:
                issues.append({
                    "severity": "error",
                    "category": "missing_room",
                    "title": f"No lecture room available for {cid}",
                    "reason": f"Course '{cid}' has {lec_h} lecture hrs/wk but no dedicated or shared room.",
                    "suggestion": "Add a shared classroom (blank course_id) or a dedicated room in Data Tables → Rooms.",
                })

    # Course weekly & lab capacity checks
    for c in courses:
        cid = c["course_id"]
        if course_total_h[cid] > weekly_slots_per_course:
            issues.append({
                "severity": "error",
                "category": "course_capacity",
                "title": f"Course {cid} exceeds weekly slot limit",
                "reason": (
                    f"Requires {course_total_h[cid]} hrs/wk, but only {weekly_slots_per_course} "
                    f"slots/wk are available."
                ),
                "suggestion": "Add daily slots, enable Saturday (Half/Full Day), or reduce course subject hours.",
            })
        if course_lab_h[cid] > num_days * max_lab_day_course:
            issues.append({
                "severity": "error",
                "category": "course_lab_limit",
                "title": f"Course {cid} exceeds weekly lab-hour limit",
                "reason": (
                    f"Requires {course_lab_h[cid]} lab hrs/wk, but {num_days} days × "
                    f"{max_lab_day_course} max lab hrs/day = {num_days * max_lab_day_course}."
                ),
                "suggestion": "Increase 'Max Lab Hours/Day (Course)' in Settings or add a working day.",
            })
        if course_2h_blocks[cid] > valid_2h_per_week:
            issues.append({
                "severity": "error",
                "category": "break_lab_conflict",
                "title": f"Not enough 2-hour lab slots for {cid}",
                "reason": (
                    f"Needs {course_2h_blocks[cid]} 2-hour blocks, but breaks leave only "
                    f"{valid_2h_per_week} valid non-break 2-hour starts."
                ),
                "suggestion": "Adjust break positions in Settings or add another slot/working day.",
            })

    # Faculty locked capacity & visiting window checks
    for f in faculty:
        fid = f["faculty_id"]
        info = fac_cap_map[fid]
        locked = fac_locked_demand[fid]
        eff_cap = info["effective_capacity"]
        if locked > eff_cap:
            if info["daily_capped_sum"] < max_fac_week:
                issues.append({
                    "severity": "error",
                    "category": "faculty_availability",
                    "title": f"Faculty {fac_name[fid]} ({fid}) availability too narrow",
                    "reason": (
                        f"Exclusively locked subjects require {locked} hrs/wk, but {fid}'s timing window "
                        f"and daily cap ({max_fac_day}/day) only allow {eff_cap} hrs/wk."
                    ),
                    "suggestion": (
                        f"Expand {fac_name[fid]}'s timing in Data Tables → Faculty → Set Timing, "
                        f"increase daily limit, or assign a co-teacher to their subjects."
                    ),
                })
            else:
                issues.append({
                    "severity": "error",
                    "category": "faculty_workload",
                    "title": f"Faculty {fac_name[fid]} ({fid}) overloaded on locked subjects",
                    "reason": (
                        f"Exclusively assigned subjects total {locked} hrs/wk, exceeding weekly limit "
                        f"of {max_fac_week} hrs/wk."
                    ),
                    "suggestion": (
                        f"Increase 'Max Classes/Week (Faculty)' to at least {locked}, or share some of "
                        f"{fac_name[fid]}'s subjects with another teacher."
                    ),
                })
        if fac_locked_2h[fid] > info["valid_2h_windows"]:
            issues.append({
                "severity": "error",
                "category": "faculty_2h_lab_window",
                "title": f"No consecutive 2-hour lab slots for {fac_name[fid]} ({fid})",
                "reason": (
                    f"Needs {fac_locked_2h[fid]} 2-hour lab block(s), but breaks + {fid}'s timing "
                    f"window only leave {info['valid_2h_windows']} valid 2-hour window(s)."
                ),
                "suggestion": (
                    f"Adjust {fac_name[fid]}'s arrival/departure timing or move breaks so two consecutive "
                    f"slots stay open."
                ),
            })

    # Shared-faculty subset capacity check
    for fac_tuple, shared_h in fac_subset_demand.items():
        group_locked = sum(fac_locked_demand[fid] for fid in fac_tuple)
        group_cap = sum(fac_cap_map[fid]["effective_capacity"] for fid in fac_tuple)
        if group_locked + shared_h > group_cap:
            names = ", ".join(f"{fid}" for fid in fac_tuple)
            issues.append({
                "severity": "error",
                "category": "shared_faculty_capacity",
                "title": f"Shared faculty group ({names}) lacks combined capacity",
                "reason": (
                    f"Combined locked + shared demand is {group_locked + shared_h} hrs/wk, "
                    f"exceeding their combined capacity of {group_cap} hrs/wk."
                ),
                "suggestion": (
                    f"Add another eligible teacher for subjects shared by {names}, or raise "
                    f"'Max Classes/Week (Faculty)' / expand their availability."
                ),
            })

    # Lab room saturation check
    for lab_tuple, req_h in lab_group_demand.items():
        cap_h = len(lab_tuple) * weekly_slots_per_course
        if req_h > cap_h:
            issues.append({
                "severity": "error",
                "category": "lab_room_capacity",
                "title": f"Lab pool ({', '.join(lab_tuple)}) over capacity",
                "reason": (
                    f"Requires {req_h} lab hrs/wk across {len(lab_tuple)} lab(s), "
                    f"but total available lab slots are {cap_h}."
                ),
                "suggestion": "Enable more subjects in another lab, add a lab room, or enable Saturday.",
            })

    # General & dedicated classroom checks
    if general_rooms and general_room_lec_h > len(general_rooms) * weekly_slots_per_course:
        issues.append({
            "severity": "error",
            "category": "room_capacity",
            "title": "Shared classrooms over capacity",
            "reason": (
                f"Shared lecture demand is {general_room_lec_h} hrs/wk vs "
                f"{len(general_rooms) * weekly_slots_per_course} total room-slots."
            ),
            "suggestion": "Add more shared classrooms or increase working days/slots.",
        })
    for rid, req_h in dedicated_room_lec_h.items():
        if req_h > weekly_slots_per_course:
            issues.append({
                "severity": "error",
                "category": "dedicated_room_capacity",
                "title": f"Dedicated room {rid} over capacity",
                "reason": f"Assigned lectures total {int(req_h)} hrs/wk vs {weekly_slots_per_course} weekly slots.",
                "suggestion": f"Unassign course_id on {rid} or add another classroom for that course.",
            })

    return issues


def _explain_gaps_in_solution(
    assignments: List[Dict[str, Any]],
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    active_days: List[str],
    sat_slot_limit: int,
    num_slots: int,
    invalid_2h_starts: set,
) -> List[Dict[str, str]]:
    """Inspect gaps in a flexible solution to explain EXACTLY why strict compact mode failed."""
    slots = settings.get("slots", [])
    fac_map = {f["faculty_id"]: f for f in entities["faculty"]}
    sub_map = {(s["course_id"], s["subject_id"]): s["subject_name"] for s in entities["subjects"]}

    course_occ: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
    fac_occ: Dict[Tuple[str, int, int], str] = {}
    room_occ: Dict[Tuple[str, int, int], str] = {}

    for a in assignments:
        for off in range(a["duration"]):
            course_occ[(a["course_id"], a["day_index"], a["slot_index"] + off)] = a
            fac_occ[(a["faculty_id"], a["day_index"], a["slot_index"] + off)] = a["course_id"]
            room_occ[(a["location_id"], a["day_index"], a["slot_index"] + off)] = a["course_id"]

    gap_reasons: List[Dict[str, str]] = []
    seen = set()

    def slot_lbl(s: int) -> str:
        if 0 <= s < len(slots):
            return slots[s].get("label") or f"Slot {s + 1}"
        return f"Slot {s + 1}"

    for c in entities["courses"]:
        cid = c["course_id"]
        for d, d_name in enumerate(active_days):
            day_cap = sat_slot_limit if (sat_slot_limit > 0 and d_name == "Saturday") else num_slots
            occ_slots = [s for s in range(day_cap) if (cid, d, s) in course_occ]
            if not occ_slots:
                continue
            first_s, last_s = occ_slots[0], occ_slots[-1]
            # Check leading empty slots (compact forbids leaving slot 0 empty too!)
            for s in range(0, last_s):
                if (cid, d, s) in course_occ:
                    continue
                if len(gap_reasons) >= 6:
                    break
                # Look at the next class right after this gap
                next_s = next((x for x in occ_slots if x > s), None)
                if next_s is None:
                    continue
                nxt = course_occ[(cid, d, next_s)]
                fid = nxt["faculty_id"]
                f_obj = fac_map.get(fid, {})
                f_name = f_obj.get("faculty_name", fid)
                s_name = sub_map.get((cid, nxt["subject_id"]), nxt["subject_id"])
                avail = f_obj.get("availability")
                reasons = []
                if not is_faculty_slot_available(avail, d_name, s):
                    reasons.append(f"faculty {f_name} ({fid}) is marked unavailable at {slot_lbl(s)}")
                elif (fid, d, s) in fac_occ:
                    reasons.append(f"faculty {f_name} ({fid}) is busy teaching {fac_occ[(fid, d, s)]} at {slot_lbl(s)}")
                if (nxt["location_id"], d, s) in room_occ:
                    reasons.append(f"room/lab {nxt['location_id']} is occupied by {room_occ[(nxt['location_id'], d, s)]} at {slot_lbl(s)}")
                if nxt["duration"] == 2 and s in invalid_2h_starts:
                    reasons.append(f"2-hour lab cannot start at {slot_lbl(s)} because it would cross a break")

                kind_label = "late start" if s < first_s else "mid-day gap"
                key = (cid, d, s)
                if key in seen:
                    continue
                seen.add(key)
                if reasons:
                    why = "; ".join(reasons)
                else:
                    why = (
                        f"tight daily clash packing prevented shifting {s_name} ({nxt['session_type']}) "
                        f"into {slot_lbl(s)}"
                    )
                gap_reasons.append({
                    "severity": "warning",
                    "category": "compact_gap",
                    "title": f"Compact impossible: {cid} {kind_label} on {d_name} ({slot_lbl(s)})",
                    "reason": f"In the closest clash-free timetable, {slot_lbl(s)} stayed free because {why}.",
                    "suggestion": (
                        "Keep 'Flexible' mode, OR adjust the blocking faculty availability / break / "
                        "add a room or co-teacher, then re-run Compact."
                    ),
                })
    return gap_reasons


def _build_and_solve(
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    mode: str,
    time_limit: float,
    log_fn: Callable[[str], None],
    cancel_event: threading.Event,
    relaxed: bool = False,
    accept_best_event: Optional[threading.Event] = None,
    progress_fn: Optional[Callable[[int, int, float], None]] = None,
) -> Dict[str, Any]:
    """Build and solve one CP-SAT model pass (strict compact, strict flexible, or relaxed best-effort)."""
    courses = entities["courses"]
    subjects = entities["subjects"]
    faculty = entities["faculty"]
    rooms = entities["rooms"]
    labs = entities["labs"]

    active_days, sat_slot_limit = compute_active_days(settings)
    num_days = len(active_days)
    slots = settings.get("slots", [])
    num_slots = len(slots)
    invalid_2h_starts = compute_invalid_2h_starts(settings)

    max_fac_day = int(settings.get("max_classes_per_day_faculty", 5))
    max_fac_week = int(settings.get("max_classes_per_week_faculty", 25))
    max_lab_day_course = int(settings.get("max_lab_hours_per_day_course", 3))
    max_daily_lec_sub = int(settings.get("max_daily_lectures_per_subject", 1))
    max_gap_day_course = max(0, int(settings.get("max_gap_hours_per_day_course", 1)))
    min_classes_day_course = max(0, int(settings.get("min_classes_per_day_course", 1)))

    core_subject_keys = {
        (s["course_id"], s["subject_id"])
        for s in subjects
        if str(s.get("is_core", "N")).strip().upper() == "Y"
    }
    course_total_req = collections.defaultdict(int)
    for s in subjects:
        course_total_req[s["course_id"]] += int(s.get("lecture_hours", 0)) + int(s.get("lab_hours", 0))

    def max_slot_for_day(d: int) -> int:
        if sat_slot_limit > 0 and active_days[d] == "Saturday":
            return sat_slot_limit
        return num_slots

    fac_cap_map = {
        f["faculty_id"]: _faculty_capacity_info(
            f.get("availability"), active_days, sat_slot_limit, num_slots,
            max_fac_day, max_fac_week, invalid_2h_starts
        )
        for f in faculty
    }

    model = cp_model.CpModel()

    faculty_subjects_map = {f["faculty_id"]: set(split_csv_list(f["subjects"])) for f in faculty}
    faculty_avail_map = {f["faculty_id"]: f.get("availability") for f in faculty}
    lab_subjects_map = {l["lab_id"]: set(split_csv_list(l["subject_id"])) for l in labs}
    general_rooms = [r["room_id"] for r in rooms if not (r.get("course_id") or "").strip()]
    fac_name_map = {f["faculty_id"]: f["faculty_name"] for f in faculty}

    lec_vars: Dict[tuple, Any] = {}
    lab1_vars: Dict[tuple, Any] = {}
    lab2_vars: Dict[tuple, Any] = {}

    course_slot_occ = collections.defaultdict(list)
    fac_slot_occ = collections.defaultdict(list)
    room_slot_occ = collections.defaultdict(list)
    lab_slot_occ = collections.defaultdict(list)

    cs_lec_vars = collections.defaultdict(list)
    cs_lab1_vars = collections.defaultdict(list)
    cs_lab2_vars = collections.defaultdict(list)
    cs_fac_vars = collections.defaultdict(list)
    cs_fac_dur = collections.defaultdict(list)  # (cid, sid, fid) -> [(var, dur)]
    cs_lec_day = collections.defaultdict(list)
    cs_lab_day = collections.defaultdict(list)
    course_lab_day = collections.defaultdict(list)
    course_day_dur = collections.defaultdict(list)
    fac_day_dur = collections.defaultdict(list)
    fac_week_dur = collections.defaultdict(list)
    cs_choice_vars: Dict[Tuple[str, str, str], Any] = {}
    subject_courses = collections.defaultdict(list)
    subject_possible_fac: Dict[str, List[str]] = {}

    log_fn(
        f"Step 1: Building CP-SAT variables "
        f"({'BEST-EFFORT RELAXED' if relaxed else mode.upper()})..."
    )

    for sub in subjects:
        if cancel_event.is_set():
            return {"status": "CANCELLED"}
        cid = sub["course_id"]
        sid = sub["subject_id"]
        lec_h = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        if lec_h + lab_h <= 0:
            continue

        possible_fac = [f["faculty_id"] for f in faculty if sid in faculty_subjects_map[f["faculty_id"]]]
        subject_courses[sid].append(cid)
        subject_possible_fac[sid] = possible_fac

        dedicated_rooms = [r["room_id"] for r in rooms if (r.get("course_id") or "").strip() == cid]
        lec_rooms = dedicated_rooms if dedicated_rooms else general_rooms
        possible_labs = [l["lab_id"] for l in labs if sid in lab_subjects_map[l["lab_id"]]]

        num_2h = lab_h // 2
        num_1h = lab_h % 2
        safe_tag = _safe_id(f"{cid}_{sid}")

        for fid in possible_fac:
            safe_fid = _safe_id(fid)
            fac_avail = faculty_avail_map.get(fid)
            if lec_h > 0:
                for room in lec_rooms:
                    safe_loc = _safe_id(room)
                    for day in range(num_days):
                        day_name = active_days[day]
                        day_cap = max_slot_for_day(day)
                        for slot in range(day_cap):
                            if not is_faculty_slot_available(fac_avail, day_name, slot):
                                continue
                            v = model.NewBoolVar(f"L_{safe_tag}_{safe_fid}_{day}_{slot}_{safe_loc}")
                            key = (cid, sid, fid, day, slot, room, "Lecture")
                            lec_vars[key] = v
                            course_slot_occ[(cid, day, slot)].append(v)
                            fac_slot_occ[(fid, day, slot)].append(v)
                            room_slot_occ[(room, day, slot)].append(v)
                            cs_lec_vars[(cid, sid)].append(v)
                            cs_fac_vars[(cid, sid, fid)].append(v)
                            cs_fac_dur[(cid, sid, fid)].append((v, 1))
                            cs_lec_day[(cid, sid, day)].append(v)
                            course_day_dur[(cid, day)].append((v, 1))
                            fac_day_dur[(fid, day)].append((v, 1))
                            fac_week_dur[fid].append((v, 1))

            if lab_h > 0:
                for lab in possible_labs:
                    safe_loc = _safe_id(lab)
                    for day in range(num_days):
                        day_name = active_days[day]
                        day_cap = max_slot_for_day(day)
                        if num_2h > 0:
                            for slot in range(day_cap - 1):
                                if slot in invalid_2h_starts:
                                    continue
                                if not (
                                    is_faculty_slot_available(fac_avail, day_name, slot)
                                    and is_faculty_slot_available(fac_avail, day_name, slot + 1)
                                ):
                                    continue
                                v = model.NewBoolVar(f"L2_{safe_tag}_{safe_fid}_{day}_{slot}_{safe_loc}")
                                key = (cid, sid, fid, day, slot, lab, "Lab2H")
                                lab2_vars[key] = v
                                course_slot_occ[(cid, day, slot)].append(v)
                                course_slot_occ[(cid, day, slot + 1)].append(v)
                                fac_slot_occ[(fid, day, slot)].append(v)
                                fac_slot_occ[(fid, day, slot + 1)].append(v)
                                lab_slot_occ[(lab, day, slot)].append(v)
                                lab_slot_occ[(lab, day, slot + 1)].append(v)
                                cs_lab2_vars[(cid, sid)].append(v)
                                cs_fac_vars[(cid, sid, fid)].append(v)
                                cs_fac_dur[(cid, sid, fid)].append((v, 2))
                                cs_lab_day[(cid, sid, day)].append((v, 2))
                                course_lab_day[(cid, day)].append((v, 2))
                                course_day_dur[(cid, day)].append((v, 2))
                                fac_day_dur[(fid, day)].append((v, 2))
                                fac_week_dur[fid].append((v, 2))
                        if num_1h > 0:
                            for slot in range(day_cap):
                                if not is_faculty_slot_available(fac_avail, day_name, slot):
                                    continue
                                v = model.NewBoolVar(f"L1_{safe_tag}_{safe_fid}_{day}_{slot}_{safe_loc}")
                                key = (cid, sid, fid, day, slot, lab, "Lab1H")
                                lab1_vars[key] = v
                                course_slot_occ[(cid, day, slot)].append(v)
                                fac_slot_occ[(fid, day, slot)].append(v)
                                lab_slot_occ[(lab, day, slot)].append(v)
                                cs_lab1_vars[(cid, sid)].append(v)
                                cs_fac_vars[(cid, sid, fid)].append(v)
                                cs_fac_dur[(cid, sid, fid)].append((v, 1))
                                cs_lab_day[(cid, sid, day)].append((v, 1))
                                course_lab_day[(cid, day)].append((v, 1))
                                course_day_dur[(cid, day)].append((v, 1))
                                fac_day_dur[(fid, day)].append((v, 1))
                                fac_week_dur[fid].append((v, 1))

    total_vars = len(lec_vars) + len(lab1_vars) + len(lab2_vars)
    log_fn(f"Variables created: {total_vars:,}")
    log_fn("Step 2: Applying hard clash & single-teacher-per-batch constraints...")

    # Consistent single teacher per (course, subject) batch
    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        if int(sub.get("lecture_hours", 0)) + int(sub.get("lab_hours", 0)) <= 0:
            continue
        possible_fac = subject_possible_fac.get(sid, [])
        if len(possible_fac) > 1:
            choices = {}
            for fid in possible_fac:
                cv = model.NewBoolVar(f"choice_{_safe_id(cid)}_{_safe_id(sid)}_{_safe_id(fid)}")
                choices[fid] = cv
                cs_choice_vars[(cid, sid, fid)] = cv
            if relaxed:
                model.AddAtMostOne(choices.values())
            else:
                model.AddExactlyOne(choices.values())
            for fid, choice_var in choices.items():
                for v in cs_fac_vars.get((cid, sid, fid), []):
                    model.AddImplication(v, choice_var)

    # Required lecture & lab hours (exact in strict mode, slack-tracked in relaxed best-effort mode)
    unsched_lec: Dict[Tuple[str, str], Any] = {}
    unsched_lab2: Dict[Tuple[str, str], Any] = {}
    unsched_lab1: Dict[Tuple[str, str], Any] = {}
    unsched_terms = []

    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        lec_h = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        n2 = lab_h // 2
        n1 = lab_h % 2
        if relaxed:
            if lec_h > 0:
                u = model.NewIntVar(0, lec_h, f"ul_{_safe_id(cid)}_{_safe_id(sid)}")
                model.Add(sum(cs_lec_vars[(cid, sid)]) + u == lec_h)
                unsched_lec[(cid, sid)] = u
                unsched_terms.append(u)
            if n2 > 0:
                u2 = model.NewIntVar(0, n2, f"u2_{_safe_id(cid)}_{_safe_id(sid)}")
                model.Add(sum(cs_lab2_vars[(cid, sid)]) + u2 == n2)
                unsched_lab2[(cid, sid)] = u2
                unsched_terms.append(u2 * 2)
            if n1 > 0:
                u1 = model.NewIntVar(0, n1, f"u1_{_safe_id(cid)}_{_safe_id(sid)}")
                model.Add(sum(cs_lab1_vars[(cid, sid)]) + u1 == n1)
                unsched_lab1[(cid, sid)] = u1
                unsched_terms.append(u1)
        else:
            model.Add(sum(cs_lec_vars[(cid, sid)]) == lec_h)
            model.Add(sum(cs_lab2_vars[(cid, sid)]) == n2)
            model.Add(sum(cs_lab1_vars[(cid, sid)]) == n1)

    # Hard clash constraints (NEVER relaxed!)
    for occ in course_slot_occ.values():
        if len(occ) > 1:
            model.AddAtMostOne(occ)
    for occ in fac_slot_occ.values():
        if len(occ) > 1:
            model.AddAtMostOne(occ)
    for occ in room_slot_occ.values():
        if len(occ) > 1:
            model.AddAtMostOne(occ)
    for occ in lab_slot_occ.values():
        if len(occ) > 1:
            model.AddAtMostOne(occ)

    # Soft-relaxable policy limits
    overflow_terms = []
    fac_week_over: Dict[str, Any] = {}
    fac_day_over: Dict[Tuple[str, int], Any] = {}
    course_lab_day_over: Dict[Tuple[str, int], Any] = {}
    cs_lec_day_over: Dict[Tuple[str, str, int], Any] = {}

    # Daily lecture cap per (course, subject)
    for (cid, sid, day), vars_list in cs_lec_day.items():
        if not vars_list:
            continue
        if relaxed:
            ov = model.NewIntVar(0, len(vars_list), f"ov_l_{_safe_id(cid)}_{_safe_id(sid)}_{day}")
            model.Add(sum(vars_list) <= max_daily_lec_sub + ov)
            cs_lec_day_over[(cid, sid, day)] = ov
            overflow_terms.append(ov)
        else:
            model.Add(sum(vars_list) <= max_daily_lec_sub)

    # Daily lab cap per course & per (course, subject)
    for (cid, day), items in course_lab_day.items():
        if relaxed:
            ov = model.NewIntVar(0, num_slots, f"ov_cl_{_safe_id(cid)}_{day}")
            model.Add(sum(v * d for v, d in items) <= max_lab_day_course + ov)
            course_lab_day_over[(cid, day)] = ov
            overflow_terms.append(ov)
        else:
            model.Add(sum(v * d for v, d in items) <= max_lab_day_course)

    for items in cs_lab_day.values():
        if not relaxed:
            model.Add(sum(v * d for v, d in items) <= 2)
        else:
            model.Add(sum(v * d for v, d in items) <= max(2, max_lab_day_course))

    # Faculty daily & weekly workload limits
    fac_week_exprs: Dict[str, Any] = {}
    for f in faculty:
        fid = f["faculty_id"]
        w_items = fac_week_dur[fid]
        if w_items:
            tot_expr = sum(v * d for v, d in w_items)
            fac_week_exprs[fid] = tot_expr
            if relaxed:
                max_possible = num_days * num_slots
                ov = model.NewIntVar(0, max_possible, f"ov_fw_{_safe_id(fid)}")
                model.Add(tot_expr <= max_fac_week + ov)
                fac_week_over[fid] = ov
                overflow_terms.append(ov)
            else:
                model.Add(tot_expr <= max_fac_week)
        for day in range(num_days):
            items = fac_day_dur.get((fid, day), [])
            if items:
                if relaxed:
                    ov = model.NewIntVar(0, num_slots, f"ov_fd_{_safe_id(fid)}_{day}")
                    model.Add(sum(v * d for v, d in items) <= max_fac_day + ov)
                    fac_day_over[(fid, day)] = ov
                    overflow_terms.append(ov)
                else:
                    model.Add(sum(v * d for v, d in items) <= max_fac_day)

    log_fn(
        "Step 3: Applying gap limit, no-blank-day rule, Core morning priority & load balancing..."
    )
    gap_penalties = []
    gap_day_over: Dict[Tuple[str, int], Any] = {}
    empty_day_under: Dict[Tuple[str, int], Any] = {}
    blank_day_terms = []
    eligible_day_load_vars = []

    for c in courses:
        cid = c["course_id"]
        tot_h = course_total_req.get(cid, 0)
        target_min_day = min(min_classes_day_course, tot_h // num_days) if (num_days > 0 and tot_h >= num_days) else 0
        for day in range(num_days):
            day_cap = max_slot_for_day(day)
            occ_bools = [model.NewBoolVar(f"occ_{_safe_id(cid)}_{day}_{s}") for s in range(day_cap)]
            for s in range(day_cap):
                occ = course_slot_occ.get((cid, day, s), [])
                if not occ:
                    model.Add(occ_bools[s] == 0)
                else:
                    model.Add(sum(occ) >= 1).OnlyEnforceIf(occ_bools[s])
                    model.Add(sum(occ) == 0).OnlyEnforceIf(occ_bools[s].Not())

            # Prevent completely blank working days / enforce min classes per day
            day_dur_items = course_day_dur.get((cid, day), [])
            day_load_expr = sum(v * d for v, d in day_dur_items) if day_dur_items else 0
            if target_min_day > 0:
                if relaxed:
                    under = model.NewIntVar(0, target_min_day, f"un_d_{_safe_id(cid)}_{day}")
                    model.Add(day_load_expr + under >= target_min_day)
                    empty_day_under[(cid, day)] = under
                    blank_day_terms.append(under)
                else:
                    model.Add(day_load_expr >= target_min_day)

            if tot_h >= num_days and day_dur_items:
                dlv = model.NewIntVar(0, day_cap, f"dl_{_safe_id(cid)}_{day}")
                model.Add(dlv == day_load_expr)
                eligible_day_load_vars.append(dlv)

            if not relaxed and mode == "compact":
                for s in range(day_cap - 1):
                    model.AddImplication(occ_bools[s + 1], occ_bools[s])
            else:
                day_gaps = []
                for s in range(1, day_cap - 1):
                    is_gap = model.NewBoolVar(f"gap_{_safe_id(cid)}_{day}_{s}")
                    before = model.NewBoolVar(f"cb_{_safe_id(cid)}_{day}_{s}")
                    after = model.NewBoolVar(f"ca_{_safe_id(cid)}_{day}_{s}")
                    model.AddBoolOr(occ_bools[:s]).OnlyEnforceIf(before)
                    model.Add(sum(occ_bools[:s]) == 0).OnlyEnforceIf(before.Not())
                    model.AddBoolOr(occ_bools[s + 1 :]).OnlyEnforceIf(after)
                    model.Add(sum(occ_bools[s + 1 :]) == 0).OnlyEnforceIf(after.Not())
                    model.AddBoolAnd([occ_bools[s].Not(), before, after]).OnlyEnforceIf(is_gap)
                    model.AddBoolOr([occ_bools[s], before.Not(), after.Not()]).OnlyEnforceIf(is_gap.Not())
                    gap_penalties.append(is_gap)
                    day_gaps.append(is_gap)

                # Enforce user-configured Max Gap Hours/Day (Course)
                if day_gaps:
                    if relaxed:
                        gov = model.NewIntVar(0, len(day_gaps), f"ov_g_{_safe_id(cid)}_{day}")
                        model.Add(sum(day_gaps) <= max_gap_day_course + gov)
                        gap_day_over[(cid, day)] = gov
                        overflow_terms.append(gov)
                    else:
                        model.Add(sum(day_gaps) <= max_gap_day_course)

    # Core subject morning preference (soft — never breaks feasibility!)
    core_morning_terms = []
    if core_subject_keys:
        for mapping in (lec_vars, lab1_vars, lab2_vars):
            for key, var in mapping.items():
                cid, sid, _fid, day, slot, _loc, _stype = key
                if (cid, sid) not in core_subject_keys:
                    continue
                day_cap = max_slot_for_day(day)
                morning_cutoff = max(1, (day_cap + 1) // 2)
                weight = slot + (18 if slot >= morning_cutoff else 0)
                if weight > 0:
                    core_morning_terms.append(var * weight)

    # Capacity-aware equal division for subjects shared across 2+ teachers (1 fixed teacher per batch!)
    shared_sub_spread_vars = []
    shared_faculty_ids = set()

    for sid, c_list in subject_courses.items():
        p_fac = subject_possible_fac.get(sid, [])
        if len(p_fac) < 2 or len(c_list) < 2:
            continue
        shared_faculty_ids.update(p_fac)
        caps = [max(1, fac_cap_map[fid]["effective_capacity"]) for fid in p_fac]
        all_equal_cap = len(set(caps)) == 1
        max_sub_h = sum(
            int(s.get("lecture_hours", 0)) + int(s.get("lab_hours", 0))
            for s in subjects
            if s["subject_id"] == sid
        )
        if all_equal_cap:
            sub_loads = []
            for fid in p_fac:
                terms = []
                for cid in c_list:
                    terms.extend(v * d for v, d in cs_fac_dur.get((cid, sid, fid), []))
                lv = model.NewIntVar(0, max_sub_h, f"sh_{_safe_id(sid)}_{_safe_id(fid)}")
                model.Add(lv == (sum(terms) if terms else 0))
                sub_loads.append(lv)
            s_max = model.NewIntVar(0, max_sub_h, f"shmax_{_safe_id(sid)}")
            s_min = model.NewIntVar(0, max_sub_h, f"shmin_{_safe_id(sid)}")
            model.AddMaxEquality(s_max, sub_loads)
            model.AddMinEquality(s_min, sub_loads)
            spread = model.NewIntVar(0, max_sub_h, f"shsp_{_safe_id(sid)}")
            model.Add(spread == s_max - s_min)
            shared_sub_spread_vars.append(spread)
        else:
            # Capacity-weighted percentage balancing across regular & visiting teachers
            sub_pcts = []
            max_pct_bound = 100
            for fid in p_fac:
                cap = max(1, fac_cap_map[fid]["effective_capacity"])
                terms = []
                for cid in c_list:
                    terms.extend(v * d for v, d in cs_fac_dur.get((cid, sid, fid), []))
                expr = sum(terms) if terms else 0
                upper = max(100, (max_sub_h * 100 // cap) + 2)
                max_pct_bound = max(max_pct_bound, upper)
                up = model.NewIntVar(0, upper, f"spct_{_safe_id(sid)}_{_safe_id(fid)}")
                model.Add(up * cap >= expr * 100)
                model.Add(up * cap <= expr * 100 + cap - 1)
                sub_pcts.append(up)
            p_max = model.NewIntVar(0, max_pct_bound, f"spmax_{_safe_id(sid)}")
            p_min = model.NewIntVar(0, max_pct_bound, f"spmin_{_safe_id(sid)}")
            model.AddMaxEquality(p_max, sub_pcts)
            model.AddMinEquality(p_min, sub_pcts)
            spread = model.NewIntVar(0, max_pct_bound, f"spsp_{_safe_id(sid)}")
            model.Add(spread == p_max - p_min)
            # Scale roughly to hours (~4% ≈ 1 hr on a 25-hr week) so weights stay comparable
            scaled_bound = (max_pct_bound // 4) + 2
            scaled_spread = model.NewIntVar(0, scaled_bound, f"spsc_{_safe_id(sid)}")
            model.Add(scaled_spread * 4 >= spread)
            shared_sub_spread_vars.append(scaled_spread)

    # Global weekly capacity utilization balance among faculty who share subjects
    if len(shared_faculty_ids) >= 2:
        util_vars = []
        max_util_bound = 101
        max_week_possible = max(1, num_days * num_slots)
        for fid in sorted(shared_faculty_ids):
            cap = max(1, fac_cap_map[fid]["effective_capacity"])
            expr = fac_week_exprs.get(fid, 0)
            upper = max(101, (max_week_possible * 100 // cap) + 2) if relaxed else 101
            max_util_bound = max(max_util_bound, upper)
            uv = model.NewIntVar(0, upper, f"futil_{_safe_id(fid)}")
            model.Add(uv * cap >= expr * 100)
            model.Add(uv * cap <= expr * 100 + cap - 1)
            util_vars.append(uv)
        shared_util_spread = model.NewIntVar(0, max_util_bound, "shared_util_spread")
        u_max = model.NewIntVar(0, max_util_bound, "fumax")
        u_min = model.NewIntVar(0, max_util_bound, "fumin")
        model.AddMaxEquality(u_max, util_vars)
        model.AddMinEquality(u_min, util_vars)
        model.Add(shared_util_spread == u_max - u_min)
    else:
        shared_util_spread = model.NewIntVar(0, 0, "shared_util_spread")
        model.Add(shared_util_spread == 0)

    max_f_load = model.NewIntVar(0, num_slots if relaxed else max_fac_day, "max_f_load")
    max_s_load = model.NewIntVar(0, num_slots, "max_s_load")
    min_s_load = model.NewIntVar(0, num_slots, "min_s_load")
    course_day_spread = model.NewIntVar(0, num_slots, "course_day_spread")
    total_gaps = model.NewIntVar(0, len(gap_penalties) if gap_penalties else 0, "total_gaps")

    for items in fac_day_dur.values():
        model.Add(sum(v * d for v, d in items) <= max_f_load)
    for items in course_day_dur.values():
        model.Add(sum(v * d for v, d in items) <= max_s_load)
    if eligible_day_load_vars:
        model.AddMinEquality(min_s_load, eligible_day_load_vars)
        model.Add(course_day_spread == max_s_load - min_s_load)
    else:
        model.Add(min_s_load == 0)
        model.Add(course_day_spread == 0)
    model.Add(total_gaps == (sum(gap_penalties) if gap_penalties else 0))

    obj_expr = (
        max_f_load * 5
        + max_s_load * 5
        + course_day_spread * 6
        + total_gaps * 35
        + (sum(shared_sub_spread_vars) * 12 if shared_sub_spread_vars else 0)
        + shared_util_spread * 2
        + (sum(core_morning_terms) if core_morning_terms else 0)
    )
    if relaxed:
        if unsched_terms:
            obj_expr = obj_expr + sum(unsched_terms) * 100000
        if blank_day_terms:
            obj_expr = obj_expr + sum(blank_day_terms) * 20000
        if overflow_terms:
            obj_expr = obj_expr + sum(overflow_terms) * 5000

    model.Minimize(obj_expr)

    log_fn(f"Step 4: Running OR-Tools CP-SAT solver (limit {int(time_limit)}s)...")
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_search_workers = 4

    callback = _ProgressCallback(log_fn, cancel_event, accept_best_event, progress_fn)
    done_event = threading.Event()
    solve_start = time.monotonic()

    def _safe_stop():
        try:
            solver.StopSearch()
        except Exception:
            pass

    def _watchdog():
        last_heartbeat = solve_start
        while not done_event.wait(0.2):
            now = time.monotonic()
            elapsed = now - solve_start
            if cancel_event.is_set():
                _safe_stop()
                break
            if accept_best_event is not None and accept_best_event.is_set() and callback.solutions > 0:
                log_fn(
                    f"Using best solution #{callback.solutions} "
                    f"(objective: {callback.best_objective}) — stopping optimization..."
                )
                _safe_stop()
                break
            if (
                callback.solutions > 0
                and (now - callback.last_solution_time) >= STAGNATION_STOP_SECONDS
            ):
                log_fn(
                    f"No better solution for {int(STAGNATION_STOP_SECONDS)}s — stopping early "
                    f"and saving best feasible solution #{callback.solutions} (objective: {callback.best_objective})."
                )
                _safe_stop()
                break
            if (now - last_heartbeat) >= HEARTBEAT_LOG_SECONDS:
                last_heartbeat = now
                if callback.solutions > 0:
                    log_fn(
                        f"Optimizing best solution #{callback.solutions} (obj {callback.best_objective}) "
                        f"— elapsed {int(elapsed)}s / {int(time_limit)}s..."
                    )
                else:
                    log_fn(
                        f"Still searching for first feasible solution... "
                        f"elapsed {int(elapsed)}s / {int(time_limit)}s"
                    )

    watcher = threading.Thread(target=_watchdog, daemon=True)
    watcher.start()
    try:
        status = solver.Solve(model, callback)
    finally:
        done_event.set()
        watcher.join(timeout=1.0)

    if cancel_event.is_set():
        return {"status": "CANCELLED"}

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {
            "status": "INFEASIBLE" if status == cp_model.INFEASIBLE else "UNKNOWN",
            "wall_time": solver.WallTime(),
        }

    # Extract assignments
    assignments = []
    workload = collections.defaultdict(int)
    sub_fac_batches = collections.defaultdict(lambda: collections.defaultdict(list))
    sub_fac_hours = collections.defaultdict(lambda: collections.defaultdict(int))

    for mapping in (lec_vars, lab1_vars, lab2_vars):
        for key, var in mapping.items():
            if solver.Value(var) == 1:
                cid, sid, fid, day, slot, loc, s_type = key
                dur = 2 if s_type == "Lab2H" else 1
                assignments.append({
                    "course_id": cid,
                    "subject_id": sid,
                    "faculty_id": fid,
                    "day_index": day,
                    "slot_index": slot,
                    "duration": dur,
                    "location_id": loc,
                    "session_type": s_type,
                })
                workload[fid] += dur
                if cid not in sub_fac_batches[sid][fid]:
                    sub_fac_batches[sid][fid].append(cid)
                sub_fac_hours[sid][fid] += dur

    # Build workload report with capacity info
    workload_report = [
        {
            "faculty_id": f["faculty_id"],
            "faculty_name": f["faculty_name"],
            "weekly_hours": workload.get(f["faculty_id"], 0),
            "effective_capacity": fac_cap_map[f["faculty_id"]]["effective_capacity"],
            "custom_timing": bool(f.get("availability") and f["availability"].get("mode") == "custom"),
            "faculty_type": (f.get("availability") or {}).get("faculty_type", "Regular"),
        }
        for f in faculty
        if workload.get(f["faculty_id"], 0) > 0
    ]

    # Build shared subject distribution report
    sub_name_lookup = {s["subject_id"]: s["subject_name"] for s in subjects}
    shared_distribution = []
    for sid, c_list in sorted(subject_courses.items()):
        p_fac = subject_possible_fac.get(sid, [])
        if len(p_fac) < 2 or len(c_list) < 2:
            continue
        breakdown = []
        tot_h = 0
        for fid in sorted(p_fac):
            hrs = sub_fac_hours[sid].get(fid, 0)
            tot_h += hrs
            breakdown.append({
                "faculty_id": fid,
                "faculty_name": fac_name_map.get(fid, fid),
                "batches": len(sub_fac_batches[sid].get(fid, [])),
                "courses": sorted(sub_fac_batches[sid].get(fid, [])),
                "hours": hrs,
                "weekly_total": workload.get(fid, 0),
                "effective_capacity": fac_cap_map[fid]["effective_capacity"],
            })
        shared_distribution.append({
            "subject_id": sid,
            "subject_name": sub_name_lookup.get(sid, sid),
            "total_batches": len(c_list),
            "total_hours": tot_h,
            "faculty_breakdown": breakdown,
        })

    # Extract relaxed violations & unscheduled items
    relaxed_diagnostics: List[Dict[str, str]] = []
    unscheduled_sessions: List[Dict[str, Any]] = []
    unscheduled_hours = 0

    if relaxed:
        for fid, ov in fac_week_over.items():
            val = int(solver.Value(ov))
            if val > 0:
                needed = max_fac_week + val
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_faculty_week",
                    "title": f"Weekly limit relaxed for {fac_name_map.get(fid, fid)} ({fid})",
                    "reason": f"Assigned {needed} hrs/wk, which is +{val} hr(s) above your limit of {max_fac_week} hrs/wk.",
                    "suggestion": (
                        f"Increase 'Max Classes/Week (Faculty)' to {needed}, or assign a co-teacher to share "
                        f"{fac_name_map.get(fid, fid)}'s load."
                    ),
                })
        for (fid, day), ov in fac_day_over.items():
            val = int(solver.Value(ov))
            if val > 0:
                needed = max_fac_day + val
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_faculty_day",
                    "title": f"Daily limit relaxed for {fac_name_map.get(fid, fid)} ({fid}) on {active_days[day]}",
                    "reason": f"Scheduled {needed} hrs on {active_days[day]}, +{val} hr(s) above limit {max_fac_day}.",
                    "suggestion": f"Raise 'Max Classes/Day (Faculty)' to {needed} or widen {fid}'s available days.",
                })
        for (cid, day), ov in course_lab_day_over.items():
            val = int(solver.Value(ov))
            if val > 0:
                needed = max_lab_day_course + val
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_course_lab_day",
                    "title": f"Daily lab limit relaxed for {cid} on {active_days[day]}",
                    "reason": f"Scheduled {needed} lab hrs on {active_days[day]}, +{val} hr(s) above limit {max_lab_day_course}.",
                    "suggestion": f"Increase 'Max Lab Hours/Day (Course)' to {needed} in Settings.",
                })
        for (cid, sid, day), ov in cs_lec_day_over.items():
            val = int(solver.Value(ov))
            if val > 0:
                needed = max_daily_lec_sub + val
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_subject_daily_lec",
                    "title": f"Multiple lectures scheduled for {sid} ({cid}) on {active_days[day]}",
                    "reason": f"Scheduled {needed} lectures on {active_days[day]} (limit {max_daily_lec_sub}).",
                    "suggestion": f"Raise 'Max Daily Lectures/Subject' to {needed} or add a working day.",
                })
        for (cid, day), under in empty_day_under.items():
            val = int(solver.Value(under))
            if val > 0:
                target_min = min(min_classes_day_course, course_total_req.get(cid, 0) // num_days)
                actual = max(0, target_min - val)
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_min_classes_day",
                    "title": f"Low/blank day for {cid} on {active_days[day]}",
                    "reason": (
                        f"Only {actual} hr(s) could be scheduled on {active_days[day]} "
                        f"(minimum target was {target_min} hr/day)."
                    ),
                    "suggestion": (
                        "Check if faculty/room availability blocks that day, or lower "
                        "'Min Classes/Day (Course)' in Settings."
                    ),
                })
        for (cid, day), gov in gap_day_over.items():
            val = int(solver.Value(gov))
            if val > 0:
                needed = max_gap_day_course + val
                relaxed_diagnostics.append({
                    "severity": "warning",
                    "category": "relaxed_max_gap_day",
                    "title": f"Extra gap needed for {cid} on {active_days[day]}",
                    "reason": (
                        f"Day required {needed} free gap slot(s), exceeding your "
                        f"'Max Gap Hrs/Day' setting of {max_gap_day_course}."
                    ),
                    "suggestion": (
                        f"Raise 'Max Gap Hrs/Day (Course)' to {needed} in Settings, or adjust "
                        f"visiting faculty / break timings."
                    ),
                })

        for sub in subjects:
            cid, sid = sub["course_id"], sub["subject_id"]
            ml = int(solver.Value(unsched_lec[(cid, sid)])) if (cid, sid) in unsched_lec else 0
            m2 = int(solver.Value(unsched_lab2[(cid, sid)])) if (cid, sid) in unsched_lab2 else 0
            m1 = int(solver.Value(unsched_lab1[(cid, sid)])) if (cid, sid) in unsched_lab1 else 0
            missing_h = ml + m2 * 2 + m1
            if missing_h <= 0:
                continue
            unscheduled_hours += missing_h
            p_fac = subject_possible_fac.get(sid, [])
            p_labs = [l["lab_id"] for l in labs if sid in lab_subjects_map[l["lab_id"]]]
            if not p_fac:
                why = f"No faculty is assigned to subject '{sid}'."
                fix = f"Go to Data Tables → Faculty and add '{sid}' to an eligible teacher."
            elif (m2 > 0 or m1 > 0) and not p_labs:
                why = f"No lab room is configured for subject '{sid}'."
                fix = f"Go to Data Tables → Labs and add '{sid}' to a lab."
            elif m2 > 0 and all(fac_cap_map[f]["valid_2h_windows"] == 0 for f in p_fac):
                why = "Assigned faculty has no consecutive 2-hour non-break window available."
                fix = "Expand faculty availability timing or reposition Tea/Lunch breaks in Settings."
            elif all(fac_cap_map[f]["total_free_slots"] == 0 for f in p_fac):
                why = "Assigned faculty has 0 available time slots in the week."
                fix = "Update faculty availability timing in Data Tables → Faculty → Set Timing."
            else:
                fac_desc = ", ".join(
                    f"{f} ({fac_cap_map[f]['total_free_slots']} free slots)" for f in p_fac
                )
                why = (
                    f"Could not place without a hard clash (course/faculty/room/lab or break rule). "
                    f"Eligible faculty: {fac_desc}."
                )
                fix = "Add more free slots/co-teacher for this faculty, add a room/lab, or enable Saturday."

            unscheduled_sessions.append({
                "course_id": cid,
                "subject_id": sid,
                "subject_name": sub.get("subject_name") or sid,
                "missing_lecture_hours": ml,
                "missing_lab2h_blocks": m2,
                "missing_lab1h_blocks": m1,
                "missing_total_hours": missing_h,
                "reason": why,
                "suggestion": fix,
            })
            relaxed_diagnostics.append({
                "severity": "error",
                "category": "unscheduled_session",
                "title": f"Unscheduled: {sub.get('subject_name') or sid} ({cid}) — {missing_h} hr(s) left out",
                "reason": why,
                "suggestion": fix,
            })

    return {
        "status": "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE",
        "wall_time": solver.WallTime(),
        "max_faculty_day": int(solver.Value(max_f_load)),
        "max_course_day": int(solver.Value(max_s_load)),
        "total_gaps": int(solver.Value(total_gaps)),
        "assignments": assignments,
        "workload_report": workload_report,
        "shared_subject_distribution": shared_distribution,
        "relaxed_diagnostics": relaxed_diagnostics,
        "unscheduled_sessions": unscheduled_sessions,
        "unscheduled_hours": unscheduled_hours,
        "relaxed": relaxed and (len(relaxed_diagnostics) > 0),
        "partial": unscheduled_hours > 0,
    }


def solve_timetable_ortools(
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    mode: str,
    log_fn: Callable[[str], None],
    cancel_event: threading.Event,
    accept_best_event: Optional[threading.Event] = None,
    progress_fn: Optional[Callable[[int, int, float], None]] = None,
) -> Dict[str, Any]:
    """
    Resilient 3-stage OR-Tools CP-SAT solver:
      1. Strict solve in requested mode ('compact' or 'flexible') with 1 fixed teacher per batch
         and capacity-aware balanced load division across multi-teacher subjects.
      2. If 'compact' is infeasible, auto-fallback to 'flexible', diagnose exact gap root causes,
         and STILL produce a complete clash-free timetable.
      3. If even 'flexible' (or pre-check) has blockers, run Best-Effort Relaxed Solver so all
         remaining feasible classes STILL get generated, returning detailed actionable diagnostics.
    """
    requested_mode = "flexible" if mode == "flexible" else "compact"
    log_fn("--- Quantum Scheduler v6.0 (FastAPI + OR-Tools CP-SAT) ---")
    log_fn(f"Requested mode: {requested_mode.upper()} Schedule")

    courses = entities.get("courses", [])
    subjects = entities.get("subjects", [])
    faculty = entities.get("faculty", [])
    rooms = entities.get("rooms", [])
    slots = settings.get("slots", [])

    # Only truly empty datasets cannot produce any timetable at all
    if not courses or not subjects or not faculty or not rooms or not slots:
        missing = []
        if not courses:
            missing.append("courses")
        if not subjects:
            missing.append("subjects")
        if not faculty:
            missing.append("faculty")
        if not rooms:
            missing.append("classrooms")
        if not slots:
            missing.append("daily time slots")
        msg = f"Cannot generate timetable — missing required data: {', '.join(missing)}."
        log_fn(f"ERROR: {msg}")
        return {
            "success": False,
            "cancelled": False,
            "error": msg,
            "assignments": [],
            "workload_report": [],
            "metrics": {"diagnostics": [{"severity": "error", "category": "empty_data", "title": "Missing core data", "reason": msg, "suggestion": "Add records in Data Tables / Settings and retry."}]},
        }

    active_days, sat_slot_limit = compute_active_days(settings)
    num_slots = len(slots)
    invalid_2h_starts = compute_invalid_2h_starts(settings)
    max_fac_day = int(settings.get("max_classes_per_day_faculty", 5))
    max_fac_week = int(settings.get("max_classes_per_week_faculty", 25))
    time_limit = max(10, min(int(settings.get("solver_time_limit", 120)), 600))

    log_fn(
        f"Calendar: {len(active_days)} days ({', '.join(active_days)}), "
        f"{num_slots} slots/day, time limit {time_limit}s"
    )

    fac_cap_map = {
        f["faculty_id"]: _faculty_capacity_info(
            f.get("availability"), active_days, sat_slot_limit, num_slots,
            max_fac_day, max_fac_week, invalid_2h_starts
        )
        for f in faculty
    }

    precheck = run_precheck(entities, settings)
    for w in precheck["warnings"]:
        log_fn(f"Warning: {w}")

    structural_issues = _analyze_structural_issues(
        entities, settings, active_days, sat_slot_limit, num_slots, invalid_2h_starts, fac_cap_map
    )

    # Deduplicated diagnostics accumulator
    diagnostics: List[Dict[str, str]] = []
    seen_diag = set()

    def add_diag(items: List[Dict[str, str]]) -> None:
        for d in items:
            key = (d.get("category"), d.get("title"))
            if key not in seen_diag:
                seen_diag.add(key)
                diagnostics.append(d)

    effective_mode = requested_mode
    fallback_used = False
    chosen_res: Optional[Dict[str, Any]] = None

    # Skip impossible strict pass if clear structural blockers already exist
    if structural_issues:
        log_fn("Structural constraint conflict(s) detected before strict solve:")
        for issue in structural_issues:
            log_fn(f"  [!] {issue['title']}: {issue['reason']}")
        log_fn("Skipping strict pass — running BEST-EFFORT solver so remaining timetable still generates...")
        add_diag(structural_issues)
        fallback_used = True
        effective_mode = "best_effort"
        chosen_res = _build_and_solve(
            entities, settings, "flexible", min(time_limit, 90), log_fn, cancel_event,
            relaxed=True, accept_best_event=accept_best_event, progress_fn=progress_fn,
        )
    else:
        # Stage 1: Exact requested mode
        res1 = _build_and_solve(
            entities, settings, requested_mode, time_limit, log_fn, cancel_event,
            relaxed=False, accept_best_event=accept_best_event, progress_fn=progress_fn,
        )
        if res1["status"] == "CANCELLED":
            log_fn("Solver cancelled by user.")
            return {
                "success": False,
                "cancelled": True,
                "error": "Generation cancelled by user.",
                "assignments": [],
                "workload_report": [],
                "metrics": {},
            }
        if res1["status"] in ("OPTIMAL", "FEASIBLE"):
            chosen_res = res1
        else:
            # Stage 2: If Compact failed, auto-fallback to Flexible AND explain exact gap reasons!
            if requested_mode == "compact":
                log_fn(
                    "DIAGNOSIS: Strict COMPACT (zero-gap) mode is infeasible under current constraints."
                )
                log_fn(
                    "Auto-fallback: Running FLEXIBLE mode (minimal gaps) so your timetable is NOT stopped..."
                )
                fallback_used = True
                effective_mode = "flexible"
                res2 = _build_and_solve(
                    entities, settings, "flexible", min(time_limit, 120), log_fn, cancel_event,
                    relaxed=False, accept_best_event=accept_best_event, progress_fn=progress_fn,
                )
                if res2["status"] == "CANCELLED":
                    log_fn("Solver cancelled by user.")
                    return {
                        "success": False,
                        "cancelled": True,
                        "error": "Generation cancelled by user.",
                        "assignments": [],
                        "workload_report": [],
                        "metrics": {},
                    }
                if res2["status"] in ("OPTIMAL", "FEASIBLE"):
                    chosen_res = res2
                    gap_explanations = _explain_gaps_in_solution(
                        res2["assignments"], entities, settings, active_days,
                        sat_slot_limit, num_slots, invalid_2h_starts
                    )
                    if gap_explanations:
                        add_diag(gap_explanations)
                    else:
                        add_diag([{
                            "severity": "warning",
                            "category": "compact_infeasible",
                            "title": "Compact (strict zero-gap) mode could not pack all classes",
                            "reason": (
                                "Zero-gap packing failed due to combined room, lab, break, and faculty constraints, "
                                "so Flexible mode was used automatically."
                            ),
                            "suggestion": "Review the generated timetable — keep Flexible mode or relax daily/break limits.",
                        }])

            # Stage 3: Best-Effort Relaxed Solver when even Flexible is infeasible
            if chosen_res is None:
                log_fn(
                    "DIAGNOSIS: Strict FLEXIBLE mode is also infeasible — launching BEST-EFFORT solver "
                    "to generate maximum possible timetable and pinpoint exact blockers..."
                )
                fallback_used = True
                effective_mode = "best_effort"
                chosen_res = _build_and_solve(
                    entities, settings, "flexible", min(time_limit, 90), log_fn, cancel_event,
                    relaxed=True, accept_best_event=accept_best_event, progress_fn=progress_fn,
                )

    if chosen_res is None or chosen_res["status"] == "CANCELLED":
        log_fn("Solver cancelled by user.")
        return {
            "success": False,
            "cancelled": True,
            "error": "Generation cancelled by user.",
            "assignments": [],
            "workload_report": [],
            "metrics": {},
        }

    if chosen_res["status"] not in ("OPTIMAL", "FEASIBLE"):
        msg = "Solver could not find a solution within the time limit."
        log_fn(f"FAILURE: {msg}")
        return {
            "success": False,
            "cancelled": False,
            "error": msg,
            "assignments": [],
            "workload_report": [],
            "metrics": {"diagnostics": diagnostics},
        }

    add_diag(chosen_res.get("relaxed_diagnostics", []))

    # Log clear summary, root causes & shared-subject distribution
    status_label = chosen_res["status"]
    if chosen_res["partial"]:
        log_fn(
            f"PARTIAL TIMETABLE GENERATED ({status_label} best-effort in {chosen_res['wall_time']:.2f}s): "
            f"{len(chosen_res['assignments'])} sessions scheduled, {chosen_res['unscheduled_hours']} hr(s) left out."
        )
    elif chosen_res["relaxed"]:
        log_fn(
            f"RELAXED TIMETABLE GENERATED ({status_label} in {chosen_res['wall_time']:.2f}s): "
            f"All classes scheduled with minor policy limit relaxation(s) — see diagnostics below."
        )
    elif fallback_used:
        log_fn(
            f"FALLBACK SUCCESS ({effective_mode.upper()} {status_label} in {chosen_res['wall_time']:.2f}s): "
            f"All classes scheduled with {chosen_res['total_gaps']} gap(s)."
        )
    else:
        log_fn(
            f"SUCCESS: {status_label} solution found in {chosen_res['wall_time']:.2f}s "
            f"(max faculty/day: {chosen_res['max_faculty_day']}, "
            f"max course/day: {chosen_res['max_course_day']}, gaps: {chosen_res['total_gaps']})"
        )

    if diagnostics:
        log_fn("--- Diagnostics & Root Cause Analysis ---")
        for d in diagnostics:
            log_fn(f"[{d['severity'].upper()}] {d['title']}")
            log_fn(f"  Why: {d['reason']}")
            log_fn(f"  Fix: {d['suggestion']}")
        log_fn("-----------------------------------------")

    if chosen_res["shared_subject_distribution"]:
        log_fn("--- Shared Subject Load Division (1 Fixed Teacher per Batch) ---")
        for item in chosen_res["shared_subject_distribution"]:
            parts = [
                f"{b['faculty_id']}: {b['batches']} batch(es) / {b['hours']}h ({', '.join(b['courses']) or 'none'})"
                for b in item["faculty_breakdown"]
            ]
            log_fn(f"- {item['subject_name']} ({item['subject_id']}): " + " | ".join(parts))
        log_fn("----------------------------------------------------------------")

    log_fn("--- Faculty Weekly Workload Report ---")
    for row in chosen_res["workload_report"]:
        tag = f" [{row['faculty_type']}]" if row.get("custom_timing") else ""
        log_fn(
            f"- {row['faculty_name']} ({row['faculty_id']}){tag}: "
            f"{row['weekly_hours']}/{row['effective_capacity']} hrs"
        )
    log_fn("--------------------------------------")

    return {
        "success": True,
        "cancelled": False,
        "error": "",
        "assignments": chosen_res["assignments"],
        "workload_report": chosen_res["workload_report"],
        "metrics": {
            "status": status_label,
            "requested_mode": requested_mode,
            "effective_mode": effective_mode,
            "fallback_used": fallback_used,
            "relaxed": bool(chosen_res["relaxed"]),
            "partial": bool(chosen_res["partial"]),
            "unscheduled_hours": int(chosen_res["unscheduled_hours"]),
            "unscheduled_sessions": chosen_res["unscheduled_sessions"],
            "diagnostics": diagnostics,
            "shared_subject_distribution": chosen_res["shared_subject_distribution"],
            "solve_seconds": round(chosen_res["wall_time"], 2),
            "max_faculty_day": chosen_res["max_faculty_day"],
            "max_course_day": chosen_res["max_course_day"],
            "total_gaps": chosen_res["total_gaps"],
            "total_sessions": len(chosen_res["assignments"]),
        },
    }
