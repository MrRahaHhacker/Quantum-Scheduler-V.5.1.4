import React, { useMemo, useState } from 'react';
import { X, Save, RotateCcw } from 'lucide-react';
import type { AppSettings, FacultyAvailability, FacultyRow } from '../types';

interface FacultyAvailabilityModalProps {
  faculty: FacultyRow;
  settings: AppSettings;
  onClose: () => void;
  onSave: (facultyId: string, availability: FacultyAvailability) => Promise<void>;
}

const ORDERED_WEEK = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

export const FacultyAvailabilityModal: React.FC<FacultyAvailabilityModalProps> = ({
  faculty,
  settings,
  onClose,
  onSave,
}) => {
  const activeDays = useMemo(() => {
    const selected = new Set(settings.working_days);
    if (settings.saturday_mode === 'Off') selected.delete('Saturday');
    else selected.add('Saturday');
    const list = ORDERED_WEEK.filter((d) => selected.has(d));
    return list.length > 0 ? list : ORDERED_WEEK.slice(0, 5);
  }, [settings]);

  const slots = settings.slots;
  const maxSlotIdx = Math.max(0, slots.length - 1);

  const initial: FacultyAvailability = faculty.availability || {
    mode: 'default',
    faculty_type: 'Regular',
    earliest_slot: 0,
    latest_slot: null,
    unavailable_days: [],
    unavailable_slots: {},
  };

  const [mode, setMode] = useState<'default' | 'custom'>(initial.mode);
  const [facultyType, setFacultyType] = useState<'Regular' | 'Visiting'>(initial.faculty_type);
  const [earliestSlot, setEarliestSlot] = useState<number>(initial.earliest_slot || 0);
  const [latestSlot, setLatestSlot] = useState<number>(
    initial.latest_slot !== null && initial.latest_slot !== undefined ? Math.min(initial.latest_slot, maxSlotIdx) : maxSlotIdx
  );
  const [unavailDays, setUnavailDays] = useState<string[]>(initial.unavailable_days || []);
  const [unavailSlots, setUnavailSlots] = useState<Record<string, number[]>>(initial.unavailable_slots || {});
  const [saving, setSaving] = useState(false);

  const isAvailable = (day: string, slotIdx: number): boolean => {
    if (mode === 'default') return true;
    if (unavailDays.includes(day)) return false;
    if (slotIdx < earliestSlot || slotIdx > latestSlot) return false;
    return !(unavailSlots[day] || []).includes(slotIdx);
  };

  const totalAvailable = useMemo(() => {
    let count = 0;
    for (const d of activeDays) {
      for (let s = 0; s < slots.length; s++) {
        if (isAvailable(d, s)) count++;
      }
    }
    return count;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, earliestSlot, latestSlot, unavailDays, unavailSlots, activeDays, slots.length]);

  const toggleDay = (day: string) => {
    setMode('custom');
    setUnavailDays((prev) => (prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day]));
  };

  const toggleCell = (day: string, slotIdx: number) => {
    setMode('custom');
    if (unavailDays.includes(day)) {
      setUnavailDays((prev) => prev.filter((d) => d !== day));
      return;
    }
    setUnavailSlots((prev) => {
      const current = prev[day] || [];
      const next = current.includes(slotIdx) ? current.filter((s) => s !== slotIdx) : [...current, slotIdx].sort((a, b) => a - b);
      return { ...prev, [day]: next };
    });
  };

  const resetToDefault = () => {
    setMode('default');
    setFacultyType('Regular');
    setEarliestSlot(0);
    setLatestSlot(maxSlotIdx);
    setUnavailDays([]);
    setUnavailSlots({});
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(faculty.faculty_id, {
        mode,
        faculty_type: facultyType,
        earliest_slot: mode === 'custom' ? earliestSlot : 0,
        latest_slot: mode === 'custom' ? latestSlot : null,
        unavailable_days: mode === 'custom' ? unavailDays : [],
        unavailable_slots: mode === 'custom' ? unavailSlots : {},
      });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
      <div className="bg-white border border-slate-200 rounded-xl w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-4">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">Faculty Time Availability</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              {faculty.faculty_name} · <span className="font-mono">{faculty.faculty_id}</span> ·{' '}
              <span className="font-mono tabular-nums font-medium text-slate-700">
                {totalAvailable} / {activeDays.length * slots.length} slots available
              </span>
            </p>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 text-slate-400 hover:text-slate-700 cursor-pointer">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 overflow-y-auto space-y-5">
          {/* Mode + Faculty Type */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-700 block">Timing Mode</span>
              <div className="flex items-center gap-2">
                {(['default', 'custom'] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMode(m)}
                    className={`flex-1 py-2 px-3 text-xs font-semibold rounded-lg border transition-colors cursor-pointer ${
                      mode === m
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    {m === 'default' ? 'Default (All Slots)' : 'Custom Timing'}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-700 block">Faculty Type</span>
              <div className="flex items-center gap-2">
                {(['Regular', 'Visiting'] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => {
                      setFacultyType(t);
                      if (t === 'Visiting' && mode === 'default') setMode('custom');
                    }}
                    className={`flex-1 py-2 px-3 text-xs font-semibold rounded-lg border transition-colors cursor-pointer ${
                      facultyType === t
                        ? 'bg-slate-900 text-white border-slate-900'
                        : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {mode === 'default' ? (
            <div className="p-4 rounded-lg bg-slate-50 border border-slate-200 text-sm text-slate-600">
              This faculty member uses the default schedule and is available during all working days and teaching slots. Switch to <span className="font-semibold text-slate-900">Custom Timing</span> to configure late arrivals, early departures, or visiting days.
            </div>
          ) : (
            <>
              {/* Quick Commuter Window */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 p-4 rounded-lg bg-slate-50 border border-slate-200">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Earliest Arrival Slot (Morning)
                  </label>
                  <select
                    value={earliestSlot}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setEarliestSlot(val);
                      if (val > latestSlot) setLatestSlot(val);
                    }}
                    className="w-full px-3 py-2 text-xs font-mono bg-white border border-slate-300 rounded-lg"
                  >
                    {slots.map((sl, idx) => (
                      <option key={idx} value={idx}>
                        Slot {idx + 1}: {sl.label || `${sl.start} - ${sl.end}`}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Latest Available Slot (Departure)
                  </label>
                  <select
                    value={latestSlot}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setLatestSlot(val);
                      if (val < earliestSlot) setEarliestSlot(val);
                    }}
                    className="w-full px-3 py-2 text-xs font-mono bg-white border border-slate-300 rounded-lg"
                  >
                    {slots.map((sl, idx) => (
                      <option key={idx} value={idx}>
                        Slot {idx + 1}: {sl.label || `${sl.start} - ${sl.end}`}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Interactive Day × Slot Matrix */}
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>Click any slot to block/unblock, or click a day name to mark the entire day off.</span>
                  <div className="flex items-center gap-3">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-sm bg-emerald-100 border border-emerald-400" />
                      Available
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-sm bg-red-50 border border-red-300" />
                      Unavailable
                    </span>
                  </div>
                </div>
                <div className="border border-slate-200 rounded-lg overflow-x-auto">
                  <table className="w-full border-collapse text-xs">
                    <thead className="bg-slate-50">
                      <tr>
                        <th className="border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-600">
                          Slot
                        </th>
                        {activeDays.map((day) => {
                          const dayOff = unavailDays.includes(day);
                          return (
                            <th key={day} className="border-b border-r last:border-r-0 border-slate-200 px-2 py-2 text-center">
                              <button
                                type="button"
                                onClick={() => toggleDay(day)}
                                className={`font-semibold cursor-pointer hover:underline ${
                                  dayOff ? 'text-red-600 line-through' : 'text-slate-700'
                                }`}
                              >
                                {day.slice(0, 3)}
                              </button>
                            </th>
                          );
                        })}
                      </tr>
                    </thead>
                    <tbody>
                      {slots.map((sl, sIdx) => (
                        <tr key={sIdx}>
                          <td className="border-b last:border-b-0 border-r border-slate-200 px-3 py-2 font-mono text-[11px] text-slate-700 whitespace-nowrap bg-slate-50/50">
                            {sl.label || `${sl.start} - ${sl.end}`}
                          </td>
                          {activeDays.map((day) => {
                            const avail = isAvailable(day, sIdx);
                            const outOfWindow = sIdx < earliestSlot || sIdx > latestSlot || unavailDays.includes(day);
                            return (
                              <td
                                key={day}
                                className="border-b last:border-b-0 border-r last:border-r-0 border-slate-200 p-1 text-center"
                              >
                                <button
                                  type="button"
                                  disabled={outOfWindow && !unavailDays.includes(day)}
                                  onClick={() => toggleCell(day, sIdx)}
                                  className={`w-full py-1.5 rounded text-[11px] font-medium transition-colors cursor-pointer disabled:cursor-not-allowed ${
                                    avail
                                      ? 'bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100'
                                      : 'bg-red-50 text-red-700 border border-red-200 hover:bg-red-100'
                                  }`}
                                >
                                  {avail ? 'Free' : 'Off'}
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>

        <div className="px-6 py-4 border-t border-slate-200 bg-slate-50 flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={resetToDefault}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold text-slate-700 hover:text-slate-900 cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset to Default</span>
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:opacity-60 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" />
              <span>{saving ? 'Saving...' : 'Save Timing'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
