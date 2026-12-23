import { useEffect } from 'preact/hooks';
import { api } from '../lib/api';
import { failureSummary, formatBytes, formatNumber, timeAgo } from '../lib/utils';
import { stats, runs, openLog, isReadonly, navigate, runJob } from '../lib/store';
import { usePolling } from '../lib/hooks';
import { Button, PageHeader } from '../components/Button';
import { DryRunTag, StatusDot } from '../components/StatusBadge';
import { LogDialog } from '../components/LogDialog';
import { WeekChart } from '../components/WeekChart';
import { showToast } from '../components/Toast';
import { Icon } from '../lib/icons';

const cardStyle = {
  background: 'var(--bg-secondary)', borderRadius: 'var(--radius-lg)', minWidth: 0,
  border: '1px solid var(--border-primary)', boxShadow: 'var(--shadow-sm)',
};
const small = { fontSize: 12, color: 'var(--text-muted)', fontFamily: 'var(--font-sans)' };

function CardHeader({ title, note }) {
  return (
    <div style={{
      padding: '16px 20px', borderBottom: '1px solid var(--border-primary)',
      display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    }}>
      <h2 style={{ margin: 0, fontFamily: 'var(--font-sans)', fontSize: 15, fontWeight: 600, color: 'var(--text-primary)' }}>{title}</h2>
      <span style={small}>{note}</span>
    </div>
  );
}

export function Dashboard() {
  const load = () => Promise.all([api('GET', '/api/stats'), api('GET', '/api/runs?limit=6')])
    .then(([s, r]) => { stats.value = s; runs.value = r.runs; })
    .catch(e => showToast(e.message, 'error'));

  useEffect(() => { load(); }, []);
  const s = stats.value;
  usePolling(load, s.running > 0 ? 5000 : 30000);

  const days = s.daily || [];
  const succeeded = days.reduce((n, d) => n + d.successful, 0);
  const failed = days.reduce((n, d) => n + d.failed, 0);
  const finished = succeeded + failed;

  const statCards = [
    { label: 'Jobs', value: formatNumber(s.total_jobs), note: `${formatNumber(s.scheduled)} scheduled`, icon: 'jobs', color: 'var(--accent-text)', bg: 'var(--accent-light)' },
    { label: 'Success Rate', value: finished ? `${Math.floor((succeeded / finished) * 100)}%` : '—', note: 'Last 7 days', icon: 'check', color: 'var(--success-text)', bg: 'var(--success-light)' },
    { label: 'Failed Runs', value: formatNumber(failed), note: 'Last 7 days', icon: 'alert', color: 'var(--error-text)', bg: 'var(--error-light)' },
    { label: 'Data Transferred', value: formatBytes(s.data_transferred), note: 'All time', icon: 'database', color: 'var(--purple-text)', bg: 'var(--purple-light)' },
  ];

  return (
    <>
      <PageHeader title="Dashboard" subtitle={`Monitoring ${formatNumber(s.total_jobs)} rsync job${s.total_jobs === 1 ? '' : 's'}`}>
        {!isReadonly() && <Button onClick={() => navigate('create-job')}><Icon name="plus" size={14} /> Create New Job</Button>}
      </PageHeader>

      <div class="stat-grid">
        {statCards.map(c => (
          <div key={c.label} style={{ ...cardStyle, padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8, marginBottom: 12 }}>
              <span style={{ ...small, fontSize: 13, fontWeight: 500 }}>{c.label}</span>
              <div style={{
                width: 32, height: 32, borderRadius: 'var(--radius-md)', flexShrink: 0,
                background: c.bg, display: 'flex', alignItems: 'center',
                justifyContent: 'center', color: c.color,
              }}>
                <Icon name={c.icon} size={16} />
              </div>
            </div>
            <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--text-primary)', fontFamily: 'var(--font-sans)' }}>{c.value}</div>
            <div style={{ ...small, marginTop: 4 }}>{c.note}</div>
          </div>
        ))}
      </div>

      <div class="split">
        <div style={cardStyle}>
          <CardHeader title="Runs per Day" note="Last 7 days" />
          <div style={{ padding: 20 }}>
            <WeekChart days={days} />
            <div style={{ ...small, marginTop: 16, paddingTop: 16, borderTop: '1px solid var(--border-primary)' }}>
              All time: {formatNumber(s.total_runs)} runs, {formatNumber(s.files_synced)} files synced
              {s.running > 0 && ` · ${formatNumber(s.running)} running now`}
            </div>
          </div>
        </div>

        <div style={cardStyle}>
          <CardHeader title="Recent Runs" note="Newest first" />
          {runs.value.map(r => (
            <button key={r.id} type="button" onClick={() => { openLog.value = r; }} aria-label={`View log for ${r.job_name}, run #${r.id}, ${r.status}`} style={{
              width: '100%', padding: '12px 20px', display: 'flex', alignItems: 'baseline', gap: 12, textAlign: 'left',
              background: 'none', border: 'none', borderBottom: '1px solid var(--border-primary)', cursor: 'pointer',
            }}>
              <span style={{ width: 76, flexShrink: 0 }}><StatusDot status={r.status} /></span>
              <span style={{ flex: 1, minWidth: 0 }}>
                <span style={{ display: 'block', fontSize: 14, fontWeight: 500, color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {r.job_name}{!!r.dry_run && <DryRunTag />}
                </span>
                <span style={{ ...small, display: 'block', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', ...(r.status === 'failed' ? { color: 'var(--error-text)' } : {}) }}>
                  {timeAgo(r.started_at)} · {r.status === 'failed' ? failureSummary(r) : formatBytes(r.bytes_transferred)}
                </span>
              </span>
            </button>
          ))}
          {runs.value.length === 0 && <div style={{ ...small, padding: 24, textAlign: 'center', fontSize: 13 }}>No recent activity</div>}
          <div style={{ padding: '14px 20px' }}>
            <a href="#runs" onClick={e => { e.preventDefault(); runJob.value = null; navigate('runs'); }}
              style={{ fontSize: 13, color: 'var(--accent-text)', fontFamily: 'var(--font-sans)', textDecoration: 'none', fontWeight: 500 }}>
              View run history →
            </a>
          </div>
        </div>
      </div>
      {openLog.value && <LogDialog run={runs.value.find(r => r.id === openLog.value.id) || openLog.value} />}
    </>
  );
}
