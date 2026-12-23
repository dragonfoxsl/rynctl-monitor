import { confirmDialog } from '../lib/store';
import { Icon } from '../lib/icons';
import { Button } from './Button';
import { Modal } from './Modal';

const warningIcon = (
  <span style={{
    width: 32, height: 32, borderRadius: 'var(--radius-md)', flexShrink: 0,
    background: 'var(--warning-light)', color: 'var(--warning-text)',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
  }}>
    <Icon name="warning" size={16} />
  </span>
);

export function ConfirmDialog() {
  const d = confirmDialog.value;
  if (!d) return null;

  const close = () => { confirmDialog.value = null; };
  // Close first: the action may open another dialog.
  const confirm = () => { close(); d.onConfirm(); };

  return (
    <Modal title={d.title} icon={warningIcon} onClose={close} maxWidth={420} zIndex={2000} footer={
      <>
        <Button variant="secondary" onClick={close} data-autofocus>Cancel</Button>
        <Button variant="danger" onClick={confirm}>{d.confirmLabel}</Button>
      </>
    }>
      <p style={{
        fontFamily: 'var(--font-sans)', fontSize: 14, color: 'var(--text-secondary)',
        margin: 0, lineHeight: 1.6, overflowWrap: 'anywhere',
      }}>{d.message}</p>
    </Modal>
  );
}
