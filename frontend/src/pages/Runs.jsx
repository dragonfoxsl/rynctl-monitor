import { useEffect, useRef, useState } from 'preact/hooks';
import { api } from '../lib/api';
import { failureSummary, formatBytes, formatDateTime, formatDuration, formatNumber, timeAgo } from '../lib/utils';
import { openLog, runJob, user } from '../lib/store';
import { usePolling } from '../lib/hooks';
import { Icon } from '../lib/icons';
import { Button, PageHeader } from '../components/Button';
import { LogDialog } from '../components/LogDialog';
import { DryRunTag, StatusBadge } from '../components/StatusBadge';
import { SearchInput } from '../components/SearchInput';
import { showToast } from '../components/Toast';

const PAGE_SIZE = 25;
const COLUMNS = ['Job', 'Run ID', 'Status', 'Started', 'Duration', 'Data', 'Files', 'Log'];

export function Runs() {
  const [result, setResult] = useState(null);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [offset, setOffset] = useState(0);
  const latest = useRef(0);
  const job = runJob.value;

  const load = async () => {
    const query = new URLSearchParams({ limit: PAGE_SIZE, offset });
    if (search.trim()) query.set('q', search.trim());
    if (status) query.set('status', status);
    if (job) query.set('job_id', job.id);
    // A slow reply must not replace the result of a newer filter.
    const request = ++latest.current;
    try {
      const res = await api('GET', `/api/runs?${query}`);
      if (request === latest.current) setResult(res);
    } catch (e) { showToast(e.message, 'error'); }
  };

  useEffect(() => {
    const timer = setTimeout(load, search ? 250 : 0);
    return () => clearTimeout(timer);
  }, [search, status, offset, job?.id]);
  // Leaving the page ends the single-job view.
  useEffect(() => () => { runJob.value = null; }, []);

  const runs = result?.runs || [];
  const total = result?.total || 0;
  usePolling(load, runs.some(r => r.status === 'running') ? 5000 : 30000);

  const filter = (apply) => (value) => { setOffset(0); apply(value); };
  const filtered = search.trim() || status || job;

  return (
    <>
      <PageHeader title="Run History" subtitle={`Times shown in ${user.value.timezone}, the server's time zone.`}>
        <Button variant="secondary" onClick={load}><Icon name="refresh" size={14} /> Refresh</Button>
      </PageHeader>

      <div class="toolbar" style={{ marginBottom: 16 }}>
        <SearchInput value={search} onInput={filter(setSearch)} placeholder="Search by job name..." />
        <select aria-label="Status" value={status} onChange={e => filter(setStatus)(e.target.value)} style={{
          padding: '8px 10px', background: 'var(--bg-input)', border: '1px solid var(--border-input)',
          borderRadius: 'var(--radius-md)', color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', fontSize: 13,
        }}>
          <option value="">All statuses</option>
          <option value="success">Success</option>
          <option value="failed">Failed</option>
          <option value="running">Running</option>
        </select>
        {job && (
          <Button variant="secondary" onClick={() => filter(() => { runJob.value = null; })()} aria-label={`Showing ${job.name} only. Show all jobs`}
            style={{ maxWidth: '100%', whiteSpace: 'normal', fontSize: 13 }}>
            {job.name} <Icon name="x" size={14} />
          </Button>
        )}
      </div>

      <div class="table-card">
        <table class="data-table">
          <thead><tr>{COLUMNS.map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {!result && [0, 1, 2, 3, 4].map(i => (
              <tr key={i}>{COLUMNS.map(c => <td key={c}><div class="skeleton" style={{ height: 13, width: '70%' }} /></td>)}</tr>
            ))}
            {runs.map(r => (
              <tr key={r.id}>
                <td class="cell-title">
                  {r.job_name}{!!r.dry_run && <DryRunTag />}
                  {r.status === 'failed' && (
                    <div style={{
                      marginTop: 4, fontSize: 12, fontWeight: 400, lineHeight: 1.5, color: 'var(--error-text)',
                      display: '-webkit-box', WebkitLineClamp: '2', WebkitBoxOrient: 'vertical', overflow: 'hidden',
                    }}>{failureSummary(r)}</div>
                  )}
                </td>
                <td data-label="Run ID" style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>#{r.id}</td>
                <td data-label="Status"><StatusBadge status={r.status} /></td>
                <td data-label="Started" class="nowrap" title={formatDateTime(r.started_at, user.value.timezone)}>
                  <span>
                    {timeAgo(r.started_at)}
                    <span style={{ display: 'block', fontSize: 12, color: 'var(--text-muted)' }}>{formatDateTime(r.started_at, user.value.timezone)}</span>
                  </span>
                </td>
                <td data-label="Duration" class="nowrap">{formatDuration(r.started_at, r.finished_at)}</td>
                <td data-label="Data" class="nowrap">{formatBytes(r.bytes_transferred)}</td>
                <td data-label="Files">{formatNumber(r.files_transferred)}</td>
                <td data-label="Log">
                  <div class="cell-actions">
                    <button type="button" onClick={() => { openLog.value = r; }} title="View Log" aria-label={`View log for run #${r.id}`} style={{
                      padding: '6px 8px', background: 'none', border: '1px solid var(--border-input)',
                      borderRadius: 'var(--radius-sm)', color: 'var(--text-secondary)', cursor: 'pointer',
                    }}>
                      <Icon name="eye" size={14} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {result && runs.length === 0 && (
              <tr><td colSpan={COLUMNS.length} class="cell-empty">
                {filtered ? 'No runs match these filters.' : 'No runs yet. Runs appear here once a job executes.'}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      {total > 0 && (
        <nav aria-label="Pages" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, marginTop: 16, fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-muted)' }}>
          <span>{runs.length ? `${offset + 1}–${offset + runs.length}` : 0} of {formatNumber(total)} runs</span>
          <span style={{ display: 'flex', gap: 8 }}>
            <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Newer</Button>
            <Button variant="secondary" disabled={offset + runs.length >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>Older</Button>
          </span>
        </nav>
      )}

      {openLog.value && <LogDialog run={runs.find(r => r.id === openLog.value.id) || openLog.value} />}
    </>
  );
}
