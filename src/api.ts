import type {
  AppSettings,
  AuthStatus,
  CsvPreviewResult,
  FacultyAvailability,
  MovePreviewResult,
  PrecheckResult,
  TableName,
  VersionDetail,
  VersionSummary,
} from './types';

// Configurable base URL enables reusing this exact SPA inside Tauri desktop shell later
export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') || '';

// Session token stays strictly in JS memory (never written to localStorage/sessionStorage)
let sessionToken: string | null = null;

export function setSessionToken(token: string | null) {
  sessionToken = token;
}

export function getSessionToken(): string | null {
  return sessionToken;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (sessionToken) {
    headers.set('Authorization', `Bearer ${sessionToken}`);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      // keep fallback message
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export const api = {
  authStatus: () => request<AuthStatus>('/api/auth/status'),
  authSetup: (password: string) =>
    request<{ token: string; username: string }>('/api/auth/setup', {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
  authLogin: (password: string) =>
    request<{ token: string; username: string }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),
  authLogout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),

  getTable: (table: TableName) => request<Record<string, unknown>[]>(`/api/data/${table}`),
  createRow: (table: TableName, row: Record<string, unknown>) =>
    request<{ ok: boolean; rows: Record<string, unknown>[] }>(`/api/data/${table}`, {
      method: 'POST',
      body: JSON.stringify(row),
    }),
  updateRow: (table: TableName, row: Record<string, unknown>) =>
    request<{ ok: boolean; rows: Record<string, unknown>[] }>(`/api/data/${table}`, {
      method: 'PUT',
      body: JSON.stringify(row),
    }),
  deleteRow: (table: TableName, params: Record<string, string>) => {
    const qs = new URLSearchParams(params).toString();
    return request<{ ok: boolean; rows: Record<string, unknown>[] }>(`/api/data/${table}?${qs}`, {
      method: 'DELETE',
    });
  },

  previewCsv: (table: TableName, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<CsvPreviewResult>(`/api/upload/${table}/preview`, { method: 'POST', body: fd });
  },
  uploadCsv: (table: TableName, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ ok: boolean; imported: number; skipped: number; warnings: string[]; rows: Record<string, unknown>[] }>(
      `/api/upload/${table}`,
      { method: 'POST', body: fd }
    );
  },
  sampleCsvUrl: (table: TableName) => `${API_BASE}/api/samples/${table}`,

  getPrecheck: () => request<PrecheckResult>('/api/precheck'),
  getSettings: () => request<AppSettings>('/api/settings'),
  saveSettings: (settings: AppSettings) =>
    request<AppSettings>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(settings),
    }),

  startSolver: (mode: 'compact' | 'flexible', label: string) =>
    request<{ job_id: string; status: string }>('/api/solver/start', {
      method: 'POST',
      body: JSON.stringify({ mode, label: label || undefined }),
    }),
  cancelSolver: (jobId: string) =>
    request<{ ok: boolean }>(`/api/solver/cancel/${jobId}`, { method: 'POST' }),
  stopAndSaveSolver: (jobId: string) =>
    request<{ ok: boolean }>(`/api/solver/stop-and-save/${jobId}`, { method: 'POST' }),
  solverStreamUrl: (jobId: string) =>
    `${API_BASE}/api/solver/stream/${jobId}?token=${encodeURIComponent(sessionToken || '')}`,

  listVersions: () => request<VersionSummary[]>('/api/versions'),
  getVersion: (id: number) => request<VersionDetail>(`/api/versions/${id}`),
  updateVersion: (id: number, patch: { label?: string; status?: 'Draft' | 'Published' }) =>
    request<VersionSummary>(`/api/versions/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),
  deleteVersion: (id: number) =>
    request<{ ok: boolean }>(`/api/versions/${id}`, { method: 'DELETE' }),
  restoreVersionSettings: (id: number) =>
    request<{ ok: boolean; settings: AppSettings }>(`/api/versions/${id}/restore`, { method: 'POST' }),
  saveFacultyAvailability: (facultyId: string, availability: FacultyAvailability) =>
    request<{ ok: boolean; faculty_id: string; availability: FacultyAvailability; rows: Record<string, unknown>[] }>(
      `/api/faculty/${encodeURIComponent(facultyId)}/availability`,
      { method: 'PUT', body: JSON.stringify(availability) }
    ),

  previewMove: (
    versionId: number,
    payload: {
      assignment_id: number;
      target_day: number;
      target_slot: number;
      view_kind: 'course' | 'faculty' | 'lab';
      entity_id: string;
    }
  ) =>
    request<MovePreviewResult>(`/api/versions/${versionId}/move-preview`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  applyMove: (
    versionId: number,
    payload: {
      assignment_id: number;
      target_day: number;
      target_slot: number;
      view_kind: 'course' | 'faculty' | 'lab';
      entity_id: string;
      force?: boolean;
    }
  ) =>
    request<{ ok: boolean; check: MovePreviewResult }>(`/api/versions/${versionId}/move`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  exportExcelUrl: (versionId: number, kind: 'course' | 'faculty' | 'lab') =>
    `${API_BASE}/api/versions/${versionId}/export/${kind}?token=${encodeURIComponent(sessionToken || '')}`,
};
