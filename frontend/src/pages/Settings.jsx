import { useState, useEffect } from 'preact/hooks';
import { Icon } from '../lib/icons';
import { api, fetchHealth, send } from '../lib/api';
import { Button, PageHeader } from '../components/Button';
import { showToast } from '../components/Toast';
import { confirmDialog, user } from '../lib/store';
import { formatDateTime, timeAgo } from '../lib/utils';

const sectionStyle = {
  background: 'var(--bg-secondary)', borderRadius: 'var(--radius-lg)',
  border: '1px solid var(--border-primary)', padding: 24, marginBottom: 20,
  boxShadow: 'var(--shadow-sm)',
};

const labelStyle = {
  display: 'block', fontFamily: 'var(--font-sans)', fontSize: 13,
  fontWeight: 500, color: 'var(--text-secondary)', marginBottom: 6,
};

const inputStyle = {
  width: '100%', padding: '10px 14px', background: 'var(--bg-input)',
  border: '1px solid var(--border-input)', borderRadius: 'var(--radius-md)',
  color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', fontSize: 14,
  boxSizing: 'border-box',
};

const noteStyle = { fontFamily: 'var(--font-sans)', fontSize: 13, lineHeight: 1.6, color: 'var(--text-muted)', margin: '0 0 16px' };

const EVENT_LABELS = { failure: 'Failures and warnings', success: 'Successful runs', all: 'Everything' };

/** Offer a blob as a file download. */
function download(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  URL.revokeObjectURL(url);
}

/** Ask for one file, then hand it to `onFile`. */
function pickFile(accept, onFile) {
  const input = document.createElement('input');
  input.type = 'file'; input.accept = accept;
  input.onchange = () => { if (input.files[0]) onFile(input.files[0]); };
  input.click();
}

function SectionHeader({ icon, title, iconBg, iconColor }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 20 }}>
      <div style={{
        width: 32, height: 32, borderRadius: 'var(--radius-md)',
        background: iconBg || 'var(--accent-light)', display: 'flex', alignItems: 'center',
        justifyContent: 'center', color: iconColor || 'var(--accent-text)',
      }}>
        <Icon name={icon} size={16} />
      </div>
      <h2 style={{ margin: 0, fontFamily: 'var(--font-sans)', fontSize: 15, fontWeight: 600, color: 'var(--text-primary)' }}>{title}</h2>
    </div>
  );
}

function SshTest() {
  const [host, setHost] = useState('');
  const [port, setPort] = useState('22');
  const [key, setKey] = useState('');
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState(null);

  const test = async () => {
    if (!host.trim()) { showToast('Host is required', 'error'); return; }
    setTesting(true); setResult(null);
    try {
      const r = await api('POST', '/api/ssh/test', { host, port, key });
      setResult(r);
    } catch (err) { setResult({ ok: false, message: err.message }); }
    setTesting(false);
  };

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="terminal" title="SSH Connection Test" />
      <div class="fields-ssh">
        <div>
          <label for="ssh-host" style={labelStyle}>Host (user@hostname)</label>
          <input id="ssh-host" type="text" value={host} onInput={e => setHost(e.target.value)} placeholder="user@192.168.1.100" style={inputStyle} />
        </div>
        <div>
          <label for="ssh-port" style={labelStyle}>Port</label>
          <input id="ssh-port" type="text" value={port} onInput={e => setPort(e.target.value)} placeholder="22" style={inputStyle} />
        </div>
        <div>
          <label for="ssh-key" style={labelStyle}>SSH Key Path</label>
          <input id="ssh-key" type="text" value={key} onInput={e => setKey(e.target.value)} placeholder="~/.ssh/id_rsa" style={inputStyle} />
        </div>
      </div>
      <Button onClick={test} disabled={testing}>{testing ? 'Testing...' : 'Test Connection'}</Button>
      {result && (
        <div role="status" style={{
          marginTop: 12, padding: '10px 14px', borderRadius: 'var(--radius-md)',
          fontFamily: 'var(--font-sans)', fontSize: 13, display: 'flex', alignItems: 'center', gap: 8,
          background: result.ok ? 'var(--success-light)' : 'var(--error-light)',
          color: result.ok ? 'var(--success-text)' : 'var(--error-text)',
          border: `1px solid ${result.ok ? 'var(--success-border)' : 'var(--error-border)'}`,
        }}>
          <Icon name={result.ok ? 'check' : 'alert'} size={16} />
          <span style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{result.message}</span>
        </div>
      )}
    </div>
  );
}

function ImportExport() {
  const exportJobs = async () => {
    try {
      const data = await api('GET', '/api/jobs/export');
      download(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }), 'rynctl_jobs_export.json');
      showToast('Jobs exported');
    } catch (err) { showToast(err.message, 'error'); }
  };

  const importJobs = () => pickFile('.json', async (file) => {
    let data;
    try { data = JSON.parse(await file.text()); }
    catch { showToast(`${file.name} is not a JSON file`, 'error'); return; }
    try {
      const r = await api('POST', '/api/jobs/import', data);
      showToast(`Imported ${r.created} jobs, skipped ${r.skipped}`);
    } catch (err) { showToast(err.message, 'error'); }
  });

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="database" title="Import / Export Jobs" />
      <p style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-muted)', margin: '0 0 16px' }}>
        Export all job configurations as JSON, or import from a previous export.
      </p>
      <div class="page-actions">
        <Button onClick={exportJobs}>
          <Icon name="download" size={14} /> Export Jobs
        </Button>
        <Button variant="secondary" onClick={importJobs}>
          <Icon name="upload" size={14} /> Import Jobs
        </Button>
      </div>
    </div>
  );
}

function Alerts() {
  const [channels, setChannels] = useState(null);
  const [testing, setTesting] = useState(false);
  const [results, setResults] = useState({});

  useEffect(() => {
    api('GET', '/api/notifications').then(setChannels).catch(e => showToast(e.message, 'error'));
  }, []);

  const test = async () => {
    setTesting(true); setResults({});
    try {
      const sent = await api('POST', '/api/notifications/test');
      setResults(Object.fromEntries(sent.map(r => [r.channel, r])));
    } catch (err) { showToast(err.message, 'error'); }
    setTesting(false);
  };

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="bell" title="Alerts" />
      {channels?.length === 0 && (
        <p style={{ ...noteStyle, margin: 0 }}>
          No alert channels are set up, so nobody is told when a job fails. Add Slack, Discord, Telegram, email, or a
          webhook in the app's environment settings, then restart it.
        </p>
      )}
      {channels?.length > 0 && (
        <>
          <ul aria-live="polite" style={{ listStyle: 'none', margin: '0 0 16px', padding: 0, fontFamily: 'var(--font-sans)', fontSize: 14 }}>
            {channels.map(({ channel, events }) => (
              <li key={channel} style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 12px', padding: '10px 0', borderBottom: '1px solid var(--border-primary)' }}>
                <span style={{ fontWeight: 500, color: 'var(--text-primary)', minWidth: 90 }}>{channel}</span>
                <span style={{ color: 'var(--text-muted)' }}>{EVENT_LABELS[events] || events}</span>
                {results[channel] && (
                  <span style={{ color: results[channel].ok ? 'var(--success-text)' : 'var(--error-text)' }}>
                    {results[channel].ok ? 'Test sent' : results[channel].error}
                  </span>
                )}
              </li>
            ))}
          </ul>
          <Button onClick={test} disabled={testing}>{testing ? 'Sending...' : 'Send Test Alert'}</Button>
        </>
      )}
    </div>
  );
}

function BackupRestore() {
  const [auto, setAuto] = useState(null);

  useEffect(() => {
    api('GET', '/api/backup/auto').then(setAuto).catch(e => showToast(e.message, 'error'));
  }, []);

  const downloadBackup = async () => {
    try {
      const res = await send('GET', '/api/backup/download');
      download(await res.blob(), `rynctl_backup_${new Date().toISOString().slice(0, 10)}.db`);
      showToast('Backup downloaded');
    } catch (err) { showToast(err.message, 'error'); }
  };

  const restore = async (file) => {
    const body = new FormData();
    body.append('file', file);
    try {
      const res = await send('POST', '/api/backup/restore', { body });
      showToast((await res.json()).message);
    } catch (err) { showToast(err.message, 'error'); }
  };

  // Pick the file first, so the question can name it.
  const restoreBackup = () => pickFile('.db', (file) => {
    confirmDialog.value = {
      title: `Restore ${file.name}?`,
      message: 'This replaces every job, user and run with the contents of the backup. A safety copy of the current database is saved in the data folder first.',
      confirmLabel: 'Replace Database',
      onConfirm: () => restore(file),
    };
  });

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="database" title="Database Backup & Restore" />
      <p style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-muted)', margin: '0 0 16px' }}>
        Download a snapshot of the SQLite database or restore from a previous backup.
      </p>
      {auto && (
        <p style={noteStyle}>
          {auto.keep === 0 ? 'Automatic backups are off.' : (
            <>
              Automatic backup: daily, keeping {auto.keep} in <code style={{ fontFamily: 'var(--font-mono)', fontSize: 12, overflowWrap: 'anywhere' }}>{auto.directory}</code>.{' '}
              {auto.latest
                ? <span title={formatDateTime(auto.latest, user.value.timezone)}>Last one {timeAgo(auto.latest)}.</span>
                : 'None made yet.'}
            </>
          )}
        </p>
      )}
      <div class="page-actions">
        <Button onClick={downloadBackup}>
          <Icon name="download" size={14} /> Download Backup
        </Button>
        <Button variant="secondary" onClick={restoreBackup} style={{ color: 'var(--error-text)', borderColor: 'var(--error-border)' }}>
          <Icon name="upload" size={14} /> Restore Backup
        </Button>
      </div>
    </div>
  );
}

const CHECK_LABELS = { db: 'Database', scheduler: 'Scheduler', workers: 'Job runner' };

function HealthCheck() {
  const [health, setHealth] = useState(null);

  const check = async () => setHealth(await fetchHealth());

  useEffect(() => { check(); }, []);

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="shield" title="System Health" />
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 16 }}>
        <Button onClick={check}>
          <Icon name="refresh" size={14} /> Refresh
        </Button>
        {health && (
          <span style={{
            padding: '4px 14px', borderRadius: 'var(--radius-full)', fontSize: 13,
            fontWeight: 600, fontFamily: 'var(--font-sans)',
            background: health.status === 'healthy' ? 'var(--success-light)' : 'var(--warning-light)',
            color: health.status === 'healthy' ? 'var(--success-text)' : 'var(--warning-text)',
            border: `1px solid ${health.status === 'healthy' ? 'var(--success-border)' : 'var(--warning-border)'}`,
          }}>
            {health.status === 'healthy' ? 'Healthy' : health.status === 'unreachable' ? 'Unreachable' : 'Degraded'}
          </span>
        )}
      </div>
      {health?.checks && (
        <div class="fields-3">
          {Object.entries(health.checks).map(([k, v]) => (
            <div key={k} style={{
              padding: '12px 16px', borderRadius: 'var(--radius-md)',
              background: 'var(--bg-tertiary)', border: '1px solid var(--border-secondary)',
            }}>
              <div style={{ fontFamily: 'var(--font-sans)', fontSize: 12, color: 'var(--text-muted)', marginBottom: 4, fontWeight: 500 }}>{CHECK_LABELS[k] || k}</div>
              <div style={{
                fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 600,
                color: v ? 'var(--success-text)' : 'var(--error-text)',
              }}>{v ? 'OK' : 'Not working'}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function AuditLog() {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api('GET', '/api/audit').then(data => setLogs(data || [])).catch(e => showToast(e.message, 'error')).finally(() => setLoading(false));
  }, []);

  return (
    <div style={sectionStyle}>
      <SectionHeader icon="list" title="Audit Log" />
      <div tabIndex={0} role="region" aria-label="Audit log entries" style={{ maxHeight: 400, overflowY: 'auto' }}>
        <table class="data-table">
          <thead><tr>{['Time', 'User', 'Action', 'Details'].map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {logs.map(l => (
              <tr key={l.id}>
                <td data-label="Time" class="nowrap" title={formatDateTime(l.created_at, user.value.timezone)}>{timeAgo(l.created_at)}</td>
                <td data-label="User">{l.username || '—'}</td>
                <td data-label="Action"><code style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{l.action}</code></td>
                <td data-label="Details" class="cell-wide">{l.details || '—'}</td>
              </tr>
            ))}
            {logs.length === 0 && (
              <tr><td colSpan="4" class="cell-empty">
                {loading ? 'Loading...' : 'No audit entries'}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Settings() {
  return (
    <>
      <PageHeader title="System Settings" subtitle="Check system health and alerts, test SSH, move jobs, and back up the database." />
      <HealthCheck />
      <Alerts />
      <SshTest />
      <ImportExport />
      <BackupRestore />
      <AuditLog />
    </>
  );
}
