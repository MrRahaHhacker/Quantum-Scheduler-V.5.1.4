import React, { useState } from 'react';
import { Download, Eye, RotateCcw, Trash2, Check, X, Pencil } from 'lucide-react';
import { api } from '../api';
import type { VersionSummary } from '../types';

interface VersionsViewProps {
  versions: VersionSummary[];
  onRefresh: () => void;
  onOpenVersion: (id: number) => void;
  onSettingsRestored: () => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

export const VersionsView: React.FC<VersionsViewProps> = ({
  versions,
  onRefresh,
  onOpenVersion,
  onSettingsRestored,
  notify,
}) => {
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editLabel, setEditLabel] = useState('');

  const handleToggleStatus = async (v: VersionSummary) => {
    const next = v.status === 'Published' ? 'Draft' : 'Published';
    try {
      await api.updateVersion(v.id, { status: next });
      onRefresh();
      notify(`Version #${v.id} marked as ${next}.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Status update failed.', 'error');
    }
  };

  const handleSaveLabel = async (id: number) => {
    if (!editLabel.trim()) return;
    try {
      await api.updateVersion(id, { label: editLabel.trim() });
      setEditingId(null);
      onRefresh();
      notify('Version renamed.', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Rename failed.', 'error');
    }
  };

  const handleRestore = async (id: number) => {
    try {
      await api.restoreVersionSettings(id);
      onSettingsRestored();
      notify(`Restored settings snapshot from version #${id}.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Restore failed.', 'error');
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await api.deleteVersion(id);
      onRefresh();
      notify(`Deleted version #${id}.`, 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Delete failed.', 'error');
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900">Saved Timetable Versions</h2>
        <p className="text-sm text-slate-600 mt-1">
          Manage Draft and Published snapshots, restore past settings, or re-download formatted Excel workbooks anytime.
        </p>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        {versions.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No saved versions yet. Generate a timetable to create your first snapshot.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 border-b border-slate-200">
                <tr>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Version</th>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Mode / Metrics</th>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Status</th>
                  <th className="text-left px-4 py-2.5 text-xs font-semibold text-slate-600">Exports</th>
                  <th className="text-right px-4 py-2.5 text-xs font-semibold text-slate-600">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {versions.map((v) => (
                  <tr key={v.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      {editingId === v.id ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            type="text"
                            value={editLabel}
                            onChange={(e) => setEditLabel(e.target.value)}
                            className="px-2 py-1 text-xs border border-slate-300 rounded focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          />
                          <button
                            type="button"
                            onClick={() => handleSaveLabel(v.id)}
                            className="p-1 text-emerald-600 hover:bg-emerald-50 rounded cursor-pointer"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="p-1 text-slate-400 hover:bg-slate-100 rounded cursor-pointer"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-900">{v.label}</span>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingId(v.id);
                                setEditLabel(v.label);
                              }}
                              aria-label="Rename version"
                              className="text-slate-400 hover:text-indigo-600 cursor-pointer"
                            >
                              <Pencil className="w-3 h-3" />
                            </button>
                          </div>
                          <p className="text-xs text-slate-500 mt-0.5 font-mono">
                            #{v.id} · {v.created_at ? new Date(v.created_at).toLocaleString() : ''}
                          </p>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-700">
                      <span className="font-medium">
                        {v.mode === 'best_effort'
                          ? 'Best-Effort'
                          : v.mode.charAt(0).toUpperCase() + v.mode.slice(1)}
                      </span>
                      {' · '}
                      <span className="font-mono tabular-nums">{v.metrics?.total_gaps ?? 0} gaps</span>
                      {' · '}
                      <span className="font-mono tabular-nums">{v.metrics?.solve_seconds ?? 0}s</span>
                      {v.metrics?.partial && (
                        <span className="text-amber-700 font-medium">
                          {' · '}
                          {v.metrics.unscheduled_hours ?? 0}h unscheduled
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => handleToggleStatus(v)}
                        className={`text-xs font-semibold hover:underline cursor-pointer ${
                          v.status === 'Published' ? 'text-emerald-700' : 'text-amber-700'
                        }`}
                      >
                        {v.status}
                      </button>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2 text-xs font-medium">
                        {(['course', 'faculty', 'lab'] as const).map((kind) => (
                          <a
                            key={kind}
                            href={api.exportExcelUrl(v.id, kind)}
                            className="inline-flex items-center gap-1 text-indigo-600 hover:text-indigo-800 whitespace-nowrap"
                          >
                            <Download className="w-3 h-3" />
                            <span className="capitalize">{kind}</span>
                          </a>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => onOpenVersion(v.id)}
                        title="Preview timetable"
                        className="p-1.5 text-slate-500 hover:text-indigo-600 rounded cursor-pointer"
                      >
                        <Eye className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleRestore(v.id)}
                        title="Restore settings from this version"
                        className="p-1.5 text-slate-500 hover:text-amber-700 rounded ml-1 cursor-pointer"
                      >
                        <RotateCcw className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(v.id)}
                        title="Delete version"
                        className="p-1.5 text-slate-500 hover:text-red-600 rounded ml-1 cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
