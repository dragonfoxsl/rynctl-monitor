import { useLayoutEffect, useRef } from 'preact/hooks';
import { Icon } from '../lib/icons';

const FOCUSABLE = 'a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex]:not([tabindex="-1"])';

// Open dialogs, topmost last. Only the topmost one reacts to the keyboard, so
// Escape in a file browser does not also close the job form behind it.
const stack = [];

/**
 * Accessible modal dialog: role=dialog + aria-modal, Escape and backdrop
 * dismissal, focus-on-open, focus-return on close, and a Tab focus trap.
 * Focus starts on the element marked data-autofocus, or on the dialog itself.
 */
export function Modal({ title, icon, onClose, children, footer, maxWidth = 440, zIndex = 1000, bodyStyle }) {
  const panelRef = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  // useLayoutEffect so focus management and the Escape/Tab-trap listener are
  // applied synchronously in the same commit that renders the dialog, before
  // it can be observed/interacted with.
  useLayoutEffect(() => {
    const opener = document.activeElement;
    const panel = panelRef.current;
    stack.push(panel);
    document.body.style.overflow = 'hidden';
    (panel.querySelector('[data-autofocus]') || panel).focus();

    const onKey = (e) => {
      if (stack.at(-1) !== panel) return;
      // Later listeners must not see the dialog below as topmost for this same key press.
      if (e.key === 'Escape') { e.stopImmediatePropagation(); closeRef.current(); return; }
      if (e.key !== 'Tab') return;
      const items = Array.from(panel.querySelectorAll(FOCUSABLE)).filter(n => n.offsetParent !== null);
      if (items.length === 0) { e.preventDefault(); return; }
      const first = items[0];
      const last = items.at(-1);
      const active = document.activeElement;
      if (!panel.contains(active) || (e.shiftKey && (active === first || active === panel))) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      } else if (!e.shiftKey && active === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      stack.splice(stack.indexOf(panel), 1);
      if (stack.length === 0) document.body.style.overflow = '';
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
      style={{
        position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.5)', backdropFilter: 'blur(4px)',
        zIndex, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16,
      }}
    >
      <div ref={panelRef} tabIndex={-1} style={{
        background: 'var(--bg-secondary)', border: '1px solid var(--border-primary)',
        borderRadius: 'var(--radius-lg)', width: '100%', maxWidth, outline: 'none', overflow: 'hidden',
        maxHeight: '100%', display: 'flex', flexDirection: 'column',
        animation: 'slideUp .2s ease', boxShadow: 'var(--shadow-lg)',
      }}>
        <div style={{
          padding: '16px 24px', borderBottom: '1px solid var(--border-primary)',
          display: 'flex', alignItems: 'center', gap: 10,
        }}>
          {icon}
          <span style={{ flex: 1, minWidth: 0, overflowWrap: 'anywhere', fontFamily: 'var(--font-sans)', fontSize: 16, color: 'var(--text-primary)', fontWeight: 600 }}>{title}</span>
          <button type="button" class="icon-button" onClick={onClose} aria-label="Close dialog" style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}>
            <Icon name="x" />
          </button>
        </div>
        <div style={{ padding: 24, overflowY: 'auto', ...bodyStyle }}>{children}</div>
        {footer && (
          <div style={{
            padding: '16px 24px', borderTop: '1px solid var(--border-primary)',
            display: 'flex', justifyContent: 'flex-end', flexWrap: 'wrap', gap: 10,
          }}>{footer}</div>
        )}
      </div>
    </div>
  );
}
