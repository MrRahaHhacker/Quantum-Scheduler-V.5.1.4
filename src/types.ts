export type TableName = 'courses' | 'subjects' | 'faculty' | 'rooms' | 'labs';

export type NavSection = 'overview' | 'data' | 'settings' | 'generator' | 'timetables' | 'versions';

export interface AuthStatus {
  auth_enabled: boolean;
  configured: boolean;
  env_managed: boolean;
  authenticated: boolean;
  username: string | null;
}

export interface FacultyAvailability {
  mode: 'default' | 'custom';
  faculty_type: 'Regular' | 'Visiting';
  earliest_slot: number;
  latest_slot: number | null;
  unavailable_days: string[];
  unavailable_slots: Record<string, number[]>;
}

export interface SlotItem {
  index?: number;
  start: string;
  end: string;
  label?: string;
}

export interface BreakItem {
  after_slot: number;
  name: string;
  start: string;
  end: string;
  label?: string;
}

export interface AppSettings {
  working_days: string[];
  saturday_mode: 'Off' | 'Half Day' | 'Full Day';
  slots: SlotItem[];
  breaks: BreakItem[];
  solver_time_limit: number;
  max_classes_per_day_faculty: number;
  max_classes_per_week_faculty: number;
  max_lab_hours_per_day_course: number;
  max_daily_lectures_per_subject: number;
  max_gap_hours_per_day_course: number;
  min_classes_per_day_course: number;
}

export interface CourseRow {
  course_id: string;
  course_name: string;
}

export interface SubjectRow {
  course_id: string;
  subject_id: string;
  subject_name: string;
  lecture_hours: number;
  lab_hours: number;
  is_elective: string;
  elective_group: string;
  is_core?: string;
}

export interface FacultyRow {
  faculty_id: string;
  faculty_name: string;
  subjects: string;
  availability?: FacultyAvailability;
}

export interface RoomRow {
  room_id: string;
  capacity: number;
  course_id: string;
}

export interface LabRow {
  lab_id: string;
  subject_id: string;
  capacity: number;
}

export interface EntitiesMap {
  courses: CourseRow[];
  subjects: SubjectRow[];
  faculty: FacultyRow[];
  rooms: RoomRow[];
  labs: LabRow[];
}

export interface CsvPreviewResult {
  table: TableName;
  valid_rows: Record<string, unknown>[];
  skipped_rows: { line: number; reason: string; raw: string }[];
  warnings: string[];
  errors: string[];
}

export interface PrecheckResult {
  ready: boolean;
  blockers: string[];
  warnings: string[];
  summary: {
    courses: number;
    subjects: number;
    faculty: number;
    rooms: number;
    labs: number;
    active_days: number;
    slots_per_day: number;
    weekly_slots_per_course: number;
    total_required_hours: number;
    total_faculty_capacity: number;
  };
  faculty_workload_preview: {
    faculty_id: string;
    faculty_name: string;
    estimated_hours: number;
    limit: number;
    available_slots?: number;
    custom_timing?: boolean;
    faculty_type?: 'Regular' | 'Visiting';
    overloaded: boolean;
  }[];
}

export interface WorkloadEntry {
  faculty_id: string;
  faculty_name: string;
  weekly_hours: number;
  effective_capacity?: number;
  custom_timing?: boolean;
  faculty_type?: 'Regular' | 'Visiting';
}

export interface SolverDiagnostic {
  severity: 'error' | 'warning' | 'info';
  category: string;
  title: string;
  reason: string;
  suggestion: string;
}

export interface SharedSubjectDistribution {
  subject_id: string;
  subject_name: string;
  total_batches: number;
  total_hours: number;
  faculty_breakdown: {
    faculty_id: string;
    faculty_name: string;
    batches: number;
    courses: string[];
    hours: number;
    weekly_total: number;
    effective_capacity: number;
  }[];
}

export interface VersionMetrics {
  status?: string;
  requested_mode?: 'compact' | 'flexible';
  effective_mode?: 'compact' | 'flexible' | 'best_effort';
  fallback_used?: boolean;
  relaxed?: boolean;
  partial?: boolean;
  unscheduled_hours?: number;
  unscheduled_sessions?: {
    course_id: string;
    subject_id: string;
    subject_name: string;
    missing_lecture_hours: number;
    missing_lab2h_blocks: number;
    missing_lab1h_blocks: number;
    missing_total_hours: number;
    reason: string;
    suggestion: string;
  }[];
  diagnostics?: SolverDiagnostic[];
  shared_subject_distribution?: SharedSubjectDistribution[];
  solve_seconds?: number;
  max_faculty_day?: number;
  max_course_day?: number;
  total_gaps?: number;
  total_sessions?: number;
}

export interface VersionSummary {
  id: number;
  label: string;
  status: 'Draft' | 'Published';
  mode: 'compact' | 'flexible' | 'best_effort';
  created_at: string | null;
  metrics: VersionMetrics;
  workload_report: WorkloadEntry[];
}

export interface AssignmentItem {
  id: number;
  course_id: string;
  subject_id: string;
  faculty_id: string;
  day_index: number;
  slot_index: number;
  duration: number;
  location_id: string;
  session_type: 'Lecture' | 'Lab2H' | 'Lab1H';
}

export interface MovePreviewResult {
  action: 'move' | 'swap' | 'noop';
  can_apply: boolean;
  hard_conflicts: string[];
  warnings: string[];
  source_summary: string;
  target_summary: string | null;
  target_slot_label: string;
  swap_target_id: number | null;
}

export interface TimelineRow {
  kind: 'slot' | 'break';
  slot_index?: number;
  label: string;
  name?: string;
}

export interface VersionDetail extends VersionSummary {
  settings: AppSettings;
  entities: EntitiesMap;
  active_days: string[];
  timeline: TimelineRow[];
  assignments: AssignmentItem[];
  solver_logs: string;
}
