import React from 'react';
import { AlertTriangle, CheckCircle2, ArrowRight, XCircle } from 'lucide-react';
import type { NavSection, PrecheckResult, VersionSummary } from '../types';

interface OverviewViewProps {
  precheck: PrecheckResult | null;
  versions: VersionSummary[];
  loading: boolean;
  onNavigate: (section: NavSection) => void;
  onOpenVersion: (id: number) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  precheck,
  versions,
  loading,
  onNavigate,
  onOpenVersion,
}) => {
  if (loading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-24 bg-white border border-slate-200 rounded-xl" />
          ))}
        </div>
        <div className="h-64 bg-white border border-slate-200 rounded-xl" />
      </div>
    );
  }

  const s = precheck?.summary;
  const published = versions.find((v) => v.status === 'Published') || versions[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Academic Scheduling Overview</h2>
          <p className="text-sm text-slate-600 mt-1">
            Review dataset readiness, faculty workload distribution, and saved timetable versions.
          </p>
        </div>
        <button
          type="button"
          onClick={() => onNavigate('generator')}
          className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white text-sm font-semibold rounded-lg hover:bg-indigo-700 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
        >
          <span>Run Generator</span>
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Courses & Subjects</p>
          <p className="text-2xl font-bold font-mono tabular-nums text-slate-900 mt-1">
            {s?.courses ?? 0} <span className="text-sm font-normal text-slate-400">/ {s?.subjects ?? 0}</span>
          </p>
          <p className="text-xs text-slate-500 mt-1">Active divisions and courses</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Faculty & Rooms</p>
          <p className="text-2xl font-bold font-mono tabular-nums text-slate-900 mt-1">
            {s?.faculty ?? 0} <span className="text-sm font-normal text-slate-400">/ {(s?.rooms ?? 0) + (s?.labs ?? 0)}</span>
          </p>
          <p className="text-xs text-slate-500 mt-1">
            {s?.rooms ?? 0} classrooms · {s?.labs ?? 0} labs
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Weekly Demand</p>
          <p className="text-2xl font-bold font-mono tabular-nums text-slate-900 mt-1">
            {s?.total_required_hours ?? 0} <span className="text-sm font-normal text-slate-400">hrs</span>
          </p>
          <p className="text-xs text-slate-500 mt-1">
            Capacity: <span className="font-mono tabular-nums">{s?.total_faculty_capacity ?? 0}</span> hrs/wk
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Calendar Grid</p>
          <p className="text-2xl font-bold font-mono tabular-nums text-slate-900 mt-1">
            {s?.active_days ?? 0} <span className="text-sm font-normal text-slate-400">× {s?.slots_per_day ?? 0}</span>
          </p>
          <p className="text-xs text-slate-500 mt-1">
            <span className="font-mono tabular-nums">{s?.weekly_slots_per_course ?? 0}</span> slots/course/wk
          </p>
        </div>
      </div>

      {/* Readiness Banner */}
      {precheck && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2">
              {precheck.ready ? (
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              ) : (
                <XCircle className="w-5 h-5 text-red-600 shrink-0" />
              )}
              <h3 className="text-base font-semibold text-slate-900">
                {precheck.ready ? 'Dataset Ready for Optimization' : 'Action Required Before Generating'}
              </h3>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('data')}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 whitespace-nowrap shrink-0 cursor-pointer"
            >
              Manage Data Tables
            </button>
          </div>

          {precheck.blockers.length > 0 && (
            <ul className="space-y-1.5 text-sm text-red-700">
              {precheck.blockers.map((b, i) => (
                <li key={i} className="flex items-start gap-2">
                  <XCircle className="w-4 h-4 mt-0.5 shrink-0" />
                  <span>{b}</span>
                </li>
              ))}
            </ul>
          )}

          {precheck.warnings.length > 0 && (
            <ul className="space-y-1.5 text-sm text-amber-800">
              {precheck.warnings.map((w, i) => (
                <li key={i} className="flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          )}

          {precheck.ready && precheck.warnings.length === 0 && (
            <p className="text-sm text-slate-600">
              All subjects have assigned faculty, lab requirements have matching rooms, and weekly loads fit within limits.
            </p>
          )}
        </div>
      )}

      {/* Split Lower Grid: Estimated Faculty Load & Latest Snapshot */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
        <div className="lg:col-span-2 bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Estimated Faculty Weekly Load</h3>
            <span className="text-xs text-slate-500">Shared subjects split equally for estimate</span>
          </div>
          <div className="overflow-x-auto max-h-80">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 border-b border-slate-200 sticky top-0">
                <tr>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Faculty</th>
                  <th className="text-right px-4 py-2.5 text-xs font-semibold text-slate-600">Est. Hours</th>
                  <th className="text-right px-4 py-2.5 text-xs font-semibold text-slate-600">Weekly Limit</th>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(precheck?.faculty_workload_preview || []).map((row) => (
                  <tr key={row.faculty_id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5 text-slate-900">
                      <span className="font-medium">{row.faculty_name}</span>
                      <span className="text-xs text-slate-400 font-mono ml-2">{row.faculty_id}</span>
                      {row.custom_timing && (
                        <span className="text-xs text-indigo-700 ml-2">
                          · {row.faculty_type || 'Custom'} ({row.available_slots ?? 0} free)
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right font-mono tabular-nums text-slate-800">
                      {row.estimated_hours.toFixed(1)}
                    </td>
                    <td className="px-4 py-2.5 text-right font-mono tabular-nums text-slate-500">
                      {row.limit}
                    </td>
                    <td className="px-4 py-2.5 text-xs font-medium">
                      {row.overloaded ? (
                        <span className="text-amber-700">Potential Overload</span>
                      ) : (
                        <span className="text-emerald-700">Within Limit</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Latest Snapshot</h3>
            <button
              type="button"
              onClick={() => onNavigate('versions')}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 cursor-pointer"
            >
              All ({versions.length})
            </button>
          </div>
          {published ? (
            <div className="space-y-3">
              <div>
                <p className="text-sm font-semibold text-slate-900">{published.label}</p>
                <p className="text-xs text-slate-500 mt-0.5">
                  {published.status} ·{' '}
                  {published.mode === 'best_effort'
                    ? 'Best-Effort'
                    : published.mode === 'compact'
                      ? 'Compact'
                      : 'Flexible'}{' '}
                  · {published.created_at ? new Date(published.created_at).toLocaleDateString() : ''}
                </p>
              </div>
              <div className="grid grid-cols-2 gap-3 pt-2 border-t border-slate-100 text-xs">
                <div>
                  <span className="text-slate-500 block">Solve Time</span>
                  <span className="font-mono tabular-nums font-semibold text-slate-900">
                    {published.metrics?.solve_seconds ?? 0}s
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block">Total Gaps</span>
                  <span className="font-mono tabular-nums font-semibold text-slate-900">
                    {published.metrics?.total_gaps ?? 0}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block">Sessions</span>
                  <span className="font-mono tabular-nums font-semibold text-slate-900">
                    {published.metrics?.total_sessions ?? 0}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block">Max Fac / Day</span>
                  <span className="font-mono tabular-nums font-semibold text-slate-900">
                    {published.metrics?.max_faculty_day ?? 0}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onOpenVersion(published.id)}
                className="w-full py-2 px-4 text-sm font-semibold text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 transition-colors cursor-pointer"
              >
                Open Timetable Preview
              </button>
            </div>
          ) : (
            <div className="py-6 text-center space-y-3">
              <p className="text-sm text-slate-500">No schedules generated yet.</p>
              <button
                type="button"
                onClick={() => onNavigate('generator')}
                className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 transition-colors cursor-pointer"
              >
                Generate First Timetable
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
