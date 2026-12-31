import collections
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ortools.sat.python import cp_model

from .data_utils import (
    compute_active_days,
    compute_invalid_2h_starts,
    is_faculty_slot_available,
    run_precheck,
    split_csv_list,
)


class _ProgressCallback(cp_model.CpSolverSolutionCallback):
    def __init__(self, log_fn: Callable[[str], None], cancel_event: threading.Event):
        super().__init__()
        self._log_fn = log_fn
        self._cancel_event = cancel_event
        self.solutions = 0
        self._last_log = 0.0

    def on_solution_callback(self):
        self.solutions += 1
        now = time.monotonic()
        if self._cancel_event.is_set():
            self.StopSearch()
            return
        if self.solutions == 1 or now - self._last_log >= 2.0:
            self._last_log = now
            self._log_fn(
                f"Feasible solution #{self.solutions} found (objective: {int(self.ObjectiveValue())}, elapsed: {self.WallTime():.1f}s)"
            )


def solve_timetable_ortools(
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    mode: str,
    log_fn: Callable[[str], None],
    cancel_event: threading.Event,
) -> Dict[str, Any]:
    """Run Google OR-Tools CP-SAT in-process with dynamic rules and indexed constraint buckets."""
    schedule_mode = "flexible" if mode == "flexible" else "compact"
    log_fn("--- Quantum Scheduler v6.0 (FastAPI + OR-Tools CP-SAT) ---")
    log_fn(f"Selected mode: {schedule_mode.upper()} Schedule")

    precheck = run_precheck(entities, settings)
    if not precheck["ready"]:
        log_fn("Pre-check failed — cannot start solver:")
        for b in precheck["blockers"]:
            log_fn(f"  - {b}")
        return {
            "success": False,
            "cancelled": False,
            "error": "Data validation failed. Resolve the blockers above before generating.",
            "assignments": [],
            "workload_report": [],
            "metrics": {},
        }

    for w in precheck["warnings"]:
        log_fn(f"Warning: {w}")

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
    time_limit = max(10, min(int(settings.get("solver_time_limit", 120)), 600))

    log_fn(
        f"Calendar: {num_days} days ({', '.join(active_days)}), {num_slots} slots/day, "
        f"time limit {time_limit}s"
    )

    def max_slot_for_day(d: int) -> int:
        if sat_slot_limit > 0 and active_days[d] == "Saturday":
            return sat_slot_limit
        return num_slots

    model = cp_model.CpModel()

    # Precompute lookup maps (exact matching — fixes legacy regex bug on IDs like W&C.S / C & PD)
    faculty_subjects_map = {f["faculty_id"]: set(split_csv_list(f["subjects"])) for f in faculty}
    faculty_avail_map = {f["faculty_id"]: f.get("availability") for f in faculty}
    lab_subjects_map = {l["lab_id"]: set(split_csv_list(l["subject_id"])) for l in labs}
    general_rooms = [r["room_id"] for r in rooms if not (r.get("course_id") or "").strip()]

    # Indexed occupancy buckets avoid rebuilding merged dicts inside loops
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
    cs_fac_vars = collections.defaultdict(list)  # (course, subject, fac) -> [vars]
    cs_lec_day = collections.defaultdict(list)   # (course, subject, day) -> [vars]
    cs_lab_day = collections.defaultdict(list)   # (course, subject, day) -> [(var, dur)]
    course_lab_day = collections.defaultdict(list)  # (course, day) -> [(var, dur)]
    course_day_dur = collections.defaultdict(list)  # (course, day) -> [(var, dur)]
    fac_day_dur = collections.defaultdict(list)     # (fac, day) -> [(var, dur)]
    fac_week_dur = collections.defaultdict(list)    # fac -> [(var, dur)]

    log_fn("Step 1: Building CP-SAT variables...")
    for sub in subjects:
        if cancel_event.is_set():
            return {"success": False, "cancelled": True, "error": "Cancelled.", "assignments": [], "workload_report": [], "metrics": {}}
        cid = sub["course_id"]
        sid = sub["subject_id"]
        lec_h = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        possible_fac = [f["faculty_id"] for f in faculty if sid in faculty_subjects_map[f["faculty_id"]]]

        dedicated_rooms = [r["room_id"] for r in rooms if (r.get("course_id") or "").strip() == cid]
        lec_rooms = dedicated_rooms if dedicated_rooms else general_rooms
        possible_labs = [l["lab_id"] for l in labs if sid in lab_subjects_map[l["lab_id"]]]

        num_2h = lab_h // 2
        num_1h = lab_h % 2

        safe_tag = f"{cid}_{sid}".replace(" ", "_").replace("/", "_").replace("&", "_").replace(".", "_").replace("-", "_")

        for fid in possible_fac:
            safe_fid = fid.replace(" ", "_").replace("&", "_").replace("-", "_")
            fac_avail = faculty_avail_map.get(fid)
            if lec_h > 0:
                for room in lec_rooms:
                    for day in range(num_days):
                        day_name = active_days[day]
                        day_cap = max_slot_for_day(day)
                        for slot in range(day_cap):
                            if not is_faculty_slot_available(fac_avail, day_name, slot):
                                continue
                            v = model.NewBoolVar(f"L_{safe_tag}_{safe_fid}_{day}_{slot}_{room}")
                            key = (cid, sid, fid, day, slot, room, "Lecture")
                            lec_vars[key] = v
                            course_slot_occ[(cid, day, slot)].append(v)
                            fac_slot_occ[(fid, day, slot)].append(v)
                            room_slot_occ[(room, day, slot)].append(v)
                            cs_lec_vars[(cid, sid)].append(v)
                            cs_fac_vars[(cid, sid, fid)].append(v)
                            cs_lec_day[(cid, sid, day)].append(v)
                            course_day_dur[(cid, day)].append((v, 1))
                            fac_day_dur[(fid, day)].append((v, 1))
                            fac_week_dur[fid].append((v, 1))

            if lab_h > 0:
                for lab in possible_labs:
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
                                v = model.NewBoolVar(f"L2_{safe_tag}_{safe_fid}_{day}_{slot}_{lab}")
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
                                cs_lab_day[(cid, sid, day)].append((v, 2))
                                course_lab_day[(cid, day)].append((v, 2))
                                course_day_dur[(cid, day)].append((v, 2))
                                fac_day_dur[(fid, day)].append((v, 2))
                                fac_week_dur[fid].append((v, 2))
                        if num_1h > 0:
                            for slot in range(day_cap):
                                if not is_faculty_slot_available(fac_avail, day_name, slot):
                                    continue
                                v = model.NewBoolVar(f"L1_{safe_tag}_{safe_fid}_{day}_{slot}_{lab}")
                                key = (cid, sid, fid, day, slot, lab, "Lab1H")
                                lab1_vars[key] = v
                                course_slot_occ[(cid, day, slot)].append(v)
                                fac_slot_occ[(fid, day, slot)].append(v)
                                lab_slot_occ[(lab, day, slot)].append(v)
                                cs_lab1_vars[(cid, sid)].append(v)
                                cs_fac_vars[(cid, sid, fid)].append(v)
                                cs_lab_day[(cid, sid, day)].append((v, 1))
                                course_lab_day[(cid, day)].append((v, 1))
                                course_day_dur[(cid, day)].append((v, 1))
                                fac_day_dur[(fid, day)].append((v, 1))
                                fac_week_dur[fid].append((v, 1))

    total_vars = len(lec_vars) + len(lab1_vars) + len(lab2_vars)
    log_fn(f"Variables created: {total_vars:,}")
    log_fn("Step 2: Applying hard constraints...")

    # Consistent teacher per (course, subject)
    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        possible_fac = [f["faculty_id"] for f in faculty if sid in faculty_subjects_map[f["faculty_id"]]]
        if len(possible_fac) > 1:
            choices = {
                fid: model.NewBoolVar(f"choice_{cid}_{sid}_{fid}".replace(" ", "_").replace("&", "_"))
                for fid in possible_fac
            }
            model.AddExactlyOne(choices.values())
            for fid, choice_var in choices.items():
                for v in cs_fac_vars.get((cid, sid, fid), []):
                    model.AddImplication(v, choice_var)

    # Exact required lecture & lab hours
    for sub in subjects:
        cid, sid = sub["course_id"], sub["subject_id"]
        lec_h = int(sub.get("lecture_hours", 0))
        lab_h = int(sub.get("lab_hours", 0))
        model.Add(sum(cs_lec_vars[(cid, sid)]) == lec_h)
        model.Add(sum(cs_lab2_vars[(cid, sid)]) == lab_h // 2)
        model.Add(sum(cs_lab1_vars[(cid, sid)]) == lab_h % 2)

    # Clash constraints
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

    # Daily lecture cap per (course, subject)
    for vars_list in cs_lec_day.values():
        if vars_list:
            model.Add(sum(vars_list) <= max_daily_lec_sub)

    # Daily lab cap per course and per (course, subject)
    for items in course_lab_day.values():
        model.Add(sum(v * d for v, d in items) <= max_lab_day_course)
    for items in cs_lab_day.values():
        model.Add(sum(v * d for v, d in items) <= 2)

    # Faculty daily & weekly workload limits
    for f in faculty:
        fid = f["faculty_id"]
        if fac_week_dur[fid]:
            model.Add(sum(v * d for v, d in fac_week_dur[fid]) <= max_fac_week)
        for day in range(num_days):
            items = fac_day_dur.get((fid, day), [])
            if items:
                model.Add(sum(v * d for v, d in items) <= max_fac_day)

    log_fn(f"Step 3: Setting '{schedule_mode.upper()}' objective...")
    gap_penalties = []
    for c in courses:
        cid = c["course_id"]
        for day in range(num_days):
            day_cap = max_slot_for_day(day)
            occ_bools = [model.NewBoolVar(f"occ_{cid}_{day}_{s}") for s in range(day_cap)]
            for s in range(day_cap):
                occ = course_slot_occ.get((cid, day, s), [])
                if not occ:
                    model.Add(occ_bools[s] == 0)
                else:
                    model.Add(sum(occ) >= 1).OnlyEnforceIf(occ_bools[s])
                    model.Add(sum(occ) == 0).OnlyEnforceIf(occ_bools[s].Not())

            if schedule_mode == "compact":
                for s in range(day_cap - 1):
                    model.AddImplication(occ_bools[s + 1], occ_bools[s])
            else:
                for s in range(1, day_cap - 1):
                    is_gap = model.NewBoolVar(f"gap_{cid}_{day}_{s}")
                    before = model.NewBoolVar(f"cb_{cid}_{day}_{s}")
                    after = model.NewBoolVar(f"ca_{cid}_{day}_{s}")
                    model.AddBoolOr(occ_bools[:s]).OnlyEnforceIf(before)
                    model.Add(sum(occ_bools[:s]) == 0).OnlyEnforceIf(before.Not())
                    model.AddBoolOr(occ_bools[s + 1 :]).OnlyEnforceIf(after)
                    model.Add(sum(occ_bools[s + 1 :]) == 0).OnlyEnforceIf(after.Not())
                    model.AddBoolAnd([occ_bools[s].Not(), before, after]).OnlyEnforceIf(is_gap)
                    model.AddBoolOr([occ_bools[s], before.Not(), after.Not()]).OnlyEnforceIf(is_gap.Not())
                    gap_penalties.append(is_gap)

    max_f_load = model.NewIntVar(0, max_fac_day, "max_f_load")
    max_s_load = model.NewIntVar(0, num_slots, "max_s_load")
    total_gaps = model.NewIntVar(0, len(gap_penalties) if gap_penalties else 0, "total_gaps")

    for items in fac_day_dur.values():
        model.Add(sum(v * d for v, d in items) <= max_f_load)
    for items in course_day_dur.values():
        model.Add(sum(v * d for v, d in items) <= max_s_load)
    model.Add(total_gaps == (sum(gap_penalties) if gap_penalties else 0))

    # Weighted objective strongly penalizes gaps in flexible mode
    model.Minimize(max_f_load * 5 + max_s_load * 5 + total_gaps * 20)

    log_fn("Step 4: Running OR-Tools CP-SAT solver...")
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_search_workers = 4

    callback = _ProgressCallback(log_fn, cancel_event)
    status = solver.Solve(model, callback)

    if cancel_event.is_set():
        log_fn("Solver cancelled by user.")
        return {
            "success": False,
            "cancelled": True,
            "error": "Generation cancelled by user.",
            "assignments": [],
            "workload_report": [],
            "metrics": {},
        }

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        status_label = "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE"
        log_fn(
            f"SUCCESS: {status_label} solution found in {solver.WallTime():.2f}s "
            f"(max faculty/day: {solver.Value(max_f_load)}, max course/day: {solver.Value(max_s_load)}, gaps: {solver.Value(total_gaps)})"
        )

        assignments = []
        workload = collections.defaultdict(int)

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

        fac_name_map = {f["faculty_id"]: f["faculty_name"] for f in faculty}
        workload_report = [
            {
                "faculty_id": fid,
                "faculty_name": fac_name_map.get(fid, fid),
                "weekly_hours": hours,
            }
            for fid, hours in sorted(workload.items())
        ]

        log_fn("--- Faculty Weekly Workload Report ---")
        for row in workload_report:
            log_fn(f"- {row['faculty_name']} ({row['faculty_id']}): {row['weekly_hours']} weekly hours")
        log_fn("--------------------------------------")

        return {
            "success": True,
            "cancelled": False,
            "error": "",
            "assignments": assignments,
            "workload_report": workload_report,
            "metrics": {
                "status": status_label,
                "solve_seconds": round(solver.WallTime(), 2),
                "max_faculty_day": int(solver.Value(max_f_load)),
                "max_course_day": int(solver.Value(max_s_load)),
                "total_gaps": int(solver.Value(total_gaps)),
                "total_sessions": len(assignments),
            },
        }

    log_fn("FAILURE: No feasible solution found for the current constraints.")
    if schedule_mode == "compact":
        log_fn("Suggestion: Switch to 'Flexible' mode or adjust slot/workload limits in Settings.")
    else:
        log_fn("Suggestion: Increase weekly/daily workload limits or add more labs/rooms.")
    return {
        "success": False,
        "cancelled": False,
        "error": "No feasible timetable found under current constraints.",
        "assignments": [],
        "workload_report": [],
        "metrics": {},
    }
