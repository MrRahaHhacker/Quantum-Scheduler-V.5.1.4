import React, { useState } from 'react';
import { Lock, ArrowRight, AlertCircle } from 'lucide-react';
import { api, setSessionToken } from '../api';
import type { AuthStatus } from '../types';

interface AuthGateProps {
  status: AuthStatus;
  backendError: string | null;
  onRetry: () => void;
  onAuthenticated: () => void;
}

export const AuthGate: React.FC<AuthGateProps> = ({
  status,
  backendError,
  onRetry,
  onAuthenticated,
}) => {
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const isSetup = !status.configured;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 4) {
      setError('Password must be at least 4 characters.');
      return;
    }
    if (isSetup && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setSubmitting(true);
    try {
      const res = isSetup ? await api.authSetup(password) : await api.authLogin(password);
      setSessionToken(res.token);
      onAuthenticated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
      <div className="w-full max-w-md bg-white border border-slate-200 rounded-xl p-8">
        <div className="flex items-center gap-3 mb-6">
          <img
            src="/QuantumSchedule.png"
            alt="Quantum Scheduler"
            referrerPolicy="no-referrer"
            className="h-10 w-10 rounded-lg object-contain border border-slate-200 bg-white"
            onError={(e) => {
              (e.currentTarget as HTMLImageElement).style.display = 'none';
            }}
          />
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">Quantum Scheduler</h1>
            <p className="text-xs text-slate-500">College Timetable Management</p>
          </div>
        </div>

        {backendError ? (
          <div className="space-y-4">
            <div className="p-4 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-sm space-y-2">
              <div className="flex items-center gap-2 font-semibold">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>Python Backend Not Connected</span>
              </div>
              <p className="text-xs leading-relaxed text-amber-800">
                This frontend connects to the FastAPI + OR-Tools backend ({backendError}). Start the server locally with{' '}
                <code className="font-mono bg-amber-100 px-1 py-0.5 rounded">uvicorn backend.main:app --port 8000</code>{' '}
                or run <code className="font-mono bg-amber-100 px-1 py-0.5 rounded">docker compose up</code>.
              </p>
            </div>
            <button
              type="button"
              onClick={onRetry}
              className="w-full py-2.5 px-4 bg-indigo-600 text-white text-sm font-semibold rounded-lg hover:bg-indigo-700 transition-colors cursor-pointer"
            >
              Retry Connection
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                {isSetup ? 'Set Up Admin Password' : 'Admin Sign In'}
              </h2>
              <p className="text-sm text-slate-500 mt-1">
                {isSetup
                  ? 'First run detected. Choose an administrator password to protect schedules, settings, and exports.'
                  : 'Enter your administrator password to manage timetables and saved snapshots.'}
              </p>
            </div>

            <div>
              <label htmlFor="admin-password" className="block text-xs font-medium text-slate-700 mb-1.5">
                {isSetup ? 'New Admin Password' : 'Password'}
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  id="admin-password"
                  type="password"
                  autoComplete={isSetup ? 'new-password' : 'current-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                  className="w-full pl-9 pr-3 py-2.5 text-sm rounded-lg border border-slate-300 bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                  required
                />
              </div>
            </div>

            {isSetup && (
              <div>
                <label htmlFor="confirm-password" className="block text-xs font-medium text-slate-700 mb-1.5">
                  Confirm Password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    id="confirm-password"
                    type="password"
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter password"
                    className="w-full pl-9 pr-3 py-2.5 text-sm rounded-lg border border-slate-300 bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                    required
                  />
                </div>
              </div>
            )}

            {error && (
              <p className="text-xs font-medium text-red-600 flex items-center gap-1.5">
                <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                {error}
              </p>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full flex items-center justify-center gap-2 py-2.5 px-4 bg-indigo-600 text-white text-sm font-semibold rounded-lg hover:bg-indigo-700 disabled:opacity-60 transition-colors cursor-pointer"
            >
              <span>{submitting ? 'Please wait...' : isSetup ? 'Create Admin Account' : 'Sign In'}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
