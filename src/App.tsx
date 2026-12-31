import React, { useCallback, useEffect, useState } from 'react';
import {
  LayoutDashboard,
  Table2,
  SlidersHorizontal,
  PlayCircle,
  CalendarRange,
  History,
  LogOut,
  Menu,
  X,
} from 'lucide-react';
import { api, setSessionToken } from './api';
import type { AuthStatus, NavSection, PrecheckResult, VersionSummary } from './types';
import { AuthGate } from './components/AuthGate';
import { OverviewView } from './components/OverviewView';
import { DataTablesView } from './components/DataTablesView';
import { SettingsView } from './components/SettingsView';
import { GeneratorView } from './components/GeneratorView';
import { TimetablePreviewView } from './components/TimetablePreviewView';
import { VersionsView } from './components/VersionsView';

const NAV_ITEMS: { id: NavSection; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'data', label: 'Data Tables', icon: Table2 },
  { id: 'settings', label: 'Settings', icon: SlidersHorizontal },
  { id: 'generator', label: 'Generator', icon: PlayCircle },
  { id: 'timetables', label: 'Timetables', icon: CalendarRange },
  { id: 'versions', label: 'Versions', icon: History },
];

const SECTION_TITLES: Record<NavSection, string> = {
  overview: 'Overview',
  data: 'Data Tables',
  settings: 'Settings',
  generator: 'Generator',
  timetables: 'Timetables',
  versions: 'Versions',
};

export default function App() {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [section, setSection] = useState<NavSection>('overview');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [precheck, setPrecheck] = useState<PrecheckResult | null>(null);
  const [versions, setVersions] = useState<VersionSummary[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<number | null>(null);
  const [loadingWorkspace, setLoadingWorkspace] = useState(false);

  const [toast, setToast] = useState<{ msg: string; tone: 'info' | 'success' | 'error' } | null>(null);

  const notify = useCallback((msg: string, tone: 'info' | 'success' | 'error' = 'info') => {
    setToast({ msg, tone });
    window.setTimeout(() => {
      setToast((prev) => (prev?.msg === msg ? null : prev));
    }, 4000);
  }, []);

  const checkAuth = useCallback(async () => {
    setBackendError(null);
    try {
      const status = await api.authStatus();
      setAuth(status);
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : 'Server unreachable');
      setAuth({ auth_enabled: true, configured: true, env_managed: false, authenticated: false, username: null });
    }
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    setLoadingWorkspace(true);
    try {
      const [pc, vers] = await Promise.all([api.getPrecheck(), api.listVersions()]);
      setPrecheck(pc);
      setVersions(vers);
      setSelectedVersionId((prev) => (prev && vers.some((v) => v.id === prev) ? prev : vers[0]?.id ?? null));
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to refresh workspace.', 'error');
    } finally {
      setLoadingWorkspace(false);
    }
  }, [notify]);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (auth?.authenticated) {
      loadWorkspaceData();
    }
  }, [auth?.authenticated, loadWorkspaceData]);

  const handleAuthenticated = async () => {
    const status = await api.authStatus();
    setAuth(status);
  };

  const handleLogout = async () => {
    try {
      await api.authLogout();
    } catch {
      // ignore logout network errors
    }
    setSessionToken(null);
    setPrecheck(null);
    setVersions([]);
    setSelectedVersionId(null);
    checkAuth();
  };

  const navigate = (next: NavSection) => {
    setSection(next);
    setMobileMenuOpen(false);
  };

  const openVersion = (id: number) => {
    setSelectedVersionId(id);
    navigate('timetables');
  };

  if (!auth) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center">
        <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!auth.authenticated) {
    return (
      <AuthGate
        status={auth}
        backendError={backendError}
        onRetry={checkAuth}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:flex-col lg:w-60 bg-white border-r border-slate-200 shrink-0">
        <div className="h-16 px-5 border-b border-slate-200 flex items-center gap-2.5">
          <img
            src="/QuantumSchedule.png"
            alt="Quantum Scheduler"
            referrerPolicy="no-referrer"
            className="w-7 h-7 rounded object-contain shrink-0"
            onError={(e) => {
              (e.currentTarget as HTMLImageElement).style.display = 'none';
            }}
          />
          <span className="text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0">
            Quantum Scheduler
          </span>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => navigate(id)}
              className={`w-full flex items-center gap-2.5 px-3 py-2 text-sm font-medium rounded-lg transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                section === id
                  ? 'bg-indigo-50 text-indigo-700 font-semibold'
                  : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
              }`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        {auth.auth_enabled && (
          <div className="p-3 border-t border-slate-200">
            <button
              type="button"
              onClick={handleLogout}
              className="w-full flex items-center gap-2.5 px-3 py-2 text-sm font-medium text-slate-600 hover:text-red-700 hover:bg-red-50 rounded-lg transition-colors cursor-pointer"
            >
              <LogOut className="w-4 h-4 shrink-0" />
              <span>Sign Out</span>
            </button>
          </div>
        )}
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="w-64 bg-white border-r border-slate-200 flex flex-col">
            <div className="h-16 px-5 border-b border-slate-200 flex items-center justify-between">
              <span className="text-base font-bold text-slate-900 whitespace-nowrap">Quantum Scheduler</span>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                className="p-1 text-slate-500"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <nav className="flex-1 p-3 space-y-1">
              {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => navigate(id)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 text-sm font-medium rounded-lg ${
                    section === id ? 'bg-indigo-50 text-indigo-700 font-semibold' : 'text-slate-600'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  <span>{label}</span>
                </button>
              ))}
            </nav>
            {auth.auth_enabled && (
              <div className="p-3 border-t border-slate-200">
                <button
                  type="button"
                  onClick={handleLogout}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-sm font-medium text-slate-600"
                >
                  <LogOut className="w-4 h-4" />
                  <span>Sign Out</span>
                </button>
              </div>
            )}
          </div>
          <div className="flex-1 bg-slate-900/40" onClick={() => setMobileMenuOpen(false)} />
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 bg-white border-b border-slate-200 px-4 lg:px-8 flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open menu"
              className="lg:hidden p-2 -ml-2 text-slate-600 hover:text-slate-900"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="text-sm text-slate-500 truncate">
              <span>Workspace</span>
              <span className="mx-2 text-slate-300">/</span>
              <span className="font-semibold text-slate-900">{SECTION_TITLES[section]}</span>
            </div>
          </div>

          <button
            type="button"
            onClick={() => navigate('generator')}
            className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
          >
            Generate Schedule
          </button>
        </header>

        <main className="flex-1 p-4 lg:p-8 max-w-7xl w-full mx-auto">
          {section === 'overview' && (
            <OverviewView
              precheck={precheck}
              versions={versions}
              loading={loadingWorkspace}
              onNavigate={navigate}
              onOpenVersion={openVersion}
            />
          )}
          {section === 'data' && <DataTablesView onDataChanged={loadWorkspaceData} notify={notify} />}
          {section === 'settings' && <SettingsView onSaved={loadWorkspaceData} notify={notify} />}
          {section === 'generator' && (
            <GeneratorView
              precheck={precheck}
              onVersionCreated={async (versionId) => {
                await loadWorkspaceData();
                openVersion(versionId);
              }}
              notify={notify}
            />
          )}
          {section === 'timetables' && (
            <TimetablePreviewView
              versions={versions}
              selectedVersionId={selectedVersionId}
              onSelectVersion={setSelectedVersionId}
              notify={notify}
            />
          )}
          {section === 'versions' && (
            <VersionsView
              versions={versions}
              onRefresh={loadWorkspaceData}
              onOpenVersion={openVersion}
              onSettingsRestored={loadWorkspaceData}
              notify={notify}
            />
          )}
        </main>
      </div>

      {/* Toast Notification */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 px-4 py-3 rounded-lg border text-sm font-medium shadow-lg max-w-sm ${
            toast.tone === 'success'
              ? 'bg-emerald-900 text-white border-emerald-800'
              : toast.tone === 'error'
                ? 'bg-red-900 text-white border-red-800'
                : 'bg-slate-900 text-white border-slate-800'
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
