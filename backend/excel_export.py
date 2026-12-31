import io
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .data_utils import compute_active_days

# Exact legacy color scheme preserved from original Quantum Scheduler
HEADER_FILL = PatternFill(start_color="E800A3", end_color="E800A3", fill_type="solid")  # Magenta
BREAK_FILL = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")   # Yellow
LECTURE_FILL = PatternFill(start_color="BDD7EE", end_color="BDD7EE", fill_type="solid") # Light Blue
LAB_FILL = PatternFill(start_color="C0C0C0", end_color="C0C0C0", fill_type="solid")     # Grey

HEADER_FONT = Font(color="FFFFFF", bold=True)
TIME_FONT = Font(bold=True)
THIN_SIDE = Side(style="thin")
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
CELL_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)


def sanitize_sheet_name(name: str, used: set) -> str:
    invalid_chars = ["*", ":", "/", "\\", "?", "[", "]"]
    clean = str(name)
    for ch in invalid_chars:
        clean = clean.replace(ch, "")
    clean = clean.strip() or "Sheet"
    candidate = clean[:31]
    idx = 1
    while candidate in used:
        suffix = f"_{idx}"
        candidate = clean[: 31 - len(suffix)] + suffix
        idx += 1
    used.add(candidate)
    return candidate


def _safe_excel_text(value: Any) -> str:
    """Prefix values starting with spreadsheet formula triggers so Excel treats them as literal text."""
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def build_row_timeline(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Interleave teaching slots and named breaks in chronological order."""
    slots = settings.get("slots", [])
    breaks = settings.get("breaks", [])
    breaks_by_after: Dict[int, List[Dict[str, Any]]] = {}
    for br in breaks:
        try:
            after = int(br.get("after_slot", 0))
        except Exception:
            continue
        breaks_by_after.setdefault(after, []).append(br)

    rows: List[Dict[str, Any]] = []
    # Optional breaks before slot 1
    for br in breaks_by_after.get(0, []):
        rows.append({"kind": "break", "label": br.get("label") or f"{br.get('start','')} - {br.get('end','')}", "name": br.get("name", "Break")})

    for idx, sl in enumerate(slots):
        label = sl.get("label") or f"{sl.get('start','')} - {sl.get('end','')}"
        rows.append({"kind": "slot", "slot_index": idx, "label": label})
        for br in breaks_by_after.get(idx + 1, []):
            rows.append({"kind": "break", "label": br.get("label") or f"{br.get('start','')} - {br.get('end','')}", "name": br.get("name", "Break")})

    return rows


def _apply_formatting(ws) -> None:
    # Header row
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CELL_ALIGNMENT
        cell.border = CELL_BORDER

    # Body rows
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = CELL_BORDER
            cell.alignment = CELL_ALIGNMENT
            text = str(cell.value or "")
            if cell.column == 1:
                cell.font = TIME_FONT
            elif text and ("[Break]" in text or text in ("Tea Break", "Lunch Break") or "Break" in text and "[" not in text):
                cell.fill = BREAK_FILL
            elif "[Lab]" in text:
                cell.fill = LAB_FILL
            elif "[Lecture]" in text:
                cell.fill = LECTURE_FILL

    # Auto-adjust column widths
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        max_len = 14
        for row_idx in range(1, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                for line in str(val).split("\n"):
                    if len(line) > max_len:
                        max_len = len(line)
        ws.column_dimensions[col_letter].width = min(max_len + 4, 48)

    # Row height matching legacy output
    for row_idx in range(1, ws.max_row + 1):
        ws.row_dimensions[row_idx].height = 45


def generate_excel_bytes(
    kind: str,
    entities: Dict[str, List[Dict[str, Any]]],
    settings: Dict[str, Any],
    assignments: List[Dict[str, Any]],
) -> bytes:
    """Build a color-formatted .xlsx workbook in memory for course, faculty, or lab view."""
    active_days, _ = compute_active_days(settings)
    timeline = build_row_timeline(settings)

    course_name_map = {c["course_id"]: c["course_name"] for c in entities.get("courses", [])}
    fac_name_map = {f["faculty_id"]: f["faculty_name"] for f in entities.get("faculty", [])}
    sub_name_map = {
        (s["course_id"], s["subject_id"]): s["subject_name"]
        for s in entities.get("subjects", [])
    }

    wb = Workbook()
    # Remove default blank sheet once we add real ones
    default_ws = wb.active
    used_names = set()

    if kind == "course":
        sheet_entities = [(c["course_id"], f"C_{c['course_name']}") for c in entities.get("courses", [])]
    elif kind == "faculty":
        sheet_entities = [(f["faculty_id"], f"F_{f['faculty_name']}") for f in entities.get("faculty", [])]
    elif kind == "lab":
        sheet_entities = [(l["lab_id"], f"Lab_{l['lab_id']}") for l in entities.get("labs", [])]
    else:
        raise ValueError(f"Unsupported export kind '{kind}'.")

    for entity_id, raw_sheet_name in sheet_entities:
        ws = wb.create_sheet(title=sanitize_sheet_name(raw_sheet_name, used_names))
        ws.append([""] + active_days)

        grid: Dict[tuple, str] = {}
        for a in assignments:
            match = (
                (kind == "course" and a["course_id"] == entity_id)
                or (kind == "faculty" and a["faculty_id"] == entity_id)
                or (kind == "lab" and "Lab" in a["session_type"] and a["location_id"] == entity_id)
            )
            if not match:
                continue

            sub_name = sub_name_map.get((a["course_id"], a["subject_id"]), a["subject_id"])
            fac_name = fac_name_map.get(a["faculty_id"], a["faculty_id"])
            course_name = course_name_map.get(a["course_id"], a["course_id"])
            type_tag = "Lab" if "Lab" in a["session_type"] else "Lecture"

            if kind == "course":
                entry = _safe_excel_text(f"{sub_name}\n({fac_name})\n@{a['location_id']} [{type_tag}]")
            elif kind == "faculty":
                entry = _safe_excel_text(f"{sub_name}\n({course_name})\n@{a['location_id']} [{type_tag}]")
            else:
                entry = _safe_excel_text(f"{sub_name}\n({course_name})\n- {fac_name} - [Lab]")

            for offset in range(int(a.get("duration", 1))):
                grid[(a["slot_index"] + offset, a["day_index"])] = entry

        for row_item in timeline:
            if row_item["kind"] == "break":
                break_label = _safe_excel_text(row_item["name"])
                ws.append([_safe_excel_text(row_item["label"])] + [break_label for _ in active_days])
            else:
                s_idx = row_item["slot_index"]
                ws.append([_safe_excel_text(row_item["label"])] + [grid.get((s_idx, d_idx), "") for d_idx in range(len(active_days))])

        _apply_formatting(ws)

    if len(wb.worksheets) > 1 and default_ws in wb.worksheets:
        wb.remove(default_ws)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
