import { useEffect, useRef, useState } from 'preact/hooks';
import { api } from '../lib/api';
import { failureSummary } from '../lib/utils';
import { openLog } from '../lib/store';
import { StatusBadge } from './StatusBadge';
import { Modal } from './Modal';

const closeLog = () => { openLog.value = null; };

/**
 * Shows a run's log and follows it while the run is in progress.
 * `summary` turns the finished log into a line shown above it.
 */
export function LogDialog({ run, title, summary, footer, onClose = closeLog }) {
  const [log, setLog] = useState(null);
  const [error, setError] = useState('');
  const preRef = useRef(null);
  const atEnd = useRef(true);

  useEffect(() => {
    let timer;
    let open = true;
    const load = async () => {
      let running = true;
      try {
        const res = await api('GET', `/api/runs/${run.id}/log`);
        if (!open) return;
        setLog(res);
        setError('');
        running = res.status === 'running';
      } catch (err) {
        if (!open) return;
        setError(err.message);
        running = err.status !== 404; // The job and its runs were deleted
      }
      if (running) timer = setTimeout(load, 2000);
    };
    load();
    return () => { open = false; clearTimeout(timer); };
  }, [run.id]);

  // Keep the newest lines in view unless the reader has scrolled up.
  useEffect(() => {
    if (atEnd.current && preRef.current) preRef.current.scrollTop = preRef.current.scrollHeight;
  }, [log]);

  const onScroll = (e) => {
    const { scrollTop, scrollHeight, clientHeight } = e.currentTarget;
    atEnd.current = scrollHeight - scrollTop - clientHeight < 40;
  };

  return (
    <Modal title={title || `${run.job_name} · ${run.dry_run ? 'Dry run' : 'Run'} #${run.id}`} icon={<StatusBadge status={log?.status || run.status} />}
      onClose={onClose} footer={footer} maxWidth={960} bodyStyle={{ padding: 0, display: 'flex', flexDirection: 'column' }}>
      {run.status === 'failed' && (
        <div style={{
          padding: '12px 24px', background: 'var(--error-light)', color: 'var(--error-text)',
          fontFamily: 'var(--font-sans)', fontSize: 13, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere',
        }}>{failureSummary(run)}</div>
      )}
      {summary && log?.status === 'success' && (
        <div role="status" style={{
          padding: '12px 24px', background: 'var(--accent-light)', color: 'var(--accent-text)',
          fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 500,
        }}>{summary(log.content)}</div>
      )}
      {error && <div role="alert" style={{ padding: '12px 24px', color: 'var(--error-text)', fontFamily: 'var(--font-sans)', fontSize: 13 }}>{error}</div>}
      <pre ref={preRef} tabIndex={0} aria-label="Log output" onScroll={onScroll} style={{
        margin: 0, padding: '16px 24px', background: 'var(--bg-code)', minHeight: 120, maxHeight: '60vh',
        fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.6, color: '#CBD5E1',
        overflow: 'auto', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere',
      }}>
        {log ? (log.content || 'This run has no log.') : 'Loading...'}
      </pre>
    </Modal>
  );
}
