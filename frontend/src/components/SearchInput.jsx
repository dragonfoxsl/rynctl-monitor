import { Icon } from '../lib/icons';

export function SearchInput({ value, onInput, placeholder }) {
  return (
    <div class="search">
      <span style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }}>
        <Icon name="search" />
      </span>
      <input type="search" value={value} onInput={e => onInput(e.target.value)} placeholder={placeholder} aria-label={placeholder.replace('...', '')}
        style={{
          width: '100%', padding: '9px 14px 9px 38px', background: 'var(--bg-input)',
          border: '1px solid var(--border-input)', borderRadius: 'var(--radius-md)',
          color: 'var(--text-primary)', fontFamily: 'var(--font-sans)', fontSize: 13,
        }} />
    </div>
  );
}
