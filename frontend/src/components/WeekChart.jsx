import { useState } from 'preact/hooks';
import { formatBytes } from '../lib/utils';

const PLOT_HEIGHT = 150;
const SERIES = [
  { key: 'failed', label: 'Failed', color: 'var(--chart-failed)' },
  { key: 'successful', label: 'Successful', color: 'var(--chart-success)' },
];

// "2026-12-23" is a calendar day on the server, so format it without shifting zones.
const formatDay = (day, options) => new Date(`${day}T00:00:00Z`).toLocaleDateString('en-GB', { timeZone: 'UTC', ...options });

/** Runs per day for the last week, split into successful and failed. */
export function WeekChart({ days }) {
  const [active, setActive] = useState(null);
  const max = Math.max(1, ...days.map(d => d.successful + d.failed));
  const text = { fontFamily: 'var(--font-sans)', fontSize: 12, color: 'var(--text-muted)' };

  return (
    <figure style={{ margin: 0 }}>
      <div style={{ display: 'flex', gap: 16, marginBottom: 12 }}>
        {SERIES.map(s => (
          <span key={s.key} style={{ ...text, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <span style={{ width: 10, height: 10, borderRadius: 2, background: s.color }} /> {s.label}
          </span>
        ))}
      </div>
      <div aria-hidden="true" style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
        {days.map((d, i) => (
          <div key={d.day} onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)} onClick={() => setActive(i)}
            style={{ position: 'relative', textAlign: 'center', borderRadius: 'var(--radius-sm)', background: active === i ? 'var(--bg-hover)' : 'transparent' }}>
            <div style={{ height: PLOT_HEIGHT + 24, borderBottom: '1px solid var(--border-input)', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', alignItems: 'center', gap: 2 }}>
              <span style={{ ...text, color: 'var(--text-secondary)' }}>{d.successful + d.failed || ''}</span>
              {SERIES.filter(s => d[s.key] > 0).map((s, n) => (
                <div key={s.key} style={{
                  width: '50%', maxWidth: 32, minHeight: 3, height: (d[s.key] / max) * (PLOT_HEIGHT - 4),
                  background: s.color, borderRadius: n === 0 ? '4px 4px 0 0' : 0,
                }} />
              ))}
            </div>
            <div style={{ ...text, padding: '6px 0' }}>{formatDay(d.day, { weekday: 'short' })}</div>
            {active === i && (
              <div style={{
                ...text, position: 'absolute', bottom: '100%', zIndex: 5, whiteSpace: 'nowrap', pointerEvents: 'none',
                // Keep the first and last tooltips inside the card.
                ...(i < 2 ? { left: 0 } : i > 4 ? { right: 0 } : { left: '50%', transform: 'translateX(-50%)' }),
                padding: '8px 12px', textAlign: 'left', lineHeight: 1.6, background: 'var(--bg-secondary)',
                border: '1px solid var(--border-input)', borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-lg)',
              }}>
                <strong style={{ color: 'var(--text-primary)' }}>{formatDay(d.day, { weekday: 'long', day: 'numeric', month: 'short' })}</strong>
                <div>{d.successful} successful, {d.failed} failed</div>
                <div>{formatBytes(d.data_transferred)} transferred</div>
              </div>
            )}
          </div>
        ))}
      </div>
      <div class="sr-only"><table>
        <caption>Runs per day</caption>
        <thead><tr><th>Day</th><th>Successful</th><th>Failed</th><th>Data</th></tr></thead>
        <tbody>
          {days.map(d => <tr key={d.day}><td>{d.day}</td><td>{d.successful}</td><td>{d.failed}</td><td>{formatBytes(d.data_transferred)}</td></tr>)}
        </tbody>
      </table></div>
    </figure>
  );
}
