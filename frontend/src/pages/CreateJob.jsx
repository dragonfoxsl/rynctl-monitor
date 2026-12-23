import { useState, useEffect, useCallback } from 'preact/hooks';
import { Icon } from '../lib/icons';
import { ALL_FLAGS, DEFAULT_FLAGS, changesFiles, splitFlags } from '../lib/flags';
import { buildRsyncCommand, copyText, describeCron } from '../lib/utils';
import { navigate, unsaved, user } from '../lib/store';
import { api } from '../lib/api';
import { Button, PageHeader } from '../components/Button';
import { FileBrowser } from '../components/FileBrowser';
import { clearToasts, showToast } from '../components/Toast';

/* ── Shared styles ── */

const cardStyle = {
  background: 'var(--bg-secondary)', borderRadius: 'var(--radius-lg)',
  border: '1px solid var(--border-primary)', marginBottom: 20,
  boxShadow: 'var(--shadow-sm)', overflow: 'hidden',
};

const cardHeaderStyle = {
  padding: '14px 20px', borderBottom: '1px solid var(--border-primary)',
  display: 'flex', alignItems: 'center', gap: 10,
};

const cardBodyStyle = { padding: 20 };

const labelStyle = {
  display: 'block', fontFamily: 'var(--font-sans)', fontSize: 12,
  fontWeight: 500, color: 'var(--text-muted)', marginBottom: 6,
  textTransform: 'uppercase', letterSpacing: '0.4px',
};

const inputStyle = {
  width: '100%', padding: '10px 14px', background: 'var(--bg-input)',
  border: '1px solid var(--border-input)', borderRadius: 'var(--radius-md)',
  color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', fontSize: 14,
  boxSizing: 'border-box', transition: 'border-color 0.15s, box-shadow 0.15s',
};

const iconBadge = (color, bg) => ({
  width: 30, height: 30, borderRadius: 'var(--radius-md)',
  background: bg, display: 'flex', alignItems: 'center',
  justifyContent: 'center', color, flexShrink: 0,
});

/* ── Small components ── */

function SectionTitle({ icon, title, subtitle, color, bg, right }) {
  return (
    <div style={cardHeaderStyle}>
      <div style={iconBadge(color || 'var(--accent-text)', bg || 'var(--accent-light)')}>
        <Icon name={icon} size={15} />
      </div>
      <div style={{ flex: 1 }}>
        <div style={{ fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 600, color: 'var(--text-primary)' }}>{title}</div>
        {subtitle && <div style={{ fontFamily: 'var(--font-sans)', fontSize: 12, color: 'var(--text-muted)', marginTop: 1 }}>{subtitle}</div>}
      </div>
      {right}
    </div>
  );
}

function FormField({ id, label, value, placeholder, required, type, hint }) {
  // Held in state so a parent re-render does not reset what the user typed.
  const [inputValue, setInputValue] = useState(value ?? '');
  return (
    <div>
      <label htmlFor={id} style={labelStyle}>
        {label}{required && <span aria-hidden="true" style={{ color: 'var(--error-text)' }}> *</span>}
      </label>
      <input id={id} type={type || 'text'} min={type === 'number' ? 0 : undefined} value={inputValue} placeholder={placeholder || ''}
        aria-required={required} aria-describedby={hint ? `${id}-hint` : undefined}
        onInput={(e) => setInputValue(e.target.value)} style={inputStyle} />
      {hint && <div id={`${id}-hint`} style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4, fontFamily: 'var(--font-sans)' }}>{hint}</div>}
    </div>
  );
}

/** Set a field from code, with the input event that typing in it would send. */
function setField(id, value) {
  const el = document.getElementById(id);
  el.value = value;
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

function PathInput({ id, label, value: initialValue, placeholder, host, port, sshKey }) {
  const [browserOpen, setBrowserOpen] = useState(false);
  const [inputValue, setInputValue] = useState(initialValue || '');

  return (
    <div>
      <label htmlFor={id} style={labelStyle}>{label}<span aria-hidden="true" style={{ color: 'var(--error-text)' }}> *</span></label>
      <div style={{ display: 'flex', gap: 4 }}>
        <input id={id} type="text" value={inputValue} placeholder={placeholder} aria-required="true"
          onInput={(e) => setInputValue(e.target.value)}
          style={{ ...inputStyle, flex: 1, minWidth: 0 }} />
        <button type="button" class="icon-button" onClick={() => setBrowserOpen(true)} title="Browse files" aria-label={`Browse for ${label.toLowerCase()}`} style={{
          padding: '8px 12px', background: 'var(--bg-tertiary)', border: '1px solid var(--border-input)',
          borderRadius: 'var(--radius-md)', color: 'var(--text-secondary)', cursor: 'pointer',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <Icon name="folder" />
        </button>
      </div>
      {browserOpen && (
        <FileBrowser initialPath={inputValue.startsWith('/') ? inputValue : '/'} host={host} port={port} sshKey={sshKey}
          onSelect={(path) => { setField(id, path); setBrowserOpen(false); }}
          onClose={() => setBrowserOpen(false)} />
      )}
    </div>
  );
}

function FlagPill({ flag, label, selected, onClick }) {
  return (
    <button type="button" aria-pressed={selected} onClick={onClick} style={{
      padding: '6px 14px', borderRadius: 'var(--radius-full)',
      fontFamily: 'var(--font-sans)', fontSize: 12, cursor: 'pointer',
      border: `1px solid ${selected ? 'var(--accent)' : 'var(--border-input)'}`,
      background: selected ? 'var(--accent-light)' : 'transparent',
      color: selected ? 'var(--accent-text)' : 'var(--text-secondary)',
      fontWeight: selected ? 600 : 400, transition: 'all .15s', userSelect: 'none',
      display: 'inline-flex', alignItems: 'center', gap: 5,
    }}>
      {selected && <Icon name="check" size={12} />}
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{flag}</span>
      {label && <span>{label}</span>}
    </button>
  );
}

function ToggleSwitch({ checked, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`toggle-switch ${checked ? 'active' : ''}`}
      onClick={() => onChange(!checked)}
      style={{ flexShrink: 0 }}
    />
  );
}

function CollapsibleCard({ icon, title, subtitle, color, bg, defaultOpen, dark, children }) {
  const [open, setOpen] = useState(!!defaultOpen);
  return (
    <div style={{ ...cardStyle, ...(dark && !open ? { background: 'var(--bg-code)' } : {}) }}>
      <div role="button" tabIndex={0} aria-expanded={open}
        style={{ ...cardHeaderStyle, cursor: 'pointer', ...(dark && !open ? { borderBottom: 'none' } : {}) }}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen(!open); } }}>
        <div style={iconBadge(color || 'var(--accent-text)', bg || 'var(--accent-light)')}>
          <Icon name={icon} size={15} />
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 600, color: dark && !open ? '#94A3B8' : 'var(--text-primary)' }}>{title}</div>
          {subtitle && <div style={{ fontFamily: 'var(--font-sans)', fontSize: 12, color: dark && !open ? '#94A3B8' : 'var(--text-muted)', marginTop: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{subtitle}</div>}
        </div>
        <div style={{
          color: 'var(--text-muted)', transition: 'transform 0.2s',
          transform: open ? 'rotate(90deg)' : 'rotate(0deg)',
        }}>
          <Icon name="chevron-right" size={14} />
        </div>
      </div>
      {/* Stays mounted when closed: save() reads these fields from the DOM. */}
      <div style={{ ...cardBodyStyle, display: open ? 'block' : 'none' }}>{children}</div>
    </div>
  );
}

/* Cron preset buttons */
const CRON_PRESETS = [
  { label: 'Every hour', cron: '0 * * * *' },
  { label: 'Every 6h', cron: '0 */6 * * *' },
  { label: 'Daily midnight', cron: '0 0 * * *' },
  { label: 'Daily 3 AM', cron: '0 3 * * *' },
  { label: 'Weekly Sun', cron: '0 0 * * 0' },
  { label: 'Monthly 1st', cron: '0 0 1 * *' },
];

/* What a run does to files, for the summary */
const EFFECTS = {
  none: { label: 'Dry run, changes nothing', color: 'success' },
  delete: { label: 'Can delete files', color: 'error' },
  update: { label: 'Adds and overwrites files', color: 'warning' },
};

/* ── Main component ── */

const toInt = (value, fallback) => {
  const number = parseInt(value, 10);
  return Number.isNaN(number) ? fallback : number;
};

/**
 * The job form. `job` prefills it: with an id it edits that job, without one it
 * creates a copy. Without `job` it is the full-page form for a new job.
 */
export function CreateJob({ job, readOnly, onClose, onSaved }) {
  const isEdit = !!job?.id;

  const [initialFlags] = useState(() => (job?.flags ? splitFlags(job.flags) : [...DEFAULT_FLAGS]));
  const [selectedFlags, setSelectedFlags] = useState(initialFlags);
  const [saving, setSaving] = useState(false);
  const [preview, setPreview] = useState('');
  const [effect, setEffect] = useState('update');
  const [cronDesc, setCronDesc] = useState('');
  const [showAllFlags, setShowAllFlags] = useState(false);
  const [sshEnabled, setSshEnabled] = useState(
    !!(job?.remote_host || job?.ssh_key || (job?.ssh_port && job.ssh_port !== '22'))
  );
  const [scheduleEnabled, setScheduleEnabled] = useState(!!job?.schedule_enabled);

  useEffect(() => () => { unsaved.value = false; }, []);

  /** Wrap a control's change so that leaving the form asks first. */
  const edit = (apply) => (value) => { unsaved.value = true; apply(value); };

  const getFormData = useCallback(() => {
    const g = id => document.getElementById(id)?.value.trim() || '';
    return {
      name: g('jf-name'), source: g('jf-source'), dest: g('jf-dest'),
      remoteHost: g('jf-remote-host'), sshPort: g('jf-ssh-port'), sshKey: g('jf-ssh-key'),
      flags: selectedFlags.join(' '), exclude: g('jf-exclude'), bwlimit: g('jf-bwlimit'),
      customFlags: g('jf-custom-flags'), tags: g('jf-tags'),
      retryMax: g('jf-retry-max'), retryDelay: g('jf-retry-delay'), maxRuntime: g('jf-max-runtime'),
      schedule: g('jf-schedule'), alertDays: g('jf-alert-days'),
    };
  }, [selectedFlags]);

  const updatePreview = useCallback(() => {
    const fd = getFormData();
    setPreview(buildRsyncCommand(fd));
    setEffect(changesFiles(`${fd.flags} ${fd.customFlags}`));
    setCronDesc(describeCron(fd.schedule));
  }, [getFormData]);

  useEffect(() => { updatePreview(); }, [updatePreview, sshEnabled]);

  const toggleFlag = edit((flag) => {
    setSelectedFlags(prev =>
      prev.includes(flag) ? prev.filter(f => f !== flag) : [...prev, flag]
    );
  });

  const close = onClose || (() => navigate('jobs'));

  const save = async () => {
    clearToasts(); // Errors from an earlier try
    const fd = getFormData();
    const missing = [
      [!fd.name, 'jf-name', 'Job name is required'],
      [!fd.source, 'jf-source', 'Source path is required'],
      [!fd.dest, 'jf-dest', 'Destination path is required'],
      [scheduleEnabled && !fd.schedule, 'jf-schedule', 'Enter a cron expression, or turn the schedule off'],
    ].find(([problem]) => problem);
    if (missing) {
      showToast(missing[2], 'error');
      document.getElementById(missing[1]).focus();
      return;
    }

    const payload = {
      name: fd.name, source: fd.source, destination: fd.dest,
      remote_host: fd.remoteHost, ssh_port: fd.sshPort, ssh_key: fd.sshKey,
      flags: fd.flags, exclude_patterns: fd.exclude, bandwidth_limit: fd.bwlimit,
      custom_flags: fd.customFlags, tags: fd.tags,
      retry_max: toInt(fd.retryMax, 0), retry_delay: toInt(fd.retryDelay, 30),
      max_runtime: toInt(fd.maxRuntime, 0),
      schedule_cron: fd.schedule, schedule_enabled: scheduleEnabled ? 1 : 0,
      alert_after_days: toInt(fd.alertDays, 0),
    };

    setSaving(true);
    try {
      if (isEdit) {
        await api('PUT', `/api/jobs/${job.id}`, payload);
        showToast('Job updated');
      } else {
        await api('POST', '/api/jobs', payload);
        showToast('Job created');
      }
      unsaved.value = false;
      if (onSaved) onSaved();
      else navigate('jobs');
    } catch (err) {
      showToast(err.message, 'error');
      setSaving(false);
    }
  };

  const quickFlags = [
    { flag: '-a', label: 'Archive' },
    { flag: '-z', label: 'Compress' },
    { flag: '--delete', label: 'Delete' },
    { flag: '-v', label: 'Verbose' },
    { flag: '-u', label: 'Update' },
    { flag: '-n', label: 'Dry Run' },
    { flag: '-P', label: 'Progress' },
    { flag: '-c', label: 'Checksum' },
  ];

  const extraFlags = ALL_FLAGS.filter(f => !quickFlags.some(qf => qf.flag === f.flag));
  // Flags this form has no description for, such as from an import. Shown so they are not a surprise.
  const otherFlags = initialFlags.filter(flag => !ALL_FLAGS.some(f => f.flag === flag));
  const effectInfo = EFFECTS[effect];

  return (
    <div onInput={() => { unsaved.value = true; updatePreview(); }}>
      {!job && <PageHeader title="Create New Job" subtitle="Configure your rsync synchronization job" />}

      <fieldset class="form-grid" disabled={readOnly} style={{ border: 'none', margin: 0, padding: 0, minWidth: 0 }}>
        {/* ── Left Column ── */}
        <div>
          {/* Job Identity */}
          <div style={cardStyle}>
            <SectionTitle icon="tag" title="Job Identity" subtitle="Name and organize your sync task" />
            <div style={cardBodyStyle}>
              <FormField id="jf-name" label="Job Name" value={job?.name} placeholder="e.g. Daily Production Backup" required />
              <div style={{ marginTop: 14 }}>
                <FormField id="jf-tags" label="Tags" value={job?.tags} placeholder="backup, production, daily"
                  hint="Comma-separated tags for filtering and organization" />
              </div>
            </div>
          </div>

          {/* Paths */}
          <div style={cardStyle}>
            <SectionTitle icon="folder" title="Source & Destination" subtitle="Directories to synchronize" />
            <div style={cardBodyStyle}>
              <PathInput id="jf-source" label="Source Path" value={job?.source} placeholder="/home/user/data/" />
              <div style={{ display: 'flex', justifyContent: 'center', padding: '10px 0' }}>
                <div style={{
                  width: 28, height: 28, borderRadius: '50%', background: 'var(--accent-light)',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  color: 'var(--accent-text)', fontSize: 14,
                }}>
                  <Icon name="chevron-right" size={14} />
                </div>
              </div>
              <PathInput id="jf-dest" label="Destination Path" value={job?.destination} placeholder="/backup/data/"
                host={sshEnabled ? (document.getElementById('jf-remote-host')?.value || job?.remote_host || '') : ''}
                port={sshEnabled ? (document.getElementById('jf-ssh-port')?.value || job?.ssh_port || '22') : ''}
                sshKey={sshEnabled ? (document.getElementById('jf-ssh-key')?.value || job?.ssh_key || '') : ''} />
            </div>
          </div>

          {/* SSH Configuration — collapsible via toggle */}
          <div style={cardStyle}>
            <SectionTitle icon="wifi" title="SSH Configuration" subtitle="Remote transfer settings"
              color="var(--purple-text)" bg="var(--purple-light)"
              right={<ToggleSwitch checked={sshEnabled} onChange={edit(setSshEnabled)} label="Enable remote SSH transfer" />}
            />
            {sshEnabled && (
              <div style={cardBodyStyle}>
                <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 100px', gap: 12 }}>
                  <FormField id="jf-remote-host" label="Remote Host" value={job?.remote_host} placeholder="user@hostname" />
                  <FormField id="jf-ssh-port" label="Port" value={job?.ssh_port || '22'} placeholder="22" />
                </div>
                <div style={{ marginTop: 14 }}>
                  <FormField id="jf-ssh-key" label="SSH Key Path" value={job?.ssh_key} placeholder="~/.ssh/id_rsa"
                    hint="Leave empty to use the default SSH key. For a remote source, leave the host empty and enter user@host:/path as the source." />
                </div>
              </div>
            )}
          </div>

          {/* Rsync Flags — below SSH */}
          <div style={cardStyle}>
            <SectionTitle icon="flag" title="Rsync Flags" subtitle={`${selectedFlags.length} selected`} />
            <div style={cardBodyStyle}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {quickFlags.map(f => (
                  <FlagPill key={f.flag} flag={f.flag} label={f.label}
                    selected={selectedFlags.includes(f.flag)} onClick={() => toggleFlag(f.flag)} />
                ))}
                {otherFlags.map(flag => (
                  <FlagPill key={flag} flag={flag} selected={selectedFlags.includes(flag)} onClick={() => toggleFlag(flag)} />
                ))}
              </div>
              <div style={{ marginTop: 12 }}>
                  <button type="button" aria-expanded={showAllFlags} onClick={() => setShowAllFlags(!showAllFlags)} style={{
                    background: 'none', border: 'none', padding: '4px 0',
                    fontFamily: 'var(--font-sans)', fontSize: 12, color: 'var(--accent-text)',
                    cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4,
                  }}>
                    {showAllFlags ? 'Hide' : 'Show'} all flags ({extraFlags.length} more)
                  </button>
                  {showAllFlags && (
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
                      {extraFlags.map(f => (
                        <FlagPill key={f.flag} flag={f.flag} label={f.label}
                          selected={selectedFlags.includes(f.flag)} onClick={() => toggleFlag(f.flag)} />
                      ))}
                    </div>
                  )}
                </div>
              {selectedFlags.includes('--delete') && (
                <div style={{
                  marginTop: 12, padding: '8px 14px', background: 'var(--error-light)',
                  borderRadius: 'var(--radius-sm)', border: '1px solid var(--error-border)',
                  fontFamily: 'var(--font-sans)', fontSize: 12, color: 'var(--error-text)',
                  display: 'flex', alignItems: 'center', gap: 6,
                }}>
                  <Icon name="alert" size={14} /> The --delete flag will remove files from destination that don't exist in source.
                </div>
              )}
            </div>
          </div>

          {/* Execution Limits — collapsible */}
          <CollapsibleCard
            icon="shield" title="Execution Limits" subtitle="Retry and timeout settings"
            color="var(--warning-text)" bg="var(--warning-light)"
            defaultOpen={!!(job?.retry_max || job?.max_runtime)}
          >
            <div class="fields-3">
              <FormField id="jf-retry-max" label="Max Retries" value={job?.retry_max ?? 0} placeholder="0" type="number" />
              <FormField id="jf-retry-delay" label="Retry Delay (s)" value={job?.retry_delay ?? 30} placeholder="30" type="number" />
              <FormField id="jf-max-runtime" label="Max Runtime (s)" value={job?.max_runtime ?? 0} placeholder="0 = no limit" type="number" />
            </div>
          </CollapsibleCard>

          {/* Advanced Options — collapsible */}
          <CollapsibleCard
            icon="settings" title="Advanced Options" subtitle="Excludes, bandwidth, custom flags"
            color="var(--text-muted)" bg="var(--bg-tertiary)"
            defaultOpen={!!(job?.exclude_patterns || job?.bandwidth_limit || job?.custom_flags)}
          >
            <FormField id="jf-exclude" label="Exclude Patterns" value={job?.exclude_patterns?.replace(/\s*\n\s*/g, ', ')} placeholder=".git, node_modules, *.tmp"
              hint="Comma-separated glob patterns to exclude" />
            <div style={{ marginTop: 14 }}>
              <FormField id="jf-bwlimit" label="Bandwidth Limit (KB/s)" value={job?.bandwidth_limit} placeholder="0 = unlimited" />
            </div>
            <div style={{ marginTop: 14 }}>
              <FormField id="jf-custom-flags" label="Custom Flags" value={job?.custom_flags} placeholder="--timeout=300 --partial-dir=.rsync-partial" />
            </div>
          </CollapsibleCard>

          {/* Command Preview — collapsible */}
          <CollapsibleCard
            icon="terminal" title="Command Preview" subtitle={preview.length > 40 ? preview.substring(0, 40) + '...' : preview}
            color="#94A3B8" bg="var(--bg-code)"
            defaultOpen={true}
            dark
          >
            <div style={{
              padding: '14px 16px', background: 'var(--bg-code)', borderRadius: 'var(--radius-md)',
              display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12,
            }}>
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: '#E2E8F0', overflowX: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all', lineHeight: 1.6, flex: 1 }}>
                <span style={{ color: '#94A3B8' }}>$ </span>
                <span style={{ color: '#34D399' }}>{preview}</span>
              </div>
              <button type="button" onClick={() => copyText(preview).then(() => showToast('Copied'), () => showToast('Copying was blocked by the browser', 'error'))}
                style={{
                  padding: '4px 12px', background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.1)',
                  borderRadius: 'var(--radius-sm)', color: '#94A3B8', fontSize: 12,
                  fontFamily: 'var(--font-sans)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4,
                  flexShrink: 0,
                }}>
                <Icon name="clone" size={12} /> Copy
              </button>
            </div>
          </CollapsibleCard>
        </div>

        {/* ── Right Column ── */}
        <div>
          {/* Schedule / Cron */}
          <div style={cardStyle}>
            <SectionTitle icon="history" title="Schedule" subtitle="Automate with cron timing"
              color="var(--success-text)" bg="var(--success-light)"
              right={
                <ToggleSwitch checked={scheduleEnabled} onChange={edit(setScheduleEnabled)} label="Enable scheduled runs" />
              }
            />
            <div style={cardBodyStyle}>
              <FormField id="jf-schedule" label="Cron Expression" value={job?.schedule_cron} placeholder="0 */6 * * *"
                hint={`Minute, hour, day, month, weekday. Runs in the server's time zone: ${user.value.timezone}.`} />
              {cronDesc && (
                <div style={{
                  marginTop: 8, padding: '8px 12px', background: 'var(--success-light)',
                  borderRadius: 'var(--radius-sm)', fontFamily: 'var(--font-sans)',
                  fontSize: 12, color: 'var(--success-text)', border: '1px solid var(--success-border)',
                  display: 'flex', alignItems: 'center', gap: 6,
                }}>
                  <Icon name="check" size={12} /> {cronDesc}
                </div>
              )}
              <div style={{ marginTop: 12 }}>
                <div style={{ ...labelStyle, marginBottom: 8 }}>Quick Presets</div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {CRON_PRESETS.map(p => (
                    <button key={p.cron} type="button" onClick={() => setField('jf-schedule', p.cron)} style={{
                      padding: '5px 12px', borderRadius: 'var(--radius-full)',
                      border: '1px solid var(--border-input)', background: 'transparent',
                      color: 'var(--text-secondary)', fontFamily: 'var(--font-sans)',
                      fontSize: 12, cursor: 'pointer', transition: 'all .15s',
                    }}>{p.label}</button>
                  ))}
                </div>
              </div>
              {!scheduleEnabled && (
                <div style={{
                  marginTop: 12, padding: '8px 12px', background: 'var(--bg-tertiary)',
                  borderRadius: 'var(--radius-sm)', fontFamily: 'var(--font-sans)',
                  fontSize: 12, color: 'var(--text-muted)',
                }}>
                  Schedule is disabled. Enable the toggle above to activate.
                </div>
              )}
              <div style={{ marginTop: 20, paddingTop: 20, borderTop: '1px solid var(--border-primary)' }}>
                <FormField id="jf-alert-days" label="Alert After Days Without Success" value={job?.alert_after_days ?? 0} placeholder="0" type="number"
                  hint="Warns you if the job stops working or stops running, even with its schedule off. 0 turns this off." />
              </div>
            </div>
          </div>

          {/* Summary */}
          <div style={{
            ...cardStyle, background: 'var(--bg-tertiary)', marginBottom: 0,
          }}>
            <div style={{ padding: 20 }}>
              <div style={{ fontFamily: 'var(--font-sans)', fontSize: 13, fontWeight: 600, color: 'var(--text-primary)', marginBottom: 14 }}>
                Summary
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }}>
                  <span style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-secondary)' }}>Transfer</span>
                  <span style={{
                    padding: '2px 10px', borderRadius: 'var(--radius-full)', fontSize: 12,
                    fontWeight: 500, fontFamily: 'var(--font-sans)',
                    background: sshEnabled ? 'var(--purple-light)' : 'var(--accent-light)',
                    color: sshEnabled ? 'var(--purple-text)' : 'var(--accent-text)',
                    border: `1px solid ${sshEnabled ? 'var(--purple-border)' : 'var(--accent-border)'}`,
                  }}>
                    {sshEnabled ? 'Remote (SSH)' : 'Local'}
                  </span>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }}>
                  <span style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-secondary)' }}>Frequency</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, fontWeight: 500, color: 'var(--text-primary)' }}>
                    {scheduleEnabled && cronDesc ? cronDesc : 'Manual'}
                  </span>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }}>
                  <span style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-secondary)' }}>Effect</span>
                  <span style={{
                    padding: '2px 10px', borderRadius: 'var(--radius-full)', fontSize: 12,
                    fontWeight: 600, fontFamily: 'var(--font-sans)',
                    background: `var(--${effectInfo.color}-light)`, color: `var(--${effectInfo.color}-text)`,
                    border: `1px solid var(--${effectInfo.color}-border)`,
                  }}>{effectInfo.label}</span>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }}>
                  <span style={{ fontFamily: 'var(--font-sans)', fontSize: 13, color: 'var(--text-secondary)' }}>Flags</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-secondary)', overflowWrap: 'anywhere', textAlign: 'right' }}>
                    {selectedFlags.join(' ')}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </fieldset>

      <div class={`form-actions ${job ? 'in-dialog' : ''}`}>
        <Button variant="secondary" onClick={close}>{readOnly ? 'Close' : 'Cancel'}</Button>
        {!readOnly && (
          <Button onClick={save} disabled={saving}>
            <Icon name="check" size={14} /> {isEdit ? 'Save Changes' : 'Create Job'}
          </Button>
        )}
      </div>
    </div>
  );
}
