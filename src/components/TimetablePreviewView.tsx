import React, { useEffect, useMemo, useState } from 'react';
import { Download, GripVertical, AlertTriangle, XCircle, X, ArrowLeftRight } from 'lucide-react';
import { api } from '../api';
import type { MovePreviewResult, VersionDetail, VersionSummary } from '../types';
import { SolverDiagnosticsPanel } from './SolverDiagnosticsPanel';

interface TimetablePreviewViewProps {
  versions: VersionSummary[];
  selectedVersionId: number | null;
  onSelectVersion: (id: number) => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

type ViewKind = 'course' | 'faculty' | 'lab';

interface CellData {
  assignmentId: number;
  title: string;
  subtitle: string;
  location: string;
  isLab: boolean;
  duration: number;
  isContinuation: boolean;
}

interface PendingMove {
  assignmentId: number;
  targetDay: number;
  targetSlot: number;
  check: MovePreviewResult;
}

export const TimetablePreviewView: React.FC<TimetablePreviewViewProps> = ({
  versions,
  selectedVersionId,
  onSelectVersion,
  notify,
}) => {
  const [detail, setDetail] = useState<VersionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [viewKind, setViewKind] = useState<ViewKind>('course');
  const [entityId, setEntityId] = useState<string>('');

  // Drag-and-drop + click-to-swap state
  const [draggedId, setDraggedId] = useState<number | null>(null);
  const [selectedMoveId, setSelectedMoveId] = useState<number | null>(null);
  const [hoverCellKey, setHoverCellKey] = useState<string | null>(null);
  const [checkingMove, setCheckingMove] = useState(false);
  const [pendingMove, setPendingMove] = useState<PendingMove | null>(null);
  const [applyingMove, setApplyingMove] = useState(false);

  const loadVersionDetail = async (targetId: number) => {
    setLoading(true);
    try {
      const d = await api.getVersion(targetId);
      setDetail(d);
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to load timetable.', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const targetId = selectedVersionId ?? versions[0]?.id ?? null;
    if (!targetId) {
      setDetail(null);
      return;
    }
    if (selectedVersionId !== targetId) {
      onSelectVersion(targetId);
    }
    loadVersionDetail(targetId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedVersionId, versions.length]);

  useEffect(() => {
    setSelectedMoveId(null);
    setDraggedId(null);
  }, [viewKind, entityId, selectedVersionId]);

  const entityOptions = useMemo(() => {
    if (!detail) return [];
    if (viewKind === 'course') {
      return detail.entities.courses.map((c) => ({ id: c.course_id, label: c.course_name }));
    }
    if (viewKind === 'faculty') {
      return detail.entities.faculty.map((f) => ({ id: f.faculty_id, label: `${f.faculty_name} (${f.faculty_id})` }));
    }
    return detail.entities.labs.map((l) => ({ id: l.lab_id, label: `Lab ${l.lab_id}` }));
  }, [detail, viewKind]);

  useEffect(() => {
    if (entityOptions.length > 0 && !entityOptions.some((o) => o.id === entityId)) {
      setEntityId(entityOptions[0].id);
    }
  }, [entityOptions, entityId]);

  const cellGrid = useMemo(() => {
    const map = new Map<string, CellData>();
    if (!detail || !entityId) return map;

    const courseName = new Map(detail.entities.courses.map((c) => [c.course_id, c.course_name]));
    const facName = new Map(detail.entities.faculty.map((f) => [f.faculty_id, f.faculty_name]));
    const subName = new Map(
      detail.entities.subjects.map((s) => [`${s.course_id}::${s.subject_id}`, s.subject_name])
    );

    for (const a of detail.assignments) {
      const match =
        (viewKind === 'course' && a.course_id === entityId) ||
        (viewKind === 'faculty' && a.faculty_id === entityId) ||
        (viewKind === 'lab' && a.session_type.includes('Lab') && a.location_id === entityId);
      if (!match) continue;

      const sName = subName.get(`${a.course_id}::${a.subject_id}`) || a.subject_id;
      const isLab = a.session_type.includes('Lab');
      for (let off = 0; off < a.duration; off++) {
        map.set(`${a.slot_index + off}::${a.day_index}`, {
          assignmentId: a.id,
          title: sName,
          subtitle:
            viewKind === 'course'
              ? facName.get(a.faculty_id) || a.faculty_id
              : viewKind === 'faculty'
                ? courseName.get(a.course_id) || a.course_id
                : `${courseName.get(a.course_id) || a.course_id} · ${facName.get(a.faculty_id) || a.faculty_id}`,
          location: viewKind === 'lab' ? '[Lab]' : `@${a.location_id} [${isLab ? 'Lab' : 'Lecture'}]`,
          isLab,
          duration: a.duration,
          isContinuation: off > 0,
        });
      }
    }
    return map;
  }, [detail, viewKind, entityId]);

  const executeMove = async (assignmentId: number, targetDay: number, targetSlot: number, force: boolean) => {
    if (!detail) return;
    setApplyingMove(true);
    try {
      const res = await api.applyMove(detail.id, {
        assignment_id: assignmentId,
        target_day: targetDay,
        target_slot: targetSlot,
        view_kind: viewKind,
        entity_id: entityId,
        force,
      });
      await loadVersionDetail(detail.id);
      setPendingMove(null);
      setSelectedMoveId(null);
      notify(
        res.check.action === 'swap'
          ? `Swapped classes cleanly at ${res.check.target_slot_label}.`
          : `Moved class to ${res.check.target_slot_label}.`,
        'success'
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not apply move.', 'error');
    } finally {
      setApplyingMove(false);
    }
  };

  const handleDropTarget = async (assignmentId: number, targetDay: number, targetSlot: number) => {
    if (!detail || checkingMove) return;
    setCheckingMove(true);
    setHoverCellKey(null);
    setDraggedId(null);
    try {
      const check = await api.previewMove(detail.id, {
        assignment_id: assignmentId,
        target_day: targetDay,
        target_slot: targetSlot,
        view_kind: viewKind,
        entity_id: entityId,
      });
      if (check.action === 'noop') {
        setSelectedMoveId(null);
        return;
      }
      // Show conflict popup whenever there is ANY hard clash OR soft warning
      if (!check.can_apply || check.warnings.length > 0) {
        setPendingMove({ assignmentId, targetDay, targetSlot, check });
      } else {
        await executeMove(assignmentId, targetDay, targetSlot, false);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Clash check failed.', 'error');
    } finally {
      setCheckingMove(false);
    }
  };

  const handleCellClick = (dayIdx: number, slotIdx: number, cell?: CellData) => {
    if (selectedMoveId === null) {
      if (cell) setSelectedMoveId(cell.assignmentId);
      return;
    }
    if (cell && cell.assignmentId === selectedMoveId) {
      setSelectedMoveId(null);
      return;
    }
    handleDropTarget(selectedMoveId, dayIdx, slotIdx);
  };

  if (versions.length === 0) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-10 text-center space-y-2">
        <h2 className="text-lg font-semibold text-slate-900">No Generated Timetables Yet</h2>
        <p className="text-sm text-slate-500">
          Run the Generator to create a clash-free schedule, adjust it with drag-and-drop, and export styled Excel files.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Timetable Preview & Manual Swap</h2>
          <p className="text-sm text-slate-600 mt-1">
            Drag and drop any class (or click to select, then click a target slot) to move or swap. Conflicts trigger a detailed popup before saving.
          </p>
        </div>

        {detail && (
          <div className="flex flex-wrap items-center gap-2">
            {(['course', 'faculty', 'lab'] as const).map((kind) => (
              <a
                key={kind}
                href={api.exportExcelUrl(detail.id, kind)}
                className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 whitespace-nowrap shrink-0"
              >
                <Download className="w-3.5 h-3.5" />
                <span>
                  {kind === 'course' ? 'Course Excel' : kind === 'faculty' ? 'Faculty Excel' : 'Lab Excel'}
                </span>
              </a>
            ))}
          </div>
        )}
      </div>

      {/* Filters */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-col md:flex-row md:items-center gap-3 justify-between">
        <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-lg">
          {([
            { id: 'course', label: 'Courses' },
            { id: 'faculty', label: 'Faculty' },
            { id: 'lab', label: 'Labs' },
          ] as const).map((k) => (
            <button
              key={k.id}
              type="button"
              onClick={() => setViewKind(k.id)}
              className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-colors cursor-pointer ${
                viewKind === k.id ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {k.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {selectedMoveId !== null && (
            <button
              type="button"
              onClick={() => setSelectedMoveId(null)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-indigo-700 bg-indigo-50 border border-indigo-200 rounded-lg cursor-pointer"
            >
              <ArrowLeftRight className="w-3.5 h-3.5" />
              <span>Click target slot to swap · Cancel</span>
            </button>
          )}
          <select
            value={detail?.id ?? ''}
            onChange={(e) => onSelectVersion(Number(e.target.value))}
            className="px-3 py-2 text-xs font-medium bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                #{v.id} · {v.label} ({v.status})
              </option>
            ))}
          </select>

          <select
            value={entityId}
            onChange={(e) => setEntityId(e.target.value)}
            className="px-3 py-2 text-xs font-medium bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {entityOptions.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Color-Coded Interactive Weekly Grid */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        {loading || !detail ? (
          <div className="h-80 animate-pulse bg-slate-50" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="bg-[#E800A3] text-white">
                  <th className="border border-slate-300 px-3 py-3 text-center font-semibold w-36 whitespace-nowrap">
                    Time
                  </th>
                  {detail.active_days.map((day) => (
                    <th key={day} className="border border-slate-300 px-3 py-3 text-center font-semibold min-w-[160px]">
                      {day}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {detail.timeline.map((row, rIdx) => {
                  if (row.kind === 'break') {
                    return (
                      <tr key={`br-${rIdx}`}>
                        <td className="border border-slate-300 px-3 py-3 text-center font-mono font-semibold text-slate-900 bg-slate-50 whitespace-nowrap">
                          {row.label}
                        </td>
                        {detail.active_days.map((d) => (
                          <td
                            key={d}
                            className="border border-slate-300 px-3 py-3 text-center font-semibold text-slate-900 bg-[#FFFF00]"
                          >
                            {row.name || 'Break'}
                          </td>
                        ))}
                      </tr>
                    );
                  }
                  const sIdx = row.slot_index ?? 0;
                  return (
                    <tr key={`sl-${sIdx}`}>
                      <td className="border border-slate-300 px-3 py-4 text-center font-mono font-semibold text-slate-900 bg-slate-50 whitespace-nowrap">
                        {row.label}
                      </td>
                      {detail.active_days.map((day, dIdx) => {
                        const cellKey = `${sIdx}::${dIdx}`;
                        const cell = cellGrid.get(cellKey);
                        const isHovered = hoverCellKey === cellKey;
                        const isSelected = cell && cell.assignmentId === selectedMoveId;

                        return (
                          <td
                            key={day}
                            draggable={Boolean(cell)}
                            onDragStart={(e) => {
                              if (!cell) return;
                              setDraggedId(cell.assignmentId);
                              e.dataTransfer.setData('text/plain', String(cell.assignmentId));
                              e.dataTransfer.effectAllowed = 'move';
                            }}
                            onDragEnd={() => {
                              setDraggedId(null);
                              setHoverCellKey(null);
                            }}
                            onDragOver={(e) => {
                              e.preventDefault();
                              e.dataTransfer.dropEffect = 'move';
                              if (hoverCellKey !== cellKey) setHoverCellKey(cellKey);
                            }}
                            onDragLeave={() => {
                              if (hoverCellKey === cellKey) setHoverCellKey(null);
                            }}
                            onDrop={(e) => {
                              e.preventDefault();
                              const idRaw = e.dataTransfer.getData('text/plain');
                              const id = Number(idRaw || draggedId);
                              if (Number.isFinite(id) && id > 0) {
                                handleDropTarget(id, dIdx, sIdx);
                              }
                            }}
                            onClick={() => handleCellClick(dIdx, sIdx, cell)}
                            className={`border border-slate-300 px-3 py-3 text-center align-middle leading-snug text-slate-900 select-none transition-all ${
                              !cell
                                ? 'bg-white text-slate-300 hover:bg-indigo-50/40 cursor-pointer'
                                : cell.isLab
                                  ? 'bg-[#C0C0C0] cursor-grab active:cursor-grabbing'
                                  : 'bg-[#BDD7EE] cursor-grab active:cursor-grabbing'
                            } ${isHovered ? 'ring-2 ring-inset ring-indigo-600' : ''} ${
                              isSelected ? 'ring-2 ring-inset ring-slate-900' : ''
                            }`}
                          >
                            {!cell ? (
                              <span className="text-[11px]">{selectedMoveId !== null ? 'Move here' : '—'}</span>
                            ) : (
                              <div className="relative">
                                <GripVertical className="w-3 h-3 text-slate-600/60 absolute -top-1 -left-1" />
                                <p className="font-semibold">{cell.title}</p>
                                <p className="text-[11px] text-slate-800 mt-0.5">{cell.subtitle}</p>
                                <p className="text-[11px] font-mono text-slate-800 mt-0.5">
                                  {cell.location}
                                  {cell.duration === 2 ? ' (2h)' : ''}
                                </p>
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center justify-between gap-4 text-xs text-slate-600">
        <div className="flex flex-wrap items-center gap-5">
          <span className="inline-flex items-center gap-2">
            <span className="w-3.5 h-3.5 rounded-sm bg-[#BDD7EE] border border-slate-300" />
            Lecture
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="w-3.5 h-3.5 rounded-sm bg-[#C0C0C0] border border-slate-300" />
            Lab Session
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="w-3.5 h-3.5 rounded-sm bg-[#FFFF00] border border-slate-300" />
            Break
          </span>
        </div>
        <span className="text-slate-500">All manual changes update Excel exports automatically.</span>
      </div>

      {detail && <SolverDiagnosticsPanel metrics={detail.metrics} />}

      {/* Conflict / Warning Popup Modal */}
      {pendingMove && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-xl w-full max-w-lg overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                {pendingMove.check.hard_conflicts.length > 0 ? (
                  <XCircle className="w-5 h-5 text-red-600 shrink-0" />
                ) : (
                  <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
                )}
                <h3 className="text-base font-semibold text-slate-900">
                  {pendingMove.check.hard_conflicts.length > 0
                    ? 'Schedule Conflict Detected'
                    : 'Scheduling Warning'}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setPendingMove(null)}
                className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-6 space-y-4 text-sm">
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs space-y-1 text-slate-700">
                <p>
                  <span className="font-semibold text-slate-900">
                    {pendingMove.check.action === 'swap' ? 'Swapping:' : 'Moving:'}
                  </span>{' '}
                  {pendingMove.check.source_summary}
                </p>
                {pendingMove.check.target_summary && (
                  <p>
                    <span className="font-semibold text-slate-900">With:</span> {pendingMove.check.target_summary}
                  </p>
                )}
                <p>
                  <span className="font-semibold text-slate-900">Target Slot:</span>{' '}
                  {pendingMove.check.target_slot_label}
                </p>
              </div>

              {pendingMove.check.hard_conflicts.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-xs font-semibold text-red-700">
                    Hard Conflicts ({pendingMove.check.hard_conflicts.length})
                  </p>
                  <ul className="space-y-1.5 max-h-44 overflow-y-auto pr-1">
                    {pendingMove.check.hard_conflicts.map((msg, i) => (
                      <li key={i} className="text-xs text-red-800 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                        {msg}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {pendingMove.check.warnings.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-xs font-semibold text-amber-800">
                    Warnings ({pendingMove.check.warnings.length})
                  </p>
                  <ul className="space-y-1.5 max-h-36 overflow-y-auto pr-1">
                    {pendingMove.check.warnings.map((msg, i) => (
                      <li key={i} className="text-xs text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                        {msg}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div className="px-6 py-4 border-t border-slate-200 bg-slate-50 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingMove(null)}
                className="px-4 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 cursor-pointer"
              >
                Cancel & Keep Original
              </button>
              <button
                type="button"
                disabled={applyingMove}
                onClick={() =>
                  executeMove(
                    pendingMove.assignmentId,
                    pendingMove.targetDay,
                    pendingMove.targetSlot,
                    pendingMove.check.hard_conflicts.length > 0
                  )
                }
                className={`px-4 py-2 text-xs font-semibold text-white rounded-lg disabled:opacity-60 cursor-pointer ${
                  pendingMove.check.hard_conflicts.length > 0
                    ? 'bg-red-600 hover:bg-red-700'
                    : 'bg-amber-600 hover:bg-amber-700'
                }`}
              >
                {applyingMove
                  ? 'Saving...'
                  : pendingMove.check.hard_conflicts.length > 0
                    ? 'Force Override Anyway'
                    : 'Confirm Move / Swap'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
