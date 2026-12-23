import { useEffect, useState } from 'preact/hooks';
import { api } from '../lib/api';
import { Icon } from '../lib/icons';
import { Button } from './Button';
import { Modal } from './Modal';

const noteStyle = { padding: 20, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13, fontFamily: 'var(--font-sans)' };

export function FileBrowser({ initialPath, host, port, sshKey, onSelect, onClose }) {
  const [path, setPath] = useState(initialPath);
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const browse = async (target) => {
    setLoading(true);
    setError('');
    try {
      const body = { path: target };
      if (host) Object.assign(body, { host, port: port || '22', key: sshKey || '' });
      const res = await api('POST', '/api/browse', body);
      if (res.ok === false) { setError(res.message); setEntries([]); }
      else { setEntries(res.entries || []); setPath(res.path || target); }
    } catch (e) { setError(e.message); }
    setLoading(false);
  };

  useEffect(() => { browse(path); }, []);

  return (
    <Modal title={host ? `Browse ${host}` : 'Browse Server Files'} icon={<Icon name="folder-open" />} onClose={onClose}
      maxWidth={520} zIndex={1100} bodyStyle={{ padding: 0 }}
      footer={<Button disabled={loading || !!error} onClick={() => onSelect(path)}>Select This Folder</Button>}>
      <div style={{
        padding: '10px 20px', background: 'var(--bg-tertiary)', fontFamily: 'var(--font-mono)',
        fontSize: 12, color: 'var(--accent-text)', overflowWrap: 'anywhere',
      }}>{path}</div>
      {error && (
        <div role="alert" style={{ padding: '12px 20px', color: 'var(--error-text)', fontSize: 13, fontFamily: 'var(--font-sans)' }}>
          {error}
          {path !== '/' && <> <Button variant="secondary" onClick={() => { setPath('/'); browse('/'); }} style={{ padding: '4px 10px', fontSize: 12 }}>Go to /</Button></>}
        </div>
      )}
      {loading && <div style={noteStyle}>Loading...</div>}
      {!loading && !error && entries.length === 0 && <div style={noteStyle}>Empty directory</div>}
      {!loading && entries.map(e => (
        <button key={e.path} type="button" class="list-row"
          aria-label={e.is_dir ? `Open folder ${e.name}` : `Select file ${e.name}`}
          onClick={() => (e.is_dir ? browse(e.path) : onSelect(e.path))}
          style={{ color: e.is_dir ? 'var(--accent-text)' : 'var(--text-secondary)' }}>
          <Icon name={e.is_dir ? 'folder' : 'file'} />
          <span style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{e.name}{e.is_dir && '/'}</span>
        </button>
      ))}
    </Modal>
  );
}
