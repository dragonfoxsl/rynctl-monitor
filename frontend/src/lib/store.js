// Lightweight reactive store using Preact signals pattern
import { signal } from '@preact/signals';

export const user = signal(null);
export const page = signal('login');
export const jobs = signal([]);
export const stats = signal({});
export const runs = signal([]);
export const users = signal([]);
export const modal = signal(null);       // { type: 'job'|'user', data }
export const openLog = signal(null);      // run whose log is open
export const runJob = signal(null);        // { id, name } to limit Run History to one job
export const unsaved = signal(false);      // the job form has edits that are not saved
export const loginNotice = signal('');     // why the sign-in page is showing
export const confirmDialog = signal(null); // { title, message, confirmLabel, onConfirm }
export const jobSearch = signal('');

/** Run an action that closes the job form, asking first if edits would be lost. */
export function leaveForm(action) {
  if (!unsaved.value) { action(); return; }
  confirmDialog.value = {
    title: 'Discard unsaved changes?',
    message: 'This job has changes that have not been saved.',
    confirmLabel: 'Discard Changes',
    onConfirm: () => { unsaved.value = false; action(); },
  };
}

export function navigate(target) {
  if (target === page.value) return;
  leaveForm(() => {
    modal.value = null;
    page.value = target;
    window.location.hash = '#' + target;
  });
}

/** Return to the sign-in page. The address keeps the current page, so signing in goes back to it. */
export function endSession(notice = '') {
  user.value = null;
  page.value = 'login';
  loginNotice.value = notice;
  modal.value = null;
  confirmDialog.value = null;
  openLog.value = null;
  unsaved.value = false;
}

// Theme: 'light' | 'dark'
const stored = typeof localStorage !== 'undefined' ? localStorage.getItem('theme') : null;
const prefersDark = typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches;
export const theme = signal(stored || (prefersDark ? 'dark' : 'light'));

export function toggleTheme() {
  theme.value = theme.value === 'dark' ? 'light' : 'dark';
  localStorage.setItem('theme', theme.value);
  document.documentElement.classList.toggle('dark', theme.value === 'dark');
}

// Apply theme on load
if (typeof document !== 'undefined') {
  document.documentElement.classList.toggle('dark', theme.value === 'dark');
}

export function isAdmin() { return user.value && user.value.role === 'admin'; }
export function isReadonly() { return user.value && user.value.role === 'readonly'; }
