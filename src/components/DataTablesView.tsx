import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus,
  Search,
  Upload,
  Download,
  Pencil,
  Trash2,
  X,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Sun,
} from 'lucide-react';
import { api } from '../api';
import type { AppSettings, CsvPreviewResult, FacultyAvailability, FacultyRow, TableName } from '../types';
import { FacultyAvailabilityModal } from './FacultyAvailabilityModal';

interface DataTablesViewProps {
  onDataChanged: () => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

const TABS: { id: TableName; label: string }[] = [
  { id: 'courses', label: 'Courses' },
  { id: 'subjects', label: 'Subjects' },
  { id: 'faculty', label: 'Faculty' },
  { id: 'rooms', label: 'Classrooms' },
  { id: 'labs', label: 'Labs' },
];

interface FieldDef {
  key: string;
  label: string;
  type: 'text' | 'number';
  isPk?: boolean;
  required?: boolean;
  placeholder?: string;
}

const TABLE_SCHEMAS: Record<TableName, FieldDef[]> = {
  courses: [
    { key: 'course_id', label: 'Course ID', type: 'text', isPk: true, required: true, placeholder: 'FY-CT/IT-A' },
    { key: 'course_name', label: 'Course Name', type: 'text', required: true, placeholder: 'F.Y. B.Tech Div-A' },
  ],
  subjects: [
    { key: 'course_id', label: 'Course ID', type: 'text', isPk: true, required: true, placeholder: 'FY-CT/IT-A' },
    { key: 'subject_id', label: 'Subject ID', type: 'text', isPk: true, required: true, placeholder: 'OS' },
    { key: 'subject_name', label: 'Subject Name', type: 'text', required: true, placeholder: 'Operating System' },
    { key: 'lecture_hours', label: 'Lecture Hrs', type: 'number', required: true },
    { key: 'lab_hours', label: 'Lab Hrs', type: 'number', required: true },
    { key: 'is_elective', label: 'Elective (Y/N)', type: 'text', placeholder: 'N' },
    { key: 'elective_group', label: 'Elective Group', type: 'text', placeholder: '' },
    { key: 'is_core', label: 'Core Morning (Y/N)', type: 'text', placeholder: 'N' },
  ],
  faculty: [
    { key: 'faculty_id', label: 'Faculty ID', type: 'text', isPk: true, required: true, placeholder: 'AK' },
    { key: 'faculty_name', label: 'Faculty Name', type: 'text', required: true, placeholder: 'Prof. Name' },
    { key: 'subjects', label: 'Subjects (comma-separated)', type: 'text', required: true, placeholder: 'OS, FSA, PM' },
  ],
  rooms: [
    { key: 'room_id', label: 'Room ID', type: 'text', isPk: true, required: true, placeholder: 'R1' },
    { key: 'capacity', label: 'Capacity', type: 'number', required: true },
    { key: 'course_id', label: 'Dedicated Course ID', type: 'text', placeholder: 'Leave blank for shared' },
  ],
  labs: [
    { key: 'lab_id', label: 'Lab ID', type: 'text', isPk: true, required: true, placeholder: 'L-1' },
    { key: 'subject_id', label: 'Subject IDs (comma-separated)', type: 'text', required: true, placeholder: 'WT, PL' },
    { key: 'capacity', label: 'Capacity', type: 'number', required: true },
  ],
};

export const DataTablesView: React.FC<DataTablesViewProps> = ({ onDataChanged, notify }) => {
  const [activeTab, setActiveTab] = useState<TableName>('courses');
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');

  // Row editor modal
  const [editorMode, setEditorMode] = useState<'create' | 'edit' | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [savingRow, setSavingRow] = useState(false);

  // CSV Preview modal
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [csvPreview, setCsvPreview] = useState<CsvPreviewResult | null>(null);
  const [uploadingCsv, setUploadingCsv] = useState(false);

  // Faculty availability editor
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [timingFaculty, setTimingFaculty] = useState<FacultyRow | null>(null);

  const schema = TABLE_SCHEMAS[activeTab];

  const loadRows = async (table: TableName) => {
    setLoading(true);
    try {
      const data = await api.getTable(table);
      setRows(data);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to load table rows.', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setSearch('');
    loadRows(activeTab);
    if (activeTab === 'faculty' && !settings) {
      api.getSettings().then(setSettings).catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab]);

  const handleSaveAvailability = async (facultyId: string, availability: FacultyAvailability) => {
    const res = await api.saveFacultyAvailability(facultyId, availability);
    setRows(res.rows);
    onDataChanged();
    notify(
      availability.mode === 'custom'
        ? `Saved custom timing for ${facultyId}.`
        : `Reset ${facultyId} to default timing.`,
      'success'
    );
  };

  const describeAvailability = (row: Record<string, unknown>): string => {
    const a = row.availability as FacultyAvailability | undefined;
    if (!a || a.mode !== 'custom') return 'Default (All slots)';
    const parts: string[] = [a.faculty_type];
    if (settings && settings.slots.length > 0) {
      const startLabel = settings.slots[a.earliest_slot]?.label || `S${a.earliest_slot + 1}`;
      const endIdx = a.latest_slot !== null && a.latest_slot !== undefined ? a.latest_slot : settings.slots.length - 1;
      const endLabel = settings.slots[endIdx]?.label || `S${endIdx + 1}`;
      parts.push(`${startLabel.split(' - ')[0]}–${endLabel.split(' - ')[1] || endLabel}`);
    }
    if (a.unavailable_days?.length) {
      parts.push(`Off: ${a.unavailable_days.map((d) => d.slice(0, 3)).join(', ')}`);
    }
    return parts.join(' · ');
  };

  const handleToggleCore = async (row: Record<string, unknown>) => {
    const nextCore = String(row.is_core || 'N').toUpperCase() === 'Y' ? 'N' : 'Y';
    try {
      const res = await api.updateRow('subjects', { ...row, is_core: nextCore });
      setRows(res.rows);
      onDataChanged();
      notify(
        nextCore === 'Y'
          ? `${String(row.subject_name)} (${String(row.course_id)}) prioritized for morning slots.`
          : `${String(row.subject_name)} (${String(row.course_id)}) set to normal slot timing.`,
        'success'
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to update subject.', 'error');
    }
  };

  const filteredRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((r) => Object.values(r).some((v) => String(v ?? '').toLowerCase().includes(q)));
  }, [rows, search]);

  const openCreate = () => {
    const initial: Record<string, string> = {};
    for (const f of schema) {
      initial[f.key] =
        f.type === 'number'
          ? f.key === 'capacity'
            ? '40'
            : '0'
          : f.key === 'is_elective' || f.key === 'is_core'
            ? 'N'
            : '';
    }
    setFormValues(initial);
    setEditorMode('create');
  };

  const openEdit = (row: Record<string, unknown>) => {
    const initial: Record<string, string> = {};
    for (const f of schema) {
      initial[f.key] = String(row[f.key] ?? '');
    }
    setFormValues(initial);
    setEditorMode('edit');
  };

  const handleSaveRow = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingRow(true);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of schema) {
        payload[f.key] = f.type === 'number' ? Number(formValues[f.key] || 0) : (formValues[f.key] || '').trim();
      }
      const res =
        editorMode === 'create'
          ? await api.createRow(activeTab, payload)
          : await api.updateRow(activeTab, payload);
      setRows(res.rows);
      setEditorMode(null);
      onDataChanged();
      notify(editorMode === 'create' ? 'Record added.' : 'Record updated.', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Save failed.', 'error');
    } finally {
      setSavingRow(false);
    }
  };

  const handleDeleteRow = async (row: Record<string, unknown>) => {
    const params: Record<string, string> = {};
    for (const f of schema) {
      if (f.isPk) params[f.key] = String(row[f.key] ?? '');
    }
    try {
      const res = await api.deleteRow(activeTab, params);
      setRows(res.rows);
      onDataChanged();
      notify('Record deleted.', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Delete failed.', 'error');
    }
  };

  const handleFileSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      const preview = await api.previewCsv(activeTab, file);
      setPendingFile(file);
      setCsvPreview(preview);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not validate CSV.', 'error');
    }
  };

  const confirmCsvImport = async () => {
    if (!pendingFile) return;
    setUploadingCsv(true);
    try {
      const res = await api.uploadCsv(activeTab, pendingFile);
      setRows(res.rows);
      setPendingFile(null);
      setCsvPreview(null);
      onDataChanged();
      notify(`Imported ${res.imported} row(s) (${res.skipped} skipped).`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'CSV import failed.', 'error');
    } finally {
      setUploadingCsv(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Data Tables</h2>
          <p className="text-sm text-slate-600 mt-1">
            Add or edit rows directly, or upload CSVs with automatic comment and duplicate checks.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href={api.sampleCsvUrl(activeTab)}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 whitespace-nowrap shrink-0"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Sample CSV</span>
          </a>
          <input ref={fileInputRef} type="file" accept=".csv" onChange={handleFileSelected} className="hidden" />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Upload className="w-3.5 h-3.5" />
            <span>Import CSV</span>
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Row</span>
          </button>
        </div>
      </div>

      {/* Segmented Tabs + Search */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-center gap-1 p-1 bg-slate-200/70 rounded-lg overflow-x-auto">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setActiveTab(t.id)}
              className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                activeTab === t.id
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="relative w-full md:w-64">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={`Search ${activeTab}...`}
            className="w-full pl-9 pr-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
      </div>

      {/* Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-200">
              <tr>
                {schema.map((f) => (
                  <th
                    key={f.key}
                    className={`px-4 py-2.5 text-xs font-semibold text-slate-600 whitespace-nowrap ${
                      f.type === 'number' ? 'text-right' : 'text-left'
                    }`}
                  >
                    {f.label}
                  </th>
                ))}
                {activeTab === 'faculty' && (
                  <th className="px-4 py-2.5 text-left text-xs font-semibold text-slate-600 whitespace-nowrap">
                    Availability
                  </th>
                )}
                <th className="px-4 py-2.5 text-right text-xs font-semibold text-slate-600">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                [1, 2, 3, 4].map((i) => (
                  <tr key={i} className="animate-pulse">
                    <td colSpan={schema.length + (activeTab === 'faculty' ? 2 : 1)} className="px-4 py-3">
                      <div className="h-4 bg-slate-100 rounded w-full" />
                    </td>
                  </tr>
                ))
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={schema.length + (activeTab === 'faculty' ? 2 : 1)} className="px-4 py-10 text-center text-sm text-slate-500">
                    No {activeTab} found. Add a row or import a CSV file to get started.
                  </td>
                </tr>
              ) : (
                filteredRows.map((row, idx) => (
                  <tr key={idx} className="hover:bg-slate-50">
                    {schema.map((f) => (
                      <td
                        key={f.key}
                        className={`px-4 py-2.5 text-slate-800 ${
                          f.type === 'number'
                            ? 'text-right font-mono tabular-nums'
                            : f.isPk
                              ? 'font-mono text-xs font-medium text-slate-900'
                              : 'text-sm'
                        }`}
                      >
                        {activeTab === 'subjects' && f.key === 'is_core' ? (
                          <button
                            type="button"
                            onClick={() => handleToggleCore(row)}
                            title="Prioritize this subject in morning slots"
                            className={`inline-flex items-center gap-1 px-2 py-1 text-[11px] font-semibold rounded border transition-colors whitespace-nowrap cursor-pointer ${
                              String(row.is_core || 'N').toUpperCase() === 'Y'
                                ? 'bg-amber-50 text-amber-800 border-amber-300'
                                : 'bg-white text-slate-500 border-slate-200 hover:bg-slate-50'
                            }`}
                          >
                            <Sun className="w-3 h-3" />
                            <span>{String(row.is_core || 'N').toUpperCase() === 'Y' ? 'Morning' : 'Normal'}</span>
                          </button>
                        ) : (
                          String(row[f.key] ?? '')
                        )}
                      </td>
                    ))}
                    {activeTab === 'faculty' && (
                      <td className="px-4 py-2.5 text-xs">
                        <div className="flex items-center gap-2">
                          <span
                            className={
                              (row.availability as FacultyAvailability | undefined)?.mode === 'custom'
                                ? 'text-indigo-700 font-medium'
                                : 'text-slate-500'
                            }
                          >
                            {describeAvailability(row)}
                          </span>
                          <button
                            type="button"
                            onClick={() => setTimingFaculty(row as unknown as FacultyRow)}
                            className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-semibold text-indigo-700 bg-indigo-50 rounded hover:bg-indigo-100 whitespace-nowrap cursor-pointer"
                          >
                            <Clock className="w-3 h-3" />
                            <span>Set Timing</span>
                          </button>
                        </div>
                      </td>
                    )}
                    <td className="px-4 py-2.5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => openEdit(row)}
                        aria-label="Edit row"
                        className="p-1.5 text-slate-500 hover:text-indigo-600 rounded transition-colors cursor-pointer"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteRow(row)}
                        aria-label="Delete row"
                        className="p-1.5 text-slate-500 hover:text-red-600 rounded transition-colors cursor-pointer ml-1"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Add/Edit Modal */}
      {editorMode && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-xl w-full max-w-lg p-6 space-y-5">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-slate-900">
                {editorMode === 'create' ? 'Add' : 'Edit'} {activeTab.slice(0, -1)}
              </h3>
              <button
                type="button"
                onClick={() => setEditorMode(null)}
                className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleSaveRow} className="space-y-3.5">
              {schema.map((f) => (
                <div key={f.key}>
                  <label className="block text-xs font-medium text-slate-700 mb-1">{f.label}</label>
                  <input
                    type={f.type}
                    value={formValues[f.key] ?? ''}
                    disabled={editorMode === 'edit' && f.isPk}
                    required={f.required}
                    min={f.type === 'number' ? 0 : undefined}
                    placeholder={f.placeholder}
                    onChange={(e) => setFormValues({ ...formValues, [f.key]: e.target.value })}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg disabled:bg-slate-100 disabled:text-slate-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              ))}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditorMode(null)}
                  className="px-4 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingRow}
                  className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:opacity-60 cursor-pointer"
                >
                  {savingRow ? 'Saving...' : 'Save'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* CSV Dry-Run Validation Modal */}
      {csvPreview && pendingFile && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-xl w-full max-w-xl p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-slate-900">CSV Import Validation</h3>
              <button
                type="button"
                onClick={() => {
                  setCsvPreview(null);
                  setPendingFile(null);
                }}
                className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-xs text-slate-600">
              File: <span className="font-mono font-medium">{pendingFile.name}</span> · Target table:{' '}
              <span className="font-medium capitalize">{activeTab}</span> · Valid rows:{' '}
              <span className="font-mono font-semibold">{csvPreview.valid_rows.length}</span> · Skipped:{' '}
              <span className="font-mono font-semibold">{csvPreview.skipped_rows.length}</span>
            </p>

            {csvPreview.errors.length > 0 && (
              <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-800 space-y-1">
                {csvPreview.errors.map((er, i) => (
                  <p key={i} className="font-medium">{er}</p>
                ))}
              </div>
            )}

            {csvPreview.warnings.length > 0 && (
              <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800 space-y-1 max-h-36 overflow-y-auto">
                {csvPreview.warnings.map((w, i) => (
                  <p key={i} className="flex items-start gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                    <span>{w}</span>
                  </p>
                ))}
              </div>
            )}

            {csvPreview.errors.length === 0 && (
              <div className="flex items-center gap-2 text-xs text-emerald-700 font-medium">
                <CheckCircle2 className="w-4 h-4" />
                <span>Replacing current table with {csvPreview.valid_rows.length} validated row(s).</span>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => {
                  setCsvPreview(null);
                  setPendingFile(null);
                }}
                className="px-4 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={uploadingCsv || csvPreview.errors.length > 0}
                onClick={confirmCsvImport}
                className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {uploadingCsv ? 'Importing...' : 'Confirm Import'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Faculty Availability Modal */}
      {timingFaculty && settings && (
        <FacultyAvailabilityModal
          faculty={timingFaculty}
          settings={settings}
          onClose={() => setTimingFaculty(null)}
          onSave={handleSaveAvailability}
        />
      )}
    </div>
  );
};
