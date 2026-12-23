const variants = {
  primary: { background: 'var(--accent)', color: '#fff', border: '1px solid transparent', fontWeight: 600 },
  secondary: { background: 'var(--bg-secondary)', color: 'var(--text-secondary)', border: '1px solid var(--border-input)', fontWeight: 500 },
  danger: { background: 'var(--danger-fill)', color: '#fff', border: '1px solid transparent', fontWeight: 600 },
};

export function Button({ variant = 'primary', style, children, ...props }) {
  return (
    <button type="button" {...props} style={{
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 6,
      padding: '9px 18px', borderRadius: 'var(--radius-md)', whiteSpace: 'nowrap',
      fontFamily: 'var(--font-sans)', fontSize: 14, cursor: 'pointer',
      ...variants[variant], ...(props.disabled ? { opacity: 0.6 } : {}), ...style,
    }}>{children}</button>
  );
}

export function PageHeader({ title, subtitle, children }) {
  return (
    <div class="page-head">
      <div>
        <h1 style={{ fontFamily: 'var(--font-sans)', fontWeight: 700, fontSize: 26, margin: 0, color: 'var(--text-primary)' }}>{title}</h1>
        {subtitle && <p style={{ fontFamily: 'var(--font-sans)', fontSize: 14, color: 'var(--text-muted)', margin: '4px 0 0' }}>{subtitle}</p>}
      </div>
      {children && <div class="page-actions">{children}</div>}
    </div>
  );
}
