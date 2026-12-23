import { modal } from '../lib/store';
import { api } from '../lib/api';
import { showToast } from './Toast';
import { Button } from './Button';
import { Modal } from './Modal';

export function UserModal({ user: editUser, onSaved }) {
  const isEdit = !!editUser;
  const title = isEdit ? 'Edit User' : 'Add User';

  const close = () => { modal.value = null; };

  const save = async () => {
    const payload = {
      username: document.getElementById('uf-username')?.value,
      role: document.getElementById('uf-role')?.value,
    };
    const pw = document.getElementById('uf-password')?.value;
    if (pw) payload.password = pw;

    try {
      if (isEdit) {
        await api('PUT', `/api/users/${editUser.id}`, payload);
        showToast('User updated');
      } else {
        await api('POST', '/api/users', payload);
        showToast('User created');
      }
      modal.value = null;
      onSaved();
    } catch (err) { showToast(err.message, 'error'); }
  };

  const labelStyle = {
    display: 'block', fontFamily: 'var(--font-sans)', fontSize: 13,
    fontWeight: 500, color: 'var(--text-secondary)', marginBottom: 6,
  };

  const inputStyle = {
    width: '100%', padding: '10px 14px', background: 'var(--bg-input)',
    border: '1px solid var(--border-input)', borderRadius: 'var(--radius-md)',
    color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', fontSize: 14,
    outline: 'none', boxSizing: 'border-box',
  };

  const footer = (
    <>
      <Button variant="secondary" onClick={close}>Cancel</Button>
      <Button onClick={save}>{isEdit ? 'Save' : 'Create User'}</Button>
    </>
  );

  return (
    <Modal title={title} onClose={close} footer={footer}>
      <div style={{ marginBottom: 16 }}>
        <label style={labelStyle} for="uf-username">Username</label>
        <input id="uf-username" data-autofocus type="text" autocomplete="off" value={editUser?.username || ''} style={inputStyle} />
      </div>
      <div style={{ marginBottom: 16 }}>
        <label style={labelStyle} for="uf-password">Password{isEdit ? ' (leave blank to keep)' : ''}</label>
        <input id="uf-password" type="password" autocomplete="new-password" aria-describedby="uf-password-hint" style={inputStyle} />
        <div id="uf-password-hint" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4, fontFamily: 'var(--font-sans)' }}>
          At least 8 characters with upper and lower case letters and a number.{isEdit && ' Changing it signs this user out everywhere.'}
        </div>
      </div>
      <div>
        <label style={labelStyle} for="uf-role">Role</label>
        <select id="uf-role" style={inputStyle}>
          <option value="admin" selected={editUser?.role === 'admin'}>Admin</option>
          <option value="rsync" selected={editUser?.role === 'rsync'}>Rsync</option>
          <option value="readonly" selected={editUser?.role === 'readonly'}>Read Only</option>
        </select>
      </div>
    </Modal>
  );
}
