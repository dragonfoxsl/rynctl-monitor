import { leaveForm, modal } from '../lib/store';
import { CreateJob } from '../pages/CreateJob';
import { Modal } from './Modal';

/**
 * JobModal — thin wrapper that renders CreateJob inside a dialog for editing,
 * cloning, or viewing a job. New job creation uses the full-page CreateJob.
 */
export function JobModal({ job, readOnly, onSaved }) {
  const close = () => leaveForm(() => { modal.value = null; });
  const title = readOnly ? 'View Job' : job.id ? 'Edit Job' : 'Clone Job';
  return (
    <Modal title={title} onClose={close} maxWidth={1100} bodyStyle={{ background: 'var(--bg-primary)' }}>
      <CreateJob job={job} readOnly={readOnly} onClose={close} onSaved={() => { modal.value = null; onSaved(); }} />
    </Modal>
  );
}
