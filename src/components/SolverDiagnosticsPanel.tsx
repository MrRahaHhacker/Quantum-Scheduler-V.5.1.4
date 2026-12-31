import React from 'react';
import { AlertTriangle, XCircle, Scale } from 'lucide-react';
import type { VersionMetrics } from '../types';

interface SolverDiagnosticsPanelProps {
  metrics?: VersionMetrics | null;
  compactHeader?: boolean;
}

export const SolverDiagnosticsPanel: React.FC<SolverDiagnosticsPanelProps> = ({
  metrics,
  compactHeader = false,
}) => {
  if (!metrics) return null;
  const diagnostics = metrics.diagnostics ?? [];
  const shared = metrics.shared_subject_distribution ?? [];

  if (diagnostics.length === 0 && shared.length === 0) return null;

  return (
    <div className="space-y-4">
      {diagnostics.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-200 bg-amber-50 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0" />
              <h3 className="text-sm font-semibold text-amber-950">
                {metrics.partial
                  ? `Best-Effort Timetable (${metrics.unscheduled_hours ?? 0} hr unscheduled) — Actionable Root Causes`
                  : metrics.relaxed
                    ? 'Policy Limit Relaxed — Details & Suggested Fixes'
                    : metrics.fallback_used
                      ? 'Compact Mode Fell Back to Flexible — Why Gaps Were Needed'
                      : 'Diagnostics & Root Cause Analysis'}
              </h3>
            </div>
            {!compactHeader && metrics.effective_mode && (
              <span className="text-xs font-mono text-amber-900">
                Requested: {metrics.requested_mode ?? 'compact'} → Used: {metrics.effective_mode}
              </span>
            )}
          </div>
          <div className="divide-y divide-slate-100">
            {diagnostics.map((d, idx) => (
              <div key={`${d.category}-${idx}`} className="px-5 py-3.5 text-sm space-y-1">
                <div className="flex items-start gap-2">
                  {d.severity === 'error' ? (
                    <XCircle className="w-4 h-4 text-red-600 mt-0.5 shrink-0" />
                  ) : (
                    <AlertTriangle className="w-4 h-4 text-amber-600 mt-0.5 shrink-0" />
                  )}
                  <div className="space-y-0.5 min-w-0">
                    <p className="font-semibold text-slate-900">{d.title}</p>
                    <p className="text-xs text-slate-700">
                      <span className="font-medium text-slate-900">Why:</span> {d.reason}
                    </p>
                    <p className="text-xs text-indigo-700">
                      <span className="font-medium">How to fix:</span> {d.suggestion}
                    </p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {shared.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-200 flex items-center gap-2">
            <Scale className="w-4 h-4 text-indigo-600 shrink-0" />
            <h3 className="text-sm font-semibold text-slate-900">
              Multi-Teacher Load Division (1 Fixed Teacher per Batch)
            </h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 border-b border-slate-200">
                <tr>
                  <th className="text-left px-4 py-2.5 font-semibold text-slate-600">Subject</th>
                  <th className="text-left px-4 py-2.5 font-semibold text-slate-600">Faculty Allocation (Batch-Fixed)</th>
                  <th className="text-right px-4 py-2.5 font-semibold text-slate-600 whitespace-nowrap">Total Hrs</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shared.map((item) => (
                  <tr key={item.subject_id}>
                    <td className="px-4 py-3 align-top">
                      <p className="font-semibold text-slate-900">{item.subject_name}</p>
                      <p className="font-mono text-slate-500">
                        {item.subject_id} · {item.total_batches} batches
                      </p>
                    </td>
                    <td className="px-4 py-3">
                      <div className="space-y-1.5">
                        {item.faculty_breakdown.map((b) => (
                          <div key={b.faculty_id} className="flex flex-wrap items-baseline justify-between gap-2">
                            <span className="text-slate-800">
                              <span className="font-semibold">{b.faculty_name}</span>{' '}
                              <span className="font-mono text-slate-500">({b.faculty_id})</span>
                              {': '}
                              {b.courses.length > 0 ? b.courses.join(', ') : '0 batches'}
                            </span>
                            <span className="font-mono tabular-nums text-slate-600 whitespace-nowrap">
                              {b.hours}h subject · {b.weekly_total}/{b.effective_capacity}h total
                            </span>
                          </div>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right align-top font-mono tabular-nums text-slate-800 whitespace-nowrap">
                      {item.total_hours}h
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
