import { useEffect, useState } from 'preact/hooks';
import { api } from '../lib/api';
import { navigate } from '../lib/store';
import { Icon } from '../lib/icons';
import { Button, PageHeader } from '../components/Button';
import { showToast } from '../components/Toast';

export function Crontab() {
  const [scan, setScan] = useState(null);
  const [imported, setImported] = useState([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api('GET', '/api/crontab').then(setScan).catch(e => showToast(e.message, 'error'));
  }, []);

  const importEntry = async (entry) => {
    setBusy(true);
    try {
      await api('POST', '/api/crontab/import', { entry });
      setImported([...imported, entry]);
      showToast('Job created');
    } catch (e) { showToast(e.message, 'error'); }
    setBusy(false);
  };

  return (
    <>
      <PageHeader title="System Crontab" subtitle="rsync lines in the crontab of the user this app runs as." />
      {imported.length > 0 && (
        <div role="status" style={{
          display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 16, padding: '12px 16px',
          background: 'var(--warning-light)', color: 'var(--warning-text)', border: '1px solid var(--warning-border)',
          borderRadius: 'var(--radius-md)', fontFamily: 'var(--font-sans)', fontSize: 13,
        }}>
          <span style={{ flex: '1 1 240px' }}>Imported jobs are scheduled here now. Remove their lines from the crontab, or they will run twice.</span>
          <Button variant="secondary" onClick={() => navigate('jobs')}>View Jobs</Button>
        </div>
      )}
      <div class="table-card">
        {(!scan || scan.entries.length === 0) && (
          <div style={{ padding: 32, textAlign: 'center', color: 'var(--text-muted)', fontFamily: 'var(--font-sans)', fontSize: 14, lineHeight: 1.6 }}>
            {!scan ? 'Loading...' : (
              <>
                No rsync lines found{scan.error && ` (${scan.error})`}.
                <br />
                In Docker, the app sees only the container's own crontab, not the one on the host.
              </>
            )}
          </div>
        )}
        {scan?.entries.map((entry, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12, padding: '12px 16px', borderBottom: '1px solid var(--border-primary)' }}>
            <code style={{
              flex: '1 1 260px', minWidth: 0, padding: '12px 16px', background: 'var(--bg-code)', borderRadius: 'var(--radius-md)',
              fontFamily: 'var(--font-mono)', fontSize: 13, color: '#34D399', overflowWrap: 'anywhere',
            }}>{entry}</code>
            <Button variant="secondary" disabled={busy || imported.includes(entry)} onClick={() => importEntry(entry)}>
              {imported.includes(entry) ? 'Imported' : <><Icon name="upload" size={14} /> Import as Job</>}
            </Button>
          </div>
        ))}
      </div>
    </>
  );
}
