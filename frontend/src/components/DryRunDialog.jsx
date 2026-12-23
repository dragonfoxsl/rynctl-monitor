import { useEffect, useState } from 'preact/hooks';
import { api } from '../lib/api';
import { formatBytes, formatNumber } from '../lib/utils';
import { Button } from './Button';
import { LogDialog } from './LogDialog';
import { Modal } from './Modal';
import { showToast } from './Toast';

/** "1 file", "2,000 files" */
const files = (count) => `${formatNumber(count)} file${count === 1 ? '' : 's'}`;

/** What the finished dry run found, from its totals and rsync's own count of deletions. */
function describe(run, log) {
  const deleted = Number((log.match(/^Number of deleted files: ([\d,]+)/m)?.[1] || '0').replace(/,/g, ''));
  const found = [
    run.files_transferred > 0 && `copy ${files(run.files_transferred)} (${formatBytes(run.bytes_transferred)})`,
    deleted > 0 && `delete ${files(deleted)}`,
  ].filter(Boolean).join(' and ');
  return `${found ? `A real run would ${found}.` : 'A real run would not copy or delete any files.'} Nothing has been changed.`;
}

/** Follows the dry run of a job, which is its first run with an id above `after`. */
export function DryRunDialog({ job, after, onRun, onClose }) {
  const [run, setRun] = useState(null);

  useEffect(() => {
    let timer;
    let open = true;
    const load = async () => {
      let found = null;
      try {
        found = (await api('GET', `/api/jobs/${job.id}/runs`)).filter(r => r.id > after && r.dry_run).at(-1);
      } catch (err) {
        if (!open) return;
        showToast(err.message, 'error');
        if (err.status === 404) return;
      }
      if (!open) return;
      if (found) setRun(found);
      if (!found || found.status === 'running') timer = setTimeout(load, 1000);
    };
    load();
    return () => { open = false; clearTimeout(timer); };
  }, [job.id, after]);

  const title = `Dry run of ${job.name}`;
  if (!run) {
    return (
      <Modal title={title} onClose={onClose}>
        <p role="status" style={{ margin: 0, fontFamily: 'var(--font-sans)', fontSize: 14, color: 'var(--text-secondary)' }}>
          Waiting to start. If other jobs are running, this begins when one of them ends.
        </p>
      </Modal>
    );
  }
  return (
    <LogDialog run={run} title={title} onClose={onClose}
      summary={run.status === 'success' ? (log) => describe(run, log) : undefined}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose}>Close</Button>
          {run.status === 'success' && <Button onClick={onRun}>Run Job Now</Button>}
        </>
      )} />
  );
}
