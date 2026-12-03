import { useEffect, useState } from 'react';
import { devSettings, setOpenMode } from './api';

type Props = { open: boolean; onClose: () => void; onOpenConsole: () => void };

type State = { open_mode: string; developer: boolean };

// Settings drawer. The open mode is a local preference: "user" keeps the app
// clean, "developer" reveals the workflow/trace/eval/policy tools. Switching is
// one click and takes effect immediately; the backend re-checks the mode per call.
export default function SettingsPanel({ open, onClose, onOpenConsole }: Props) {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setError('');
    devSettings()
      .then((value) => { if (alive) setState({ open_mode: value.open_mode, developer: value.developer }); })
      .catch((reason) => { if (alive) setError(reason instanceof Error ? reason.message : '读取设置失败'); });
    return () => { alive = false; };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  async function choose(mode: string) {
    if (busy || mode === state?.open_mode) return;
    setBusy(true);
    setError('');
    try {
      const result = await setOpenMode(mode);
      setState({ open_mode: result.open_mode, developer: result.developer });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '切换打开方式失败');
    } finally {
      setBusy(false);
    }
  }

  const mode = state?.open_mode;
  const developer = state?.developer ?? false;

  return (
    <div className="settings-overlay" role="dialog" aria-modal="true" aria-label="设置" onClick={onClose}>
      <div className="settings-sheet" onClick={(event) => event.stopPropagation()}>
        <div className="settings-head">
          <h2>设置</h2>
          <button className="settings-close" type="button" onClick={onClose} aria-label="关闭设置">×</button>
        </div>

        {error && <p className="settings-error" role="alert">{error}</p>}

        <section className="settings-group">
          <h3>打开方式</h3>
          <p className="settings-note">默认用用户模式打开，界面保持简单。开发者模式额外提供工作流图、运行轨迹、评测与策略配置，供本人调试使用。</p>
          <label className={`settings-option${mode === 'user' ? ' is-active' : ''}`}>
            <input type="radio" name="open-mode" checked={mode === 'user'} disabled={busy || !state} onChange={() => void choose('user')} />
            <span><strong>用户模式</strong><small>面向日常查房价，界面干净</small></span>
          </label>
          <label className={`settings-option${mode === 'developer' ? ' is-active' : ''}`}>
            <input type="radio" name="open-mode" checked={mode === 'developer'} disabled={busy || !state} onChange={() => void choose('developer')} />
            <span><strong>开发者模式</strong><small>显示开发者工具与调试入口</small></span>
          </label>
        </section>

        {developer && (
          <section className="settings-group">
            <h3>开发者工具</h3>
            <button className="settings-console-btn" type="button" onClick={onOpenConsole}>
              打开开发者控制台 →
            </button>
            <p className="settings-note">用可视化面板查看工作流、运行轨迹、评测指标与容错策略，无需看懂原始数据。</p>
          </section>
        )}

        <p className="settings-foot">切换后立即生效；如页面未刷新，重新打开应用即可。</p>
      </div>
    </div>
  );
}
