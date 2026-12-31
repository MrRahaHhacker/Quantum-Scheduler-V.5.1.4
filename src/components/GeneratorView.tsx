import React, { useEffect, useRef, useState } from 'react';
import { Play, Square, AlertTriangle, CheckCircle2, XCircle } from 'lucide-react';
import { api } from '../api';
import type { PrecheckResult, VersionMetrics } from '../types';
import { SolverDiagnosticsPanel } from './SolverDiagnosticsPanel';

interface GeneratorViewProps {
  precheck: PrecheckResult | null;
  onVersionCreated: (versionId: number) => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

export const GeneratorView: React.FC<GeneratorViewProps> = ({
  precheck,
  onVersionCreated,
  notify,
}) => {
  const [mode, setMode] = useState<'compact' | 'flexible'>('compact');
  const [label, setLabel] = useState('');
  const [running, setRunning] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>(['Ready to generate timetable. Review pre-check status above and click Generate.']);
  const [logHeight, setLogHeight] = useState(288);
  const [resultState, setResultState] = useState<'idle' | 'completed' | 'failed' | 'cancelled'>('idle');
  const [createdVersionId, setCreatedVersionId] = useState<number | null>(null);
  const [lastMetrics, setLastMetrics] = useState<VersionMetrics | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [bestSolutions, setBestSolutions] = useState(0);
  const [bestObjective, setBestObjective] = useState<number | null>(null);
  const [stoppingMode, setStoppingMode] = useState<'none' | 'cancel' | 'save'>('none');

  const esRef = useRef<EventSource | null>(null);
  const logBoxRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (!running) return;
    const start = Date.now();
    const timer = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - start) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [running]);

  useEffect(() => {
    if (logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [logs]);

  useEffect(() => {
    return () => {
      esRef.current?.close();
    };
  }, []);

  const handleStart = async () => {
    setRunning(true);
    setResultState('idle');
    setCreatedVersionId(null);
    setLastMetrics(null);
    setElapsedSec(0);
    setBestSolutions(0);
    setBestObjective(null);
    setStoppingMode('none');
    setLogs([`Starting OR-Tools solver in '${mode}' mode...`]);
    try {
      const { job_id } = await api.startSolver(mode, label.trim());
      setJobId(job_id);
      const es = new EventSource(api.solverStreamUrl(job_id));
      esRef.current = es;

      es.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'log') {
            setLogs((prev) => [...prev, String(data.message)]);
          } else if (data.type === 'progress') {
            if (typeof data.solutions === 'number') setBestSolutions(data.solutions);
            if (typeof data.objective === 'number') setBestObjective(data.objective);
          } else if (data.type === 'done') {
            es.close();
            esRef.current = null;
            setRunning(false);
            setJobId(null);
            setStoppingMode('none');
            if (data.metrics) {
              setLastMetrics(data.metrics as VersionMetrics);
            }
            if (data.status === 'completed' && data.version_id) {
              setResultState('completed');
              setCreatedVersionId(data.version_id);
              const m = data.metrics as VersionMetrics | undefined;
              if (m?.partial) {
                notify(
                  `Best-effort timetable saved (Version #${data.version_id}) — ${m.unscheduled_hours ?? 0} hr(s) left out. See diagnostics below.`,
                  'info'
                );
              } else if (m?.fallback_used || m?.relaxed) {
                notify(
                  `Timetable saved (Version #${data.version_id}) using automatic fallback. Review diagnostics below.`,
                  'info'
                );
              } else {
                notify('Timetable generated and saved as a new Draft version.', 'success');
              }
            } else if (data.status === 'cancelled') {
              setResultState('cancelled');
              notify('Generation cancelled.', 'info');
            } else {
              setResultState('failed');
              notify(data.error || 'No feasible timetable found.', 'error');
            }
          }
        } catch {
          // ignore malformed SSE chunk
        }
      };

      es.onerror = () => {
        es.close();
        esRef.current = null;
        setRunning(false);
        setJobId(null);
        setStoppingMode('none');
      };
    } catch (err) {
      setRunning(false);
      setStoppingMode('none');
      setResultState('failed');
      setLogs((prev) => [...prev, `Error: ${err instanceof Error ? err.message : 'Failed to start job.'}`]);
      notify(err instanceof Error ? err.message : 'Failed to start generator.', 'error');
    }
  };

  const handleCancel = async () => {
    if (!jobId || stoppingMode !== 'none') return;
    setStoppingMode('cancel');
    try {
      await api.cancelSolver(jobId);
      setLogs((prev) => [...prev, 'Cancellation requested — stopping search immediately...']);
    } catch {
      setStoppingMode('none');
    }
  };

  const handleUseBest = async () => {
    if (!jobId || stoppingMode !== 'none') return;
    setStoppingMode('save');
    try {
      await api.stopAndSaveSolver(jobId);
      setLogs((prev) => [...prev, `Accepting best solution #${bestSolutions} — finalizing and saving...`]);
    } catch {
      setStoppingMode('none');
    }
  };

  const beginResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = logHeight;
    const onMove = (ev: MouseEvent) => {
      setLogHeight(Math.max(160, Math.min(640, startH + (ev.clientY - startY))));
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-slate-900">Timetable Generator</h2>
        <p className="text-sm text-slate-600 mt-1">
          Runs Google OR-Tools CP-SAT in the background with live progress logs and safe cancellation.
        </p>
      </div>

      {/* Pre-check Summary */}
      {precheck && (precheck.blockers.length > 0 || precheck.warnings.length > 0) && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-2">
          {precheck.blockers.map((b, i) => (
            <p key={`b-${i}`} className="text-sm text-red-700 flex items-start gap-2">
              <XCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{b}</span>
            </p>
          ))}
          {precheck.warnings.map((w, i) => (
            <p key={`w-${i}`} className="text-sm text-amber-800 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0 text-amber-600" />
              <span>{w}</span>
            </p>
          ))}
        </div>
      )}

      {/* Controls */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="space-y-2.5">
            <span className="text-xs font-semibold text-slate-700 block">Scheduling Mode</span>
            <div className="grid grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setMode('compact')}
                className={`p-3.5 rounded-lg border text-left transition-colors cursor-pointer ${
                  mode === 'compact'
                    ? 'border-indigo-600 bg-indigo-50 text-indigo-950'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <span className="text-sm font-semibold block">Compact (Strict)</span>
                <span className="text-xs text-slate-500 mt-0.5 block">Zero free gaps between daily classes</span>
              </button>
              <button
                type="button"
                onClick={() => setMode('flexible')}
                className={`p-3.5 rounded-lg border text-left transition-colors cursor-pointer ${
                  mode === 'flexible'
                    ? 'border-indigo-600 bg-indigo-50 text-indigo-950'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <span className="text-sm font-semibold block">Flexible</span>
                <span className="text-xs text-slate-500 mt-0.5 block">Minimizes gaps while allowing flexibility</span>
              </button>
            </div>
          </div>

          <div className="space-y-2.5">
            <label htmlFor="version-label" className="text-xs font-semibold text-slate-700 block">
              Snapshot Label (optional)
            </label>
            <input
              id="version-label"
              type="text"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="e.g., Sem-V Draft 1"
              className="w-full px-3 py-2.5 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button
                type="button"
                onClick={handleStart}
                disabled={running}
                className="inline-flex items-center gap-2 px-5 py-2.5 bg-indigo-600 text-white text-sm font-semibold rounded-lg hover:bg-indigo-700 disabled:opacity-60 transition-colors cursor-pointer"
              >
                <Play className="w-4 h-4" />
                <span>{running ? `Solving (${elapsedSec}s)...` : 'Generate Timetable'}</span>
              </button>
              {running && bestSolutions > 0 && (
                <button
                  type="button"
                  onClick={handleUseBest}
                  disabled={stoppingMode !== 'none'}
                  className="inline-flex items-center gap-2 px-4 py-2.5 bg-emerald-700 text-white text-sm font-semibold rounded-lg hover:bg-emerald-800 disabled:opacity-60 transition-colors cursor-pointer"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  <span>
                    {stoppingMode === 'save' ? 'Saving Best...' : `Use Best Found (#${bestSolutions})`}
                  </span>
                </button>
              )}
              {running && (
                <button
                  type="button"
                  onClick={handleCancel}
                  disabled={stoppingMode !== 'none'}
                  className="inline-flex items-center gap-2 px-4 py-2.5 bg-white text-red-700 border border-red-300 text-sm font-semibold rounded-lg hover:bg-red-50 disabled:opacity-60 transition-colors cursor-pointer"
                >
                  <Square className="w-3.5 h-3.5" />
                  <span>{stoppingMode === 'cancel' ? 'Stopping...' : 'Cancel'}</span>
                </button>
              )}
            </div>
          </div>
        </div>

        {resultState === 'completed' && createdVersionId && (
          <div
            className={`flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-lg border ${
              lastMetrics?.partial || lastMetrics?.relaxed || lastMetrics?.fallback_used
                ? 'bg-amber-50 border-amber-200'
                : 'bg-emerald-50 border-emerald-200'
            }`}
          >
            <div
              className={`flex items-center gap-2 text-sm font-semibold ${
                lastMetrics?.partial || lastMetrics?.relaxed || lastMetrics?.fallback_used
                  ? 'text-amber-950'
                  : 'text-emerald-900'
              }`}
            >
              {lastMetrics?.partial || lastMetrics?.relaxed || lastMetrics?.fallback_used ? (
                <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
              ) : (
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              )}
              <span>
                {lastMetrics?.partial
                  ? `Best-effort timetable saved as Version #${createdVersionId} (${lastMetrics.unscheduled_hours ?? 0} hr unscheduled — see root causes below).`
                  : lastMetrics?.relaxed
                    ? `Timetable saved as Version #${createdVersionId} with relaxed policy limit(s) — see details below.`
                    : lastMetrics?.fallback_used
                      ? `Compact was infeasible — automatically generated Flexible timetable as Version #${createdVersionId}.`
                      : `Generation completed and saved as Version #${createdVersionId}.`}
              </span>
            </div>
            <button
              type="button"
              onClick={() => onVersionCreated(createdVersionId)}
              className={`px-4 py-2 text-white text-xs font-semibold rounded-lg whitespace-nowrap shrink-0 cursor-pointer ${
                lastMetrics?.partial || lastMetrics?.relaxed || lastMetrics?.fallback_used
                  ? 'bg-amber-700 hover:bg-amber-800'
                  : 'bg-emerald-700 hover:bg-emerald-800'
              }`}
            >
              Preview & Export Excel
            </button>
          </div>
        )}
      </div>

      {/* Actionable Root-Cause Diagnostics & Multi-Teacher Load Division */}
      <SolverDiagnosticsPanel metrics={lastMetrics} />

      {/* Resizable Streaming Console */}
      <div className="bg-slate-950 border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-4 py-2.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-medium text-slate-300">Solver Output Logs</span>
          <span className="text-xs font-mono text-slate-400 tabular-nums">
            {running
              ? bestSolutions > 0
                ? `Optimizing · ${elapsedSec}s · Best #${bestSolutions} (obj ${bestObjective ?? '—'})`
                : `Searching · ${elapsedSec}s`
              : resultState === 'completed'
                ? 'Completed'
                : resultState === 'failed'
                  ? 'Failed'
                  : resultState === 'cancelled'
                    ? 'Cancelled'
                    : 'Idle'}
          </span>
        </div>
        <pre
          ref={logBoxRef}
          style={{ height: `${logHeight}px` }}
          className="p-4 text-xs font-mono text-slate-200 overflow-y-auto whitespace-pre-wrap leading-relaxed"
        >
          {logs.join('\n')}
        </pre>
        <div
          onMouseDown={beginResize}
          title="Drag to resize log window"
          className="h-3 bg-slate-900 border-t border-slate-800 cursor-ns-resize flex items-center justify-center"
        >
          <div className="w-10 h-1 rounded-full bg-slate-600" />
        </div>
      </div>
    </div>
  );
};
