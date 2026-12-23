import { useEffect, useState } from 'preact/hooks';
import { api } from './lib/api';
import { user, page, unsaved, isAdmin, isReadonly, navigate } from './lib/store';
import { Sidebar } from './components/Sidebar';
import { ToastContainer } from './components/Toast';
import { ConfirmDialog } from './components/ConfirmDialog';
import { Login } from './pages/Login';
import { Dashboard } from './pages/Dashboard';
import { Jobs } from './pages/Jobs';
import { Runs } from './pages/Runs';
import { Flags } from './pages/Flags';
import { Crontab } from './pages/Crontab';
import { Users } from './pages/Users';
import { Settings } from './pages/Settings';
import { CreateJob } from './pages/CreateJob';

const hashPage = () => window.location.hash.replace('#', '') || 'dashboard';

const PAGES = {
  dashboard: { title: 'Dashboard', view: Dashboard },
  jobs: { title: 'Jobs', view: Jobs },
  'create-job': { title: 'Create Job', view: CreateJob, allowed: () => !isReadonly() },
  runs: { title: 'Run History', view: Runs },
  flags: { title: 'Flags Reference', view: Flags },
  crontab: { title: 'Crontab', view: Crontab, allowed: () => !isReadonly() },
  users: { title: 'Users', view: Users, allowed: isAdmin },
  settings: { title: 'Settings', view: Settings, allowed: isAdmin },
};

export function App() {
  const [checked, setChecked] = useState(false);

  // Check session on mount
  useEffect(() => {
    api('GET', '/api/auth/me')
      .then(me => {
        user.value = me;
        page.value = hashPage();
      })
      .catch(() => {}) // Not signed in
      .finally(() => setChecked(true));
  }, []);

  useEffect(() => {
    // Back, Forward, or an edited address
    const onHash = () => {
      const target = hashPage();
      if (!user.value || target === page.value) return;
      if (unsaved.value) window.history.replaceState(null, '', '#' + page.value);
      navigate(target);
    };
    const onUnload = (e) => { if (unsaved.value) e.preventDefault(); };
    window.addEventListener('hashchange', onHash);
    window.addEventListener('beforeunload', onUnload);
    return () => {
      window.removeEventListener('hashchange', onHash);
      window.removeEventListener('beforeunload', onUnload);
    };
  }, []);

  const signedIn = !!user.value;
  const wanted = PAGES[page.value];
  const current = wanted && (!wanted.allowed || wanted.allowed()) ? wanted : PAGES.dashboard;
  const title = signedIn ? current.title : 'Sign In';

  useEffect(() => { document.title = `${title} · Rynctl Monitor`; }, [title]);

  if (!checked) return null; // Avoids a flash of the sign-in page on reload
  if (!signedIn) return <Login />;

  const Page = current.view;
  return (
    <>
      <Sidebar />
      <main class="app-main">
        <Page key={page.value} />
      </main>
      <ToastContainer />
      <ConfirmDialog />
    </>
  );
}
