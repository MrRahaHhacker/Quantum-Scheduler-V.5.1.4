import React, { useEffect, useState } from 'react';
import { Plus, Trash2, Save } from 'lucide-react';
import { api } from '../api';
import type { AppSettings } from '../types';

interface SettingsViewProps {
  onSaved: () => void;
  notify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

export const SettingsView: React.FC<SettingsViewProps> = ({ onSaved, notify }) => {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const s = await api.getSettings();
        setSettings(s);
      } catch (err) {
        notify(err instanceof Error ? err.message : 'Failed to load settings.', 'error');
      } finally {
        setLoading(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (loading || !settings) {
    return <div className="h-72 bg-white border border-slate-200 rounded-xl animate-pulse" />;
  }

  const toggleDay = (day: string) => {
    const exists = settings.working_days.includes(day);
    const next = exists
      ? settings.working_days.filter((d) => d !== day)
      : WEEKDAYS.filter((d) => d === day || settings.working_days.includes(d));
    setSettings({ ...settings, working_days: next });
  };

  const addSlot = () => {
    const last = settings.slots[settings.slots.length - 1];
    const start = last?.end || '09:00';
    const [hh, mm] = start.split(':').map((n) => parseInt(n, 10) || 0);
    const end = `${String((hh + 1) % 24).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
    setSettings({
      ...settings,
      slots: [...settings.slots, { start, end, label: `${start} - ${end}` }],
    });
  };

  const removeSlot = (idx: number) => {
    if (settings.slots.length <= 1) return;
    setSettings({
      ...settings,
      slots: settings.slots.filter((_, i) => i !== idx),
    });
  };

  const addBreak = () => {
    setSettings({
      ...settings,
      breaks: [
        ...settings.breaks,
        { after_slot: Math.min(2, settings.slots.length), name: 'Break', start: '11:00', end: '11:15' },
      ],
    });
  };

  const removeBreak = (idx: number) => {
    setSettings({
      ...settings,
      breaks: settings.breaks.filter((_, i) => i !== idx),
    });
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (settings.working_days.length === 0) {
      notify('Select at least one working day.', 'error');
      return;
    }
    setSaving(true);
    try {
      const cleaned: AppSettings = {
        ...settings,
        slots: settings.slots.map((sl) => ({ start: sl.start, end: sl.end })),
        breaks: settings.breaks.map((br) => ({
          after_slot: Number(br.after_slot),
          name: br.name.trim() || 'Break',
          start: br.start,
          end: br.end,
        })),
      };
      const saved = await api.saveSettings(cleaned);
      setSettings(saved);
      onSaved();
      notify('Settings saved and applied to solver.', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to save settings.', 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSave} className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Timetable Settings</h2>
          <p className="text-sm text-slate-600 mt-1">
            Configure working days, dynamic slots, named breaks, and faculty workload limits used directly by OR-Tools.
          </p>
        </div>
        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white text-sm font-semibold rounded-lg hover:bg-indigo-700 disabled:opacity-60 whitespace-nowrap shrink-0 cursor-pointer"
        >
          <Save className="w-4 h-4" />
          <span>{saving ? 'Saving...' : 'Save Settings'}</span>
        </button>
      </div>

      {/* Calendar Days */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
        <h3 className="text-base font-semibold text-slate-900">Working Days & Saturday Mode</h3>
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3">
          {WEEKDAYS.map((day) => (
            <label
              key={day}
              className={`flex items-center gap-2 px-3 py-2 rounded-lg border text-sm cursor-pointer transition-colors ${
                settings.working_days.includes(day)
                  ? 'border-indigo-600 bg-indigo-50 text-indigo-900 font-medium'
                  : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              <input
                type="checkbox"
                checked={settings.working_days.includes(day)}
                onChange={() => toggleDay(day)}
                className="accent-indigo-600"
              />
              <span>{day}</span>
            </label>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-slate-100">
          <span className="text-xs font-semibold text-slate-600 mr-2">Saturday Mode:</span>
          {(['Off', 'Half Day', 'Full Day'] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setSettings({ ...settings, saturday_mode: mode })}
              className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-colors cursor-pointer ${
                settings.saturday_mode === mode
                  ? 'bg-indigo-600 text-white border-indigo-600'
                  : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
              }`}
            >
              {mode}
            </button>
          ))}
        </div>
      </div>

      {/* Daily Slots */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-semibold text-slate-900">Daily Teaching Slots</h3>
          <button
            type="button"
            onClick={addSlot}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Slot</span>
          </button>
        </div>
        <div className="space-y-2.5">
          {settings.slots.map((slot, idx) => (
            <div key={idx} className="grid grid-cols-12 gap-3 items-center">
              <span className="col-span-2 text-xs font-mono font-medium text-slate-600">
                Slot {idx + 1}
              </span>
              <input
                type="time"
                value={slot.start}
                onChange={(e) => {
                  const next = settings.slots.slice();
                  next[idx] = { ...next[idx], start: e.target.value };
                  setSettings({ ...settings, slots: next });
                }}
                className="col-span-4 px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                type="time"
                value={slot.end}
                onChange={(e) => {
                  const next = settings.slots.slice();
                  next[idx] = { ...next[idx], end: e.target.value };
                  setSettings({ ...settings, slots: next });
                }}
                className="col-span-4 px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <div className="col-span-2 text-right">
                <button
                  type="button"
                  onClick={() => removeSlot(idx)}
                  disabled={settings.slots.length <= 1}
                  aria-label="Remove slot"
                  className="p-2 text-slate-400 hover:text-red-600 disabled:opacity-30 cursor-pointer"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Breaks */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-base font-semibold text-slate-900">Named Breaks</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              2-hour lab sessions automatically avoid spanning across any configured break.
            </p>
          </div>
          <button
            type="button"
            onClick={addBreak}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Break</span>
          </button>
        </div>
        {settings.breaks.length === 0 ? (
          <p className="text-sm text-slate-500">No breaks configured.</p>
        ) : (
          <div className="space-y-2.5">
            {settings.breaks.map((br, idx) => (
              <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-center">
                <div className="md:col-span-2">
                  <label className="text-[11px] text-slate-500 block mb-0.5">After Slot #</label>
                  <input
                    type="number"
                    min={0}
                    max={settings.slots.length}
                    value={br.after_slot}
                    onChange={(e) => {
                      const next = settings.breaks.slice();
                      next[idx] = { ...next[idx], after_slot: parseInt(e.target.value, 10) || 0 };
                      setSettings({ ...settings, breaks: next });
                    }}
                    className="w-full px-3 py-2 text-sm font-mono tabular-nums border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div className="md:col-span-4">
                  <label className="text-[11px] text-slate-500 block mb-0.5">Break Name</label>
                  <input
                    type="text"
                    value={br.name}
                    onChange={(e) => {
                      const next = settings.breaks.slice();
                      next[idx] = { ...next[idx], name: e.target.value };
                      setSettings({ ...settings, breaks: next });
                    }}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div className="md:col-span-2">
                  <label className="text-[11px] text-slate-500 block mb-0.5">Start</label>
                  <input
                    type="time"
                    value={br.start}
                    onChange={(e) => {
                      const next = settings.breaks.slice();
                      next[idx] = { ...next[idx], start: e.target.value };
                      setSettings({ ...settings, breaks: next });
                    }}
                    className="w-full px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div className="md:col-span-2">
                  <label className="text-[11px] text-slate-500 block mb-0.5">End</label>
                  <input
                    type="time"
                    value={br.end}
                    onChange={(e) => {
                      const next = settings.breaks.slice();
                      next[idx] = { ...next[idx], end: e.target.value };
                      setSettings({ ...settings, breaks: next });
                    }}
                    className="w-full px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div className="md:col-span-2 md:pt-4 text-right">
                  <button
                    type="button"
                    onClick={() => removeBreak(idx)}
                    aria-label="Remove break"
                    className="p-2 text-slate-400 hover:text-red-600 cursor-pointer"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Workload Rules */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <h3 className="text-base font-semibold text-slate-900">Workload & Solver Limits</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            { key: 'max_classes_per_day_faculty', label: 'Max Classes/Day (Faculty)', min: 1, max: 12, hint: 'Daily teaching limit' },
            { key: 'max_classes_per_week_faculty', label: 'Max Classes/Week (Faculty)', min: 1, max: 60, hint: 'Weekly teaching limit' },
            { key: 'max_lab_hours_per_day_course', label: 'Max Lab Hrs/Day (Course)', min: 0, max: 10, hint: 'Daily lab limit per batch' },
            { key: 'max_daily_lectures_per_subject', label: 'Max Daily Lec/Subject', min: 1, max: 6, hint: 'Max same-subject lectures/day' },
            { key: 'max_gap_hours_per_day_course', label: 'Max Gap Hrs/Day (Course)', min: 0, max: 6, hint: '0 = zero gaps (Flexible mode)' },
            { key: 'min_classes_per_day_course', label: 'Min Classes/Day (Course)', min: 0, max: 6, hint: '1 prevents completely blank days' },
            { key: 'solver_time_limit', label: 'Solver Limit (seconds)', min: 10, max: 600, hint: 'Auto-stops after 30s if optimal' },
          ].map((field) => (
            <div key={field.key}>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">{field.label}</label>
              <input
                type="number"
                min={field.min}
                max={field.max}
                value={(settings[field.key as keyof AppSettings] as number | undefined) ?? field.min}
                onChange={(e) => {
                  const parsed = parseInt(e.target.value, 10);
                  const val = Number.isNaN(parsed) ? field.min : Math.max(field.min, Math.min(field.max, parsed));
                  setSettings({
                    ...settings,
                    [field.key]: val,
                  });
                }}
                className="w-full px-3 py-2 text-sm font-mono tabular-nums border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <p className="text-[11px] text-slate-500 mt-1">{field.hint}</p>
            </div>
          ))}
        </div>
      </div>
    </form>
  );
};
