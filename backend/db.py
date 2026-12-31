import json
import os
from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/quantum_scheduler.db")

# Normalize legacy postgres:// URLs for SQLAlchemy 2.x
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

if DATABASE_URL.startswith("sqlite:///"):
    db_file = DATABASE_URL.replace("sqlite:///", "", 1)
    db_dir = os.path.dirname(os.path.abspath(db_file))
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

DEFAULT_SETTINGS = {
    "working_days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    "saturday_mode": "Off",  # Off | Half Day | Full Day
    "slots": [
        {"index": 0, "start": "09:00", "end": "10:00", "label": "09:00 - 10:00"},
        {"index": 1, "start": "10:00", "end": "11:00", "label": "10:00 - 11:00"},
        {"index": 2, "start": "11:15", "end": "12:15", "label": "11:15 - 12:15"},
        {"index": 3, "start": "12:15", "end": "13:15", "label": "12:15 - 01:15"},
        {"index": 4, "start": "14:00", "end": "15:00", "label": "02:00 - 03:00"},
        {"index": 5, "start": "15:00", "end": "16:00", "label": "03:00 - 04:00"},
        {"index": 6, "start": "16:00", "end": "17:00", "label": "04:00 - 05:00"},
    ],
    "breaks": [
        {"after_slot": 2, "name": "Tea Break", "start": "11:00", "end": "11:15", "label": "11:00 - 11:15"},
        {"after_slot": 4, "name": "Lunch Break", "start": "13:15", "end": "14:00", "label": "01:15 - 02:00"},
    ],
    "solver_time_limit": 120,
    "max_classes_per_day_faculty": 5,
    "max_classes_per_week_faculty": 25,
    "max_lab_hours_per_day_course": 3,
    "max_daily_lectures_per_subject": 1,
    "max_gap_hours_per_day_course": 1,
    "min_classes_per_day_course": 1,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AdminAccount(Base):
    __tablename__ = "admin_account"

    id = Column(Integer, primary_key=True, default=1)
    username = Column(String(64), nullable=False, default="admin")
    password_hash = Column(Text, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class AppSettings(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, default=1)
    working_days_json = Column(Text, nullable=False, default=lambda: json.dumps(DEFAULT_SETTINGS["working_days"]))
    saturday_mode = Column(String(20), nullable=False, default="Off")
    slots_json = Column(Text, nullable=False, default=lambda: json.dumps(DEFAULT_SETTINGS["slots"]))
    breaks_json = Column(Text, nullable=False, default=lambda: json.dumps(DEFAULT_SETTINGS["breaks"]))
    solver_time_limit = Column(Integer, nullable=False, default=120)
    max_classes_per_day_faculty = Column(Integer, nullable=False, default=5)
    max_classes_per_week_faculty = Column(Integer, nullable=False, default=25)
    max_lab_hours_per_day_course = Column(Integer, nullable=False, default=3)
    max_daily_lectures_per_subject = Column(Integer, nullable=False, default=1)
    max_gap_hours_per_day_course = Column(Integer, nullable=False, default=1)
    min_classes_per_day_course = Column(Integer, nullable=False, default=1)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    def to_dict(self) -> dict:
        return {
            "working_days": json.loads(self.working_days_json),
            "saturday_mode": self.saturday_mode,
            "slots": json.loads(self.slots_json),
            "breaks": json.loads(self.breaks_json),
            "solver_time_limit": self.solver_time_limit,
            "max_classes_per_day_faculty": self.max_classes_per_day_faculty,
            "max_classes_per_week_faculty": self.max_classes_per_week_faculty,
            "max_lab_hours_per_day_course": self.max_lab_hours_per_day_course,
            "max_daily_lectures_per_subject": self.max_daily_lectures_per_subject,
            "max_gap_hours_per_day_course": self.max_gap_hours_per_day_course,
            "min_classes_per_day_course": self.min_classes_per_day_course,
        }


class Course(Base):
    __tablename__ = "courses"

    course_id = Column(String(64), primary_key=True)
    course_name = Column(String(200), nullable=False)

    subjects = relationship("Subject", back_populates="course", cascade="all, delete-orphan")


class Subject(Base):
    __tablename__ = "subjects"

    # Composite PK fixes legacy bug where core subjects repeat across courses
    course_id = Column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), primary_key=True)
    subject_id = Column(String(64), primary_key=True)
    subject_name = Column(String(250), nullable=False)
    lecture_hours = Column(Integer, nullable=False, default=0)
    lab_hours = Column(Integer, nullable=False, default=0)
    is_elective = Column(String(8), nullable=False, default="N")
    elective_group = Column(String(64), nullable=False, default="")
    is_core = Column(String(8), nullable=False, default="N")

    course = relationship("Course", back_populates="subjects")


class Faculty(Base):
    __tablename__ = "faculty"

    faculty_id = Column(String(64), primary_key=True)
    faculty_name = Column(String(200), nullable=False)
    subjects = Column(Text, nullable=False, default="")
    # JSON describing visiting/commuter availability; empty/null means default (all days & slots available)
    availability_json = Column(Text, nullable=True, default="")


class Room(Base):
    __tablename__ = "rooms"

    room_id = Column(String(64), primary_key=True)
    capacity = Column(Integer, nullable=False, default=40)
    course_id = Column(String(64), nullable=True, default="")


class Lab(Base):
    __tablename__ = "labs"

    lab_id = Column(String(64), primary_key=True)
    subject_id = Column(Text, nullable=False, default="")
    capacity = Column(Integer, nullable=False, default=40)


class TimetableVersion(Base):
    __tablename__ = "timetable_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    label = Column(String(200), nullable=False)
    status = Column(String(20), nullable=False, default="Draft")  # Draft | Published
    mode = Column(String(20), nullable=False, default="compact")  # compact | flexible
    created_at = Column(DateTime(timezone=True), default=utc_now)
    settings_snapshot_json = Column(Text, nullable=False)
    workload_report_json = Column(Text, nullable=False, default="[]")
    metrics_json = Column(Text, nullable=False, default="{}")
    entities_snapshot_json = Column(Text, nullable=False, default="{}")
    solver_logs = Column(Text, nullable=False, default="")

    assignments = relationship(
        "TimetableAssignment",
        back_populates="version",
        cascade="all, delete-orphan",
    )


class TimetableAssignment(Base):
    __tablename__ = "timetable_assignments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(Integer, ForeignKey("timetable_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    course_id = Column(String(64), nullable=False)
    subject_id = Column(String(64), nullable=False)
    faculty_id = Column(String(64), nullable=False)
    day_index = Column(Integer, nullable=False)
    slot_index = Column(Integer, nullable=False)
    duration = Column(Integer, nullable=False, default=1)
    location_id = Column(String(64), nullable=False)
    session_type = Column(String(16), nullable=False)  # Lecture | Lab2H | Lab1H

    version = relationship("TimetableVersion", back_populates="assignments")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    Base.metadata.create_all(bind=engine)
    # Lightweight additive migrations for pre-existing SQLite DBs
    if DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            fac_cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(faculty)").fetchall()]
            if fac_cols and "availability_json" not in fac_cols:
                conn.exec_driver_sql("ALTER TABLE faculty ADD COLUMN availability_json TEXT DEFAULT ''")

            sub_cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(subjects)").fetchall()]
            if sub_cols and "is_core" not in sub_cols:
                conn.exec_driver_sql("ALTER TABLE subjects ADD COLUMN is_core VARCHAR(8) NOT NULL DEFAULT 'N'")

            set_cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(settings)").fetchall()]
            if set_cols and "max_gap_hours_per_day_course" not in set_cols:
                conn.exec_driver_sql(
                    "ALTER TABLE settings ADD COLUMN max_gap_hours_per_day_course INTEGER NOT NULL DEFAULT 1"
                )
            if set_cols and "min_classes_per_day_course" not in set_cols:
                conn.exec_driver_sql(
                    "ALTER TABLE settings ADD COLUMN min_classes_per_day_course INTEGER NOT NULL DEFAULT 1"
                )
