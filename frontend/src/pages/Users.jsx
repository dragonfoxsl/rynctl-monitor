import { useEffect } from 'preact/hooks';
import { api } from '../lib/api';
import { timeAgo } from '../lib/utils';
import { users, modal, confirmDialog, user as me } from '../lib/store';
import { Icon } from '../lib/icons';
import { Button, PageHeader } from '../components/Button';
import { UserModal } from '../components/UserModal';
import { showToast } from '../components/Toast';

export function Users() {
  const loadUsers = () => api('GET', '/api/users').then(u => { users.value = u || []; }).catch(e => showToast(e.message, 'error'));

  useEffect(() => { loadUsers(); }, []);

  const deleteUser = ({ id, username }) => {
    confirmDialog.value = {
      title: `Delete ${username}?`,
      message: 'They will be signed out and lose access. Jobs they created are kept. This cannot be undone.',
      confirmLabel: 'Delete User',
      onConfirm: async () => {
        try { await api('DELETE', `/api/users/${id}`); showToast('User deleted'); loadUsers(); }
        catch (err) { showToast(err.message, 'error'); }
      },
    };
  };

  const roleBadge = {
    admin: { bg: 'var(--accent-light)', color: 'var(--accent-text)', border: 'var(--accent-border)' },
    rsync: { bg: 'var(--success-light)', color: 'var(--success-text)', border: 'var(--success-border)' },
    readonly: { bg: 'var(--bg-tertiary)', color: 'var(--text-muted)', border: 'var(--border-primary)' },
  };

  const avatarColors = ['#2563EB', '#7C3AED', '#15803D', '#B45309', '#DC2626', '#0E7490'];

  return (
    <>
      <PageHeader title="User Management" subtitle="Manage who can sign in and what they can do.">
        <Button onClick={() => { modal.value = { type: 'user', data: null }; }}><Icon name="plus" size={14} /> Add New User</Button>
      </PageHeader>

      <div class="table-card">
        <table class="data-table">
          <thead><tr>{['User Profile', 'Role', 'Last Activity', 'Actions'].map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {(users.value || []).map((u, i) => {
              const rb = roleBadge[u.role] || roleBadge.readonly;
              const color = avatarColors[i % avatarColors.length];
              return (
                <tr key={u.id}>
                  <td class="cell-title">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                      <div style={{
                        width: 36, height: 36, borderRadius: '50%', background: color,
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                        color: '#fff', fontFamily: 'var(--font-sans)', fontWeight: 700, fontSize: 14,
                      }}>{u.username.charAt(0).toUpperCase()}</div>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 500, color: 'var(--text-primary)', fontFamily: 'var(--font-sans)' }}>{u.username}</div>
                        <div style={{ fontSize: 12, color: 'var(--text-muted)', fontFamily: 'var(--font-sans)' }}>
                          Created {timeAgo(u.created_at)}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td data-label="Role">
                    <span style={{
                      display: 'inline-block', padding: '3px 12px', borderRadius: 'var(--radius-full)',
                      fontSize: 12, fontFamily: 'var(--font-sans)', fontWeight: 500,
                      background: rb.bg, color: rb.color, border: `1px solid ${rb.border}`,
                      textTransform: 'capitalize',
                    }}>{u.role}</span>
                  </td>
                  <td data-label="Last Activity">
                    {timeAgo(u.last_login) || '—'}
                  </td>
                  <td data-label="Actions">
                    <div class="cell-actions">
                      <button onClick={() => { modal.value = { type: 'user', data: u }; }} title="Edit" aria-label={`Edit user ${u.username}`} style={{
                        padding: '6px 8px', background: 'none', border: '1px solid var(--border-input)',
                        borderRadius: 'var(--radius-sm)', color: 'var(--text-secondary)', cursor: 'pointer',
                      }}><Icon name="edit" size={14} /></button>
                      {u.id !== me.value.id && <button onClick={() => deleteUser(u)} title="Delete" aria-label={`Delete user ${u.username}`} style={{
                        padding: '6px 8px', background: 'none', border: '1px solid var(--error-border)',
                        borderRadius: 'var(--radius-sm)', color: 'var(--error-text)', cursor: 'pointer',
                      }}><Icon name="delete" size={14} /></button>}
                    </div>
                  </td>
                </tr>
              );
            })}
            {(!users.value || users.value.length === 0) && (
              <tr><td colSpan="4" class="cell-empty">
                No users
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      {modal.value?.type === 'user' && <UserModal user={modal.value.data} onSaved={loadUsers} />}
    </>
  );
}
