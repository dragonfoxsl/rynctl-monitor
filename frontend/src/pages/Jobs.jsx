import { useEffect, useState } from 'preact/hooks';
import { api, fetchHealth } from '../lib/api';
import { describeCron, formatDateTime, jobDestination, timeAgo, timeUntil } from '../lib/utils';
import { jobs, jobSearch, modal, confirmDialog, isReadonly, navigate, runJob as historyJob, user } from '../lib/store';
import { usePolling } from '../lib/hooks';
import { Icon } from '../lib/icons';
import { Button, PageHeader } from '../components/Button';
import { StatusDot } from '../components/StatusBadge';
import { SearchInput } from '../components/SearchInput';
import { DryRunDialog } from '../components/DryRunDialog';
import { JobModal } from '../components/JobModal';
import { showToast } from '../components/Toast';

const COLUMNS = ['Job Name', 'Source / Destination', 'Schedule', 'Last Run', 'Status', 'Actions'];

export function Jobs() {
  const [loading, setLoading] = useState(jobs.value === null || jobs.value === undefined);
  const [healthy, setHealthy] = useState(null);
  const [sort, setSort] = useState('name');
  const [dryRun, setDryRun] = useState(null); // { job, after }

  const loadJobs = () => api('GET', '/api/jobs')
    .then(j => { jobs.value = j || []; })
    .catch(e => showToast(e.message, 'error'))
    .finally(() => setLoading(false));
  const refresh = () => {
    loadJobs();
    fetchHealth().then(h => setHealthy(h.status === 'healthy'));
  };

  useEffect(refresh, []);

  const q = (jobSearch.value || '').toLowerCase();
  const filtered = (jobs.value || []).filter(j => {
    if (!q) return true;
    return (j.name || '').toLowerCase().includes(q)
      || (j.source || '').toLowerCase().includes(q)
      || jobDestination(j).toLowerCase().includes(q)
      || (j.tags || '').toLowerCase().includes(q);
  });

  const sorted = [...filtered].sort((a, b) => {
    if (sort === 'name') return (a.name || '').localeCompare(b.name || '');
    if (sort === 'last_run') return (b.last_run || '').localeCompare(a.last_run || '');
    if (sort === 'status') return (a.last_status || '').localeCompare(b.last_status || '');
    return 0;
  });

  const all = jobs.value || [];
  const totalJobs = all.length;
  const scheduled = all.filter(j => j.schedule_enabled && j.schedule_cron).length;
  const active = all.filter(j => j.active || j.last_status === 'running').length;
  const failed = all.filter(j => j.last_status === 'failed').length;

  usePolling(refresh, active > 0 ? 5000 : 30000);

  const runJob = async (id) => {
    try { await api('POST', `/api/jobs/${id}/run`); showToast('Job started'); loadJobs(); }
    catch (err) { showToast(err.message, 'error'); }
  };

  const startDryRun = async (job) => {
    try {
      const { after } = await api('POST', `/api/jobs/${job.id}/dry-run`);
      setDryRun({ job, after });
      loadJobs();
    } catch (err) { showToast(err.message, 'error'); }
  };

  const closeDryRun = () => { setDryRun(null); loadJobs(); };

  const stopJob = async (id) => {
    try { await api('POST', `/api/jobs/${id}/stop`); showToast('Stopping job'); loadJobs(); }
    catch (err) { showToast(err.message, 'error'); }
  };

  const deleteJob = ({ id, name }) => {
    confirmDialog.value = {
      title: `Delete ${name}?`,
      message: 'The job, its schedule and all of its run history will be removed. This cannot be undone.',
      confirmLabel: 'Delete Job',
      onConfirm: async () => {
        try { await api('DELETE', `/api/jobs/${id}`); showToast('Job deleted'); loadJobs(); }
        catch (err) { showToast(err.message, 'error'); }
      },
    };
  };

  const cloneJob = (j) => { modal.value = { type: 'job', data: { ...j, id: undefined, name: j.name + ' (copy)' } }; };

  const showHistory = (j) => {
    historyJob.value = { id: j.id, name: j.name };
    navigate('runs');
  };

  return (
    <>
      <PageHeader title="Jobs" subtitle="Configure and monitor your automated rsync synchronization jobs.">
          {healthy !== null && (
            <span title="Backend health (/api/health)" style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '6px 14px', borderRadius: 'var(--radius-full)', fontSize: 13,
              fontFamily: 'var(--font-sans)', fontWeight: 500,
              background: healthy ? 'var(--success-light)' : 'var(--error-light)',
              color: healthy ? 'var(--success-text)' : 'var(--error-text)',
              border: `1px solid ${healthy ? 'var(--success-border)' : 'var(--error-border)'}`,
            }}>
              <span style={{
                width: 7, height: 7, borderRadius: '50%',
                background: healthy ? 'var(--success)' : 'var(--error)',
              }} />
              {healthy ? 'System Healthy' : 'System Degraded'}
            </span>
          )}
          {!isReadonly() && <Button onClick={() => navigate('create-job')}><Icon name="plus" size={14} /> New Job</Button>}
      </PageHeader>

      {/* Stats Pills */}
      <div class="job-counts">
        {[
          { label: 'Total Jobs', value: totalJobs, color: 'var(--accent-text)', bg: 'var(--accent-light)' },
          { label: 'Scheduled', value: scheduled, color: 'var(--success-text)', bg: 'var(--success-light)' },
          { label: 'Active', value: active, color: 'var(--purple-text)', bg: 'var(--purple-light)' },
          { label: 'Failed', value: failed, color: 'var(--error-text)', bg: 'var(--error-light)' },
        ].map(s => (
          <div key={s.label} style={{
            display: 'flex', alignItems: 'center', gap: 10, padding: '12px 16px',
            background: 'var(--bg-secondary)', borderRadius: 'var(--radius-lg)',
            border: '1px solid var(--border-primary)', boxShadow: 'var(--shadow-sm)',
          }}>
            <div style={{
              width: 36, height: 36, borderRadius: '50%', background: s.bg,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              fontSize: 16, fontWeight: 700, color: s.color, fontFamily: 'var(--font-sans)',
            }}>{s.value}</div>
            <span style={{ fontSize: 13, color: 'var(--text-secondary)', fontFamily: 'var(--font-sans)', fontWeight: 500 }}>{s.label}</span>
          </div>
        ))}
      </div>

      {/* Filters & Search */}
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        flexWrap: 'wrap', gap: 12, marginBottom: 16,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Icon name="list" size={16} />
          <span style={{ fontSize: 13, color: 'var(--text-muted)', fontFamily: 'var(--font-sans)' }}>
            Showing {filtered.length} of {totalJobs} jobs
          </span>
        </div>
        <div class="toolbar">
          <label style={{ fontSize: 13, color: 'var(--text-muted)', fontFamily: 'var(--font-sans)' }} for="jobs-sort">Sort by</label>
          <select id="jobs-sort" value={sort} onChange={e => setSort(e.target.value)} style={{
            padding: '8px 10px', background: 'var(--bg-input)', border: '1px solid var(--border-input)',
            borderRadius: 'var(--radius-md)', color: 'var(--text-primary)', fontFamily: 'var(--font-sans)',
            fontSize: 13, cursor: 'pointer',
          }}>
            <option value="name">Name</option>
            <option value="last_run">Last run</option>
            <option value="status">Status</option>
          </select>
          <SearchInput value={jobSearch.value} onInput={v => { jobSearch.value = v; }} placeholder="Search jobs..." />
        </div>
      </div>

      {/* Table */}
      <div class="table-card">
        <table class="data-table">
          <thead><tr>{COLUMNS.map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {loading && all.length === 0 && [0, 1, 2, 3].map(i => (
              <tr key={`sk-${i}`}>
                {COLUMNS.map(c => <td key={c}><div class="skeleton" style={{ height: 14, width: '70%' }} /></td>)}
              </tr>
            ))}
            {sorted.map(j => (
              <tr key={j.id}>
                <td class="cell-title">
                  {j.name}
                  {j.tags && (
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
                      {j.tags.split(',').map(t => t.trim()).filter(Boolean).map(t => (
                        <span key={t} style={{
                          padding: '1px 8px', borderRadius: 'var(--radius-full)',
                          fontSize: 12, fontWeight: 400,
                          background: 'var(--accent-light)', color: 'var(--accent-text)',
                          border: '1px solid var(--accent-border)',
                        }}>{t}</span>
                      ))}
                    </div>
                  )}
                </td>
                <td data-label="Source / Destination" class="cell-wide" style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>
                  {j.source} <span style={{ color: 'var(--accent-text)' }}>→</span> {jobDestination(j)}
                </td>
                <td data-label="Schedule"><Schedule job={j} /></td>
                <td data-label="Last Run" class="nowrap" title={formatDateTime(j.last_run, user.value.timezone)}>
                  <span>
                    {timeAgo(j.last_run)}
                    {j.stale && (
                      <span style={{ display: 'block', marginTop: 4, fontSize: 12, color: 'var(--warning-text)' }}>
                        No success in {j.alert_after_days} day{j.alert_after_days === 1 ? '' : 's'}
                      </span>
                    )}
                  </span>
                </td>
                <td data-label="Status"><StatusDot status={j.last_status || 'never run'} /></td>
                <td data-label="Actions">
                  <div class="cell-actions">
                    {isReadonly() ? (
                      <Action icon="eye" label="View" job={j} onClick={() => { modal.value = { type: 'job', data: j }; }} />
                    ) : (
                      <>
                        {j.active
                          ? <Action icon="stop" label="Stop" job={j} color="error" onClick={() => stopJob(j.id)} />
                          : (
                            <>
                              <Action icon="play" label="Run" job={j} color="success" onClick={() => runJob(j.id)} />
                              <Action icon="flask" label="Dry run" job={j} onClick={() => startDryRun(j)} />
                            </>
                          )}
                        <Action icon="edit" label="Edit" job={j} onClick={() => { modal.value = { type: 'job', data: j }; }} />
                        <Action icon="clone" label="Clone" job={j} onClick={() => cloneJob(j)} />
                      </>
                    )}
                    <Action icon="history" label="History" job={j} onClick={() => showHistory(j)} />
                    {!isReadonly() && <Action icon="delete" label="Delete" job={j} color="error" onClick={() => deleteJob(j)} />}
                  </div>
                </td>
              </tr>
            ))}
            {!loading && filtered.length === 0 && (
              <tr><td colSpan={COLUMNS.length} class="cell-empty">
                {(jobs.value || []).length === 0
                  ? (isReadonly() ? 'No jobs configured yet.' : 'No jobs yet. Use "New Job" to create your first rsync job.')
                  : 'No jobs match your search.'}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      {dryRun && (
        <DryRunDialog {...dryRun} onClose={closeDryRun}
          onRun={() => { setDryRun(null); runJob(dryRun.job.id); }} />
      )}
      {modal.value?.type === 'job' && <JobModal job={modal.value.data} readOnly={isReadonly()} onSaved={loadJobs} />}
    </>
  );
}

function Schedule({ job }) {
  if (!job.schedule_cron) return <span style={{ color: 'var(--text-muted)' }}>Manual</span>;
  const description = describeCron(job.schedule_cron);
  if (!job.schedule_enabled) {
    return <span style={{ color: 'var(--text-muted)' }} title={job.schedule_cron}>Off ({description})</span>;
  }
  return (
    <span title={job.schedule_cron}>
      <span style={{
        display: 'inline-block', padding: '3px 10px', borderRadius: 'var(--radius-md)', fontSize: 12,
        fontWeight: 500, background: 'var(--accent-light)', color: 'var(--accent-text)',
      }}>{description}</span>
      {job.next_run && (
        <span title={formatDateTime(job.next_run, user.value.timezone)} style={{ display: 'block', marginTop: 4, fontSize: 12, color: 'var(--text-muted)' }}>
          Next {timeUntil(job.next_run)}
        </span>
      )}
    </span>
  );
}

function Action({ icon, label, job, color, onClick }) {
  return (
    <button type="button" onClick={onClick} title={label} aria-label={`${label} ${job.name}`} style={{
      padding: '6px 8px', background: 'none', borderRadius: 'var(--radius-sm)', cursor: 'pointer',
      border: `1px solid ${color ? `var(--${color}-border)` : 'var(--border-input)'}`,
      color: color ? `var(--${color}-text)` : 'var(--text-secondary)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <Icon name={icon} size={14} />
    </button>
  );
}
