import React, { useEffect, useMemo, useState } from 'react';
import { Download } from 'lucide-react';
import { api } from '../api';
import type { VersionDetail, VersionSummary } from '../types';

interface TimetablePreviewViewProps {
  versions: VersionSummary[];
  selectedVersionId: number | null;
  onSelectVersion: (id: number) => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

type ViewKind = 'course' | 'faculty' | 'lab';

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

  useEffect(() => {
    const targetId = selectedVersionId ?? versions[0]?.id ?? null;
    if (!targetId) {
      setDetail(null);
      return;
    }
    if (selectedVersionId !== targetId) {
      onSelectVersion(targetId);
    }
    let active = true;
    setLoading(true);
    api
      .getVersion(targetId)
      .then((d) => {
        if (!active) return;
        setDetail(d);
      })
      .catch((err) => {
        if (!active) return;
        notify(err instanceof Error ? err.message : 'Failed to load timetable.', 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedVersionId, versions.length]);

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
    const map = new Map<string, { title: string; subtitle: string; location: string; isLab: boolean }>();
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
      const cell = {
        title: sName,
        subtitle:
          viewKind === 'course'
            ? facName.get(a.faculty_id) || a.faculty_id
            : viewKind === 'faculty'
              ? courseName.get(a.course_id) || a.course_id
              : `${courseName.get(a.course_id) || a.course_id} · ${facName.get(a.faculty_id) || a.faculty_id}`,
        location: viewKind === 'lab' ? '[Lab]' : `@${a.location_id} [${isLab ? 'Lab' : 'Lecture'}]`,
        isLab,
      };
      for (let off = 0; off < a.duration; off++) {
        map.set(`${a.slot_index + off}::${a.day_index}`, cell);
      }
    }
    return map;
  }, [detail, viewKind, entityId]);

  if (versions.length === 0) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-10 text-center space-y-2">
        <h2 className="text-lg font-semibold text-slate-900">No Generated Timetables Yet</h2>
        <p className="text-sm text-slate-500">
          Run the Generator to create a clash-free schedule, preview it here, and export styled Excel files.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Timetable Preview</h2>
          <p className="text-sm text-slate-600 mt-1">
            Inspect generated grids using the exact color coding exported to Excel (blue lectures, grey labs, yellow breaks).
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

      {/* Color-Coded Weekly Grid */}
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
                        const cell = cellGrid.get(`${sIdx}::${dIdx}`);
                        if (!cell) {
                          return (
                            <td key={day} className="border border-slate-300 px-3 py-4 text-center text-slate-300 bg-white">
                              —
                            </td>
                          );
                        }
                        return (
                          <td
                            key={day}
                            className={`border border-slate-300 px-3 py-3 text-center align-middle leading-snug text-slate-900 ${
                              cell.isLab ? 'bg-[#C0C0C0]' : 'bg-[#BDD7EE]'
                            }`}
                          >
                            <p className="font-semibold">{cell.title}</p>
                            <p className="text-[11px] text-slate-800 mt-0.5">{cell.subtitle}</p>
                            <p className="text-[11px] font-mono text-slate-800 mt-0.5">{cell.location}</p>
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
      <div className="flex flex-wrap items-center gap-5 text-xs text-slate-600">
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
    </div>
  );
};
