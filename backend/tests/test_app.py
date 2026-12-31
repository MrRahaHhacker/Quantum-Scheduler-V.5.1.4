import io

from openpyxl import load_workbook

from backend.auth import (
    create_session_token,
    hash_password,
    is_auth_enabled,
    verify_password,
    verify_session_token,
)
from backend.data_utils import (
    compute_invalid_2h_starts,
    is_faculty_slot_available,
    parse_and_validate_csv,
    parse_faculty_availability,
    run_precheck,
)
from backend.db import DEFAULT_SETTINGS
from backend.excel_export import generate_excel_bytes


def test_auth_toggle_defaults_off_for_testing(monkeypatch):
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    assert is_auth_enabled() is False
    monkeypatch.setenv("AUTH_ENABLED", "true")
    assert is_auth_enabled() is True


def test_faculty_availability_default_and_visiting_window():
    default_avail = parse_faculty_availability("")
    assert default_avail["mode"] == "default"
    assert is_faculty_slot_available(default_avail, "Monday", 0)
    assert is_faculty_slot_available(default_avail, "Friday", 6)

    visiting = parse_faculty_availability({
        "mode": "custom",
        "faculty_type": "Visiting",
        "earliest_slot": 2,
        "latest_slot": 4,
        "unavailable_days": ["Wednesday"],
        "unavailable_slots": {"Monday": [3]},
    })
    assert not is_faculty_slot_available(visiting, "Monday", 0)
    assert not is_faculty_slot_available(visiting, "Monday", 3)
    assert is_faculty_slot_available(visiting, "Monday", 2)
    assert not is_faculty_slot_available(visiting, "Wednesday", 2)
    assert not is_faculty_slot_available(visiting, "Friday", 5)


def test_scrypt_and_session_tokens():
    h = hash_password("TestSecret123")
    assert verify_password("TestSecret123", h)
    assert not verify_password("WrongPass", h)
    tok = create_session_token("admin")
    payload = verify_session_token(tok)
    assert payload is not None and payload["sub"] == "admin"


def test_csv_skips_comments_and_deduplicates_rooms():
    subjects_csv = b"subject_id,subject_name,course_id,lecture_hours,lab_hours\n## FY-CT/IT-A,,,,\nOS,Operating System ,FY-CT/IT-A,2,2\n"
    parsed_sub = parse_and_validate_csv("subjects", subjects_csv)
    assert not parsed_sub["errors"]
    assert len(parsed_sub["valid_rows"]) == 1
    assert parsed_sub["valid_rows"][0]["subject_name"] == "Operating System"
    assert len(parsed_sub["skipped_rows"]) == 1

    rooms_csv = b"room_id,capacity,course_id\nR9,40,\nR9,40,\n"
    parsed_rooms = parse_and_validate_csv("rooms", rooms_csv)
    assert len(parsed_rooms["valid_rows"]) == 1
    assert len(parsed_rooms["skipped_rows"]) == 1


def test_precheck_handles_special_char_subject_ids():
    entities = {
        "courses": [{"course_id": "TY-IT", "course_name": "TY B.Tech (IT)"}],
        "subjects": [
            {
                "course_id": "TY-IT",
                "subject_id": "W&C.S",
                "subject_name": "Web & Cloud Security",
                "lecture_hours": 2,
                "lab_hours": 2,
            }
        ],
        "faculty": [{"faculty_id": "AK", "faculty_name": "Amruta Kapare", "subjects": "W&C.S"}],
        "rooms": [{"room_id": "R7", "capacity": 40, "course_id": "TY-IT"}],
        "labs": [{"lab_id": "L-5", "subject_id": "W&C.S", "capacity": 40}],
    }
    res = run_precheck(entities, DEFAULT_SETTINGS)
    assert res["ready"], res["blockers"]


def test_dynamic_breaks_block_2h_lab_starts():
    invalid = compute_invalid_2h_starts(DEFAULT_SETTINGS)
    # Break after slot 2 (0-indexed 1), break after slot 4 (0-indexed 3), and last slot (6)
    assert invalid == {1, 3, 6}


def test_excel_export_preserves_exact_legacy_colors():
    entities = {
        "courses": [{"course_id": "C1", "course_name": "Div-A"}],
        "subjects": [{"course_id": "C1", "subject_id": "OS", "subject_name": "Operating System", "lecture_hours": 1, "lab_hours": 2}],
        "faculty": [{"faculty_id": "F1", "faculty_name": "Prof A", "subjects": "OS"}],
        "rooms": [{"room_id": "R1", "capacity": 40, "course_id": "C1"}],
        "labs": [{"lab_id": "L1", "subject_id": "OS", "capacity": 40}],
    }
    assignments = [
        {"course_id": "C1", "subject_id": "OS", "faculty_id": "F1", "day_index": 0, "slot_index": 0, "duration": 1, "location_id": "R1", "session_type": "Lecture"},
        {"course_id": "C1", "subject_id": "OS", "faculty_id": "F1", "day_index": 1, "slot_index": 2, "duration": 2, "location_id": "L1", "session_type": "Lab2H"},
    ]
    xlsx = generate_excel_bytes("course", entities, DEFAULT_SETTINGS, assignments)
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb.active
    assert ws["A1"].fill.start_color.rgb.endswith("E800A3")
    assert ws["B2"].fill.start_color.rgb.endswith("BDD7EE")
    assert ws["B4"].fill.start_color.rgb.endswith("FFFF00")
    assert ws["C5"].fill.start_color.rgb.endswith("C0C0C0")
