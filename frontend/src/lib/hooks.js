import { useEffect, useRef } from 'preact/hooks';

/** Call `refresh` on an interval while the tab is visible, and again when it becomes visible. */
export function usePolling(refresh, ms) {
  const latest = useRef(refresh);
  latest.current = refresh;
  useEffect(() => {
    const run = () => { if (!document.hidden) latest.current(); };
    const timer = setInterval(run, ms);
    document.addEventListener('visibilitychange', run);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', run);
    };
  }, [ms]);
}
