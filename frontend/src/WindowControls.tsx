import { useEffect, useState } from 'react';

type PywebviewApi = {
  minimize?: () => Promise<boolean> | boolean;
  toggle_maximize?: () => Promise<boolean> | boolean;
  close?: () => Promise<boolean> | boolean;
};

declare global {
  interface Window {
    pywebview?: { api?: PywebviewApi };
  }
}

/**
 * Window buttons for the frameless desktop shell. They only appear when the
 * page is running inside the native pywebview window (the plain browser has
 * no window.pywebview); in a normal browser they render nothing.
 */
export default function WindowControls() {
  const [api, setApi] = useState<PywebviewApi | null>(null);

  useEffect(() => {
    let found = false;
    const detect = () => {
      const candidate = window.pywebview?.api;
      if (candidate && (candidate.minimize || candidate.close)) {
        found = true;
        setApi(candidate);
      }
      return found;
    };
    if (detect()) return;
    window.addEventListener('pywebviewready', detect);
    // pywebview may inject the api object before React mounts, or slightly after
    // the ready event; poll briefly so the controls appear reliably in the shell.
    const timer = window.setInterval(() => {
      if (detect()) window.clearInterval(timer);
    }, 150);
    const stop = window.setTimeout(() => window.clearInterval(timer), 8000);
    return () => {
      window.removeEventListener('pywebviewready', detect);
      window.clearInterval(timer);
      window.clearTimeout(stop);
    };
  }, []);

  if (!api) return null;

  return (
    <div className="window-controls" aria-label="窗口控制">
      <button type="button" className="win-btn" aria-label="最小化" title="最小化"
        onClick={() => { void api.minimize?.(); }}>—</button>
      <button type="button" className="win-btn" aria-label="最大化" title="最大化/还原"
        onClick={() => { void api.toggle_maximize?.(); }}>▢</button>
      <button type="button" className="win-btn win-close" aria-label="关闭" title="关闭窗口"
        onClick={() => { void api.close?.(); }}>✕</button>
    </div>
  );
}
