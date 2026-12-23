import { useEffect, useState } from 'preact/hooks';
import { Icon } from '../lib/icons';
import { user, page, isAdmin, isReadonly, navigate, leaveForm, endSession, theme, toggleTheme } from '../lib/store';
import { api, clearCsrfToken } from '../lib/api';

function Brand({ size }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
      <div style={{
        width: size, height: size, borderRadius: 'var(--radius-md)',
        background: 'var(--accent)', display: 'flex', alignItems: 'center',
        justifyContent: 'center', color: '#fff', fontWeight: 700, fontSize: 16,
        fontFamily: 'var(--font-mono)',
      }}>R</div>
      <div style={{ fontFamily: 'var(--font-sans)', fontWeight: 700, fontSize: 16, color: 'var(--text-primary)' }}>
        Rynctl Monitor
      </div>
    </div>
  );
}

export function Sidebar() {
  // Only matters on narrow screens, where the menu slides in over the page.
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const navItems = [
    { id: 'dashboard', label: 'Dashboard', icon: 'dashboard' },
    ...(isReadonly() ? [] : [{ id: 'create-job', label: 'Create Job', icon: 'plus' }]),
    { id: 'jobs', label: 'Jobs', icon: 'jobs' },
    { id: 'runs', label: 'Run History', icon: 'history' },
    ...(isReadonly() ? [] : [{ id: 'crontab', label: 'Crontab', icon: 'terminal' }]),
    { id: 'flags', label: 'Flags Reference', icon: 'list' },
  ];
  if (isAdmin()) {
    navItems.push({ id: 'settings', label: 'Settings', icon: 'settings' });
    navItems.push({ id: 'users', label: 'Users', icon: 'users' });
  }

  const u = user.value;
  const initial = u ? u.username.charAt(0).toUpperCase() : '?';
  const isDark = theme.value === 'dark';

  const handleLogout = () => leaveForm(async () => {
    try { await api('POST', '/api/auth/logout'); } catch (_) {}
    clearCsrfToken();
    endSession();
    window.location.hash = '';
  });

  return (
    <>
    <header class="topbar">
      <button type="button" class="icon-button" onClick={() => setOpen(true)} aria-label="Open menu" aria-expanded={open} style={{
        background: 'none', border: 'none', color: 'var(--text-primary)', cursor: 'pointer',
      }}><Icon name="menu" size={22} /></button>
      <Brand size={30} />
    </header>
    {open && <div class="sidebar-backdrop" onClick={() => setOpen(false)} />}
    <aside class={`sidebar ${open ? 'open' : ''}`}>
      <div style={{ padding: '24px 20px 20px' }}><Brand size={36} /></div>

      {/* Navigation */}
      <nav style={{ flex: 1, padding: '0 12px' }}>
        {navItems.map(item => {
          const active = page.value === item.id;
          return (
            <a key={item.id} href={`#${item.id}`} onClick={(e) => { e.preventDefault(); setOpen(false); navigate(item.id); }} aria-current={active ? 'page' : undefined} style={{
              display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px',
              cursor: 'pointer', textDecoration: 'none', borderRadius: 'var(--radius-md)',
              fontFamily: 'var(--font-sans)', fontSize: 14, transition: 'all .15s',
              marginBottom: 2,
              background: active ? 'var(--accent-light)' : 'transparent',
              color: active ? 'var(--accent-text)' : 'var(--text-secondary)',
              fontWeight: active ? 600 : 400,
            }}
            onMouseEnter={e => { if (!active) e.currentTarget.style.background = 'var(--bg-hover)'; }}
            onMouseLeave={e => { if (!active) e.currentTarget.style.background = 'transparent'; }}
            >
              <Icon name={item.icon} size={18} /> {item.label}
            </a>
          );
        })}
      </nav>

      {/* Theme toggle */}
      <div style={{ padding: '12px 20px', borderTop: '1px solid var(--border-primary)' }}>
        <button onClick={toggleTheme} style={{
          display: 'flex', alignItems: 'center', gap: 8, width: '100%',
          padding: '8px 0', background: 'none', border: 'none',
          color: 'var(--text-secondary)', fontFamily: 'var(--font-sans)',
          fontSize: 13, cursor: 'pointer', textAlign: 'left',
        }}>
          <Icon name={isDark ? 'sun' : 'moon'} size={16} />
          {isDark ? 'Light Mode' : 'Dark Mode'}
        </button>
      </div>

      {/* User section */}
      <div style={{
        padding: '16px 20px', borderTop: '1px solid var(--border-primary)',
        display: 'flex', alignItems: 'center', gap: 12,
      }}>
        <div style={{
          width: 36, height: 36, borderRadius: '50%', background: 'var(--accent)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: '#fff', fontFamily: 'var(--font-sans)', fontWeight: 700, fontSize: 14,
        }}>{initial}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 14, fontWeight: 500, color: 'var(--text-primary)', fontFamily: 'var(--font-sans)' }}>{u?.username}</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', fontFamily: 'var(--font-sans)', textTransform: 'capitalize' }}>{u?.role}</div>
        </div>
        <button onClick={handleLogout} title="Logout" aria-label="Log out" style={{
          background: 'none', border: 'none', color: 'var(--text-muted)',
          cursor: 'pointer', padding: 4,
        }}>
          <Icon name="logout" />
        </button>
      </div>
    </aside>
    </>
  );
}
