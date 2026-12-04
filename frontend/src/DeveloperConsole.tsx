import { useEffect, useState } from 'react';
import { devWorkflow, devTraces, devTrace, devMetrics, devPolicy, saveDevPolicy, resetDevPolicy,
  devEvaluations, devEvaluation, devEvaluationCompare, devEvaluationExportUrl } from './api';
import type { DevWorkflow, DevTraceRun, DevMetrics, DevPolicy, DevPolicyPatch,
  DevEvalReports, DevEvalReport, DevEvalCompare } from './api';

type Props = { open: boolean; onClose: () => void };
type Tab = 'workflow' | 'traces' | 'metrics' | 'evaluations' | 'policy';

const TABS: { id: Tab; label: string }[] = [
  { id: 'workflow', label: '工作流' },
  { id: 'traces', label: '运行轨迹' },
  { id: 'metrics', label: '运行评测' },
  { id: 'evaluations', label: '评测报告' },
  { id: 'policy', label: '策略配置' },
];

const KIND_LABEL: Record<string, string> = { llm: '大模型', pure: '纯规则', tool: '外部工具', guard: '护栏' };
const NODE_LABEL: Record<string, string> = {
  interpret: '条件抽取', route: '地点类型路由', parallel_recall: '多源并行召回',
  quotes: '报价预算', travel: '路线评估', decide: '确定性决策', guard: '回环安全护栏',
};
const PHASE_LABEL: Record<string, string> = {
  enter: '开始', exit: '完成', source: '上游来源', error: '出错', attempt: '尝试',
};
const STATUS_LABEL: Record<string, string> = {
  complete: '完成', partial: '部分完成', cancelled: '已取消', done: '完成',
  unavailable: '不可用', expired: '超时', error: '出错', empty: '空',
};

function formatTime(epoch: number | null | undefined): string {
  if (!epoch) return '';
  const date = new Date(epoch * 1000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function asText(value: number | boolean | undefined) {
  if (typeof value === 'boolean') return value ? '通过' : '未通过';
  if (typeof value === 'number') return `${(value * 100).toFixed(1)}%`;
  return '—';
}

function metricText(value: unknown): string {
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(4);
  if (typeof value === 'string') return value;
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  return '—';
}

function eventLines(run: DevTraceRun): { name: string; status: string; detail: string }[] {
  const raw = run.events ?? run.spans ?? [];
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => {
    const record = (item ?? {}) as Record<string, unknown>;
    const nodeKey = String(record.node ?? record.name ?? record.span ?? '');
    const name = NODE_LABEL[nodeKey] ?? nodeKey ?? '步骤';
    const phaseKey = String(record.phase ?? record.status ?? record.state ?? '');
    const status = PHASE_LABEL[phaseKey] ?? (STATUS_LABEL[phaseKey] ?? phaseKey);
    const parts: string[] = [];
    if (typeof record.source === 'string') parts.push(record.source);
    if (typeof record.http_used === 'number') parts.push(`${record.http_used} 次请求`);
    if (typeof record.elapsed_ms === 'number') parts.push(`${record.elapsed_ms} 毫秒`);
    else if (typeof record.duration_ms === 'number') parts.push(`${record.duration_ms} 毫秒`);
    if (typeof record.status === 'string' && STATUS_LABEL[record.status]) parts.push(STATUS_LABEL[record.status]);
    if (typeof record.reason === 'string') parts.push(record.reason);
    if (typeof record.error === 'string') parts.push(record.error);
    return { name, status, detail: parts.join(' · ') };
  });
}

const clonePolicy = (value: unknown): Record<string, Record<string, number | boolean>> =>
  JSON.parse(JSON.stringify(value ?? {}));

export default function DeveloperConsole({ open, onClose }: Props) {
  const [tab, setTab] = useState<Tab>('workflow');
  const [workflow, setWorkflow] = useState<DevWorkflow | null>(null);
  const [traces, setTraces] = useState<DevTraceRun[] | null>(null);
  const [metrics, setMetrics] = useState<DevMetrics | null>(null);
  const [policy, setPolicy] = useState<DevPolicy | null>(null);
  const [policyDraft, setPolicyDraft] = useState<Record<string, Record<string, number | boolean>> | null>(null);
  const [policyMsg, setPolicyMsg] = useState('');
  const [policyNotes, setPolicyNotes] = useState<string[]>([]);
  const [policyBusy, setPolicyBusy] = useState(false);
  const [selectedRun, setSelectedRun] = useState<DevTraceRun | null>(null);
  const [evalReports, setEvalReports] = useState<DevEvalReports | null>(null);
  const [evalDetail, setEvalDetail] = useState<DevEvalReport | null>(null);
  const [evalSelected, setEvalSelected] = useState('');
  const [compareA, setCompareA] = useState('');
  const [compareB, setCompareB] = useState('');
  const [compareResult, setCompareResult] = useState<DevEvalCompare | null>(null);
  const [evalMsg, setEvalMsg] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    setError('');
    setLoading(true);
    const load = async () => {
      try {
        if (tab === 'workflow' && !workflow) setWorkflow(await devWorkflow());
        if (tab === 'traces' && !traces) setTraces((await devTraces()).runs);
        if (tab === 'metrics' && !metrics) setMetrics(await devMetrics());
        if (tab === 'policy' && !policy) {
          const p = await devPolicy();
          setPolicy(p);
          setPolicyDraft(clonePolicy(p.effective));
        }
        if (tab === 'policy' && !metrics) setMetrics(await devMetrics());
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : '读取数据失败');
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, [open, tab, workflow, traces, metrics, policy]);

  async function openRun(runId: string) {
    setError('');
    try {
      setSelectedRun(await devTrace(runId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '读取运行轨迹失败');
    }
  }

  function setPolicyField(group: string, key: string, value: number | boolean) {
    setPolicyDraft((prev) => (prev ? { ...prev, [group]: { ...prev[group], [key]: value } } : prev));
    setPolicyMsg('');
  }

  async function savePolicy() {
    if (!policyDraft) return;
    setPolicyBusy(true);
    setPolicyMsg('');
    try {
      const next = await saveDevPolicy(policyDraft as DevPolicyPatch);
      setPolicy(next);
      setPolicyDraft(clonePolicy(next.effective));
      setPolicyMsg('已保存并生效。');
      if (metrics) setMetrics(await devMetrics());
    } catch (reason) {
      setPolicyMsg(reason instanceof Error ? reason.message : '保存失败');
    } finally {
      setPolicyBusy(false);
    }
  }

  async function resetPolicy() {
    setPolicyBusy(true);
    setPolicyMsg('');
    try {
      const next = await resetDevPolicy();
      setPolicy(next);
      setPolicyDraft(clonePolicy(next.effective));
      setPolicyNotes([]);
      setPolicyMsg('已恢复默认策略。');
      if (metrics) setMetrics(await devMetrics());
    } catch (reason) {
      setPolicyMsg(reason instanceof Error ? reason.message : '恢复失败');
    } finally {
      setPolicyBusy(false);
    }
  }

  function suggestPolicy() {
    if (!metrics || !policyDraft) return;
    const e = metrics.end_to_end;
    const notes: string[] = [];
    const retry: Record<string, number | boolean> = { ...policyDraft.retry };
    const degradation: Record<string, number | boolean> = { ...policyDraft.degradation };
    const degraded = Number(e.degraded_rate ?? 0);
    const attempts = Number(policyDraft.retry.attempts ?? 2);
    const backoff = Number(policyDraft.retry.backoff_ms ?? 0);
    if (degraded > 0.5) {
      retry.attempts = Math.min(5, Math.max(3, attempts));
      retry.backoff_ms = Math.max(backoff, 500);
      notes.push(`降级率 ${(degraded * 100).toFixed(1)}% 偏高：重试 ${attempts}→${retry.attempts} 次，退避 ${backoff}→${retry.backoff_ms} ms`);
    } else if (degraded > 0.2) {
      retry.attempts = Math.min(5, Math.max(2, attempts));
      retry.backoff_ms = Math.max(backoff, 250);
      notes.push(`降级率 ${(degraded * 100).toFixed(1)}% 中等：重试 ${attempts}→${retry.attempts} 次，退避 ${backoff}→${retry.backoff_ms} ms`);
    } else {
      if (attempts > 2) { retry.attempts = 2; notes.push(`降级率 ${(degraded * 100).toFixed(1)}% 较低：重试 ${attempts}→2 次以节省调用`); }
      if (backoff > 0) { retry.backoff_ms = 0; notes.push('退避归零，减少等待'); }
    }
    if (e.decision_determinism === false) notes.push('决策确定性异常：先固定排序输入再复测，不建议靠重试掩盖');
    if (Number(e.recall_coverage ?? 1) < 0.9 && !policyDraft.degradation.allow_partial) {
      degradation.allow_partial = true;
      notes.push('召回覆盖偏低且当前不允许部分降级：建议允许部分降级');
    }
    if (notes.length === 0) notes.push('当前指标健康，建议维持现有策略。');
    setPolicyDraft({ ...policyDraft, retry, degradation });
    setPolicyNotes(notes);
    setPolicyMsg('');
  }

  useEffect(() => {
    if (!open || tab !== 'evaluations' || evalReports) return;
    let active = true;
    setError('');
    setLoading(true);
    (async () => {
      try {
        const data = await devEvaluations();
        if (active) setEvalReports(data);
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : '读取评测报告失败');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [open, tab, evalReports]);

  async function openEvaluation(id: string) {
    setError('');
    setEvalMsg('');
    try {
      setEvalDetail(await devEvaluation(id));
      setEvalSelected(id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '读取评测报告失败');
    }
  }

  async function runCompare() {
    if (!compareA || !compareB) { setEvalMsg('请先选择两份报告再比较。'); return; }
    setEvalMsg('');
    try {
      setCompareResult(await devEvaluationCompare(compareA, compareB));
    } catch (reason) {
      setCompareResult(null);
      setEvalMsg(reason instanceof Error ? reason.message : '比较失败');
    }
  }

  if (!open) return null;

  return (
    <div className="devconsole-overlay" role="dialog" aria-modal="true" aria-label="开发者控制台" onClick={onClose}>
      <div className="devconsole" onClick={(event) => event.stopPropagation()}>
        <div className="devconsole-head">
          <div>
            <span className="devconsole-kicker">开发者模式</span>
            <h2>可观测工作台</h2>
          </div>
          <button className="settings-close" type="button" onClick={onClose} aria-label="关闭开发者控制台">×</button>
        </div>

        <div className="devconsole-tabs" role="tablist">
          {TABS.map((item) => (
            <button key={item.id} type="button" role="tab" aria-selected={tab === item.id}
              className={`devconsole-tab${tab === item.id ? ' is-active' : ''}`} onClick={() => { setTab(item.id); setSelectedRun(null); }}>
              {item.label}
            </button>
          ))}
        </div>

        {error && <p className="settings-error" role="alert">{error}</p>}
        {loading && <p className="devconsole-note">正在读取…</p>}

        <div className="devconsole-body">
          {tab === 'workflow' && workflow && (
            <div className="devconsole-stack">
              <div className="devconsole-summary">
                <div><strong>{workflow.nodes.length}</strong><small>节点</small></div>
                <div><strong>{workflow.edges.length}</strong><small>连线</small></div>
                <div><strong>{workflow.engine.compiled ? '已编译' : '未编译'}</strong><small>{workflow.engine.name} {workflow.engine.version}</small></div>
              </div>
              <p className="devconsole-note">一次查询会依次经过下列节点；「修复回环」表示条件抽取不合格时会原地重试一次。</p>
              <ol className="devflow">
                {workflow.nodes.map((node) => (
                  <li key={node.id} className="devflow-node">
                    <span className={`devflow-kind kind-${node.kind}`}>{KIND_LABEL[node.kind] ?? node.kind}</span>
                    <div><strong>{node.label}</strong><small>{node.description}</small></div>
                  </li>
                ))}
              </ol>
              <div className="devconsole-subhead">连线</div>
              <ul className="devflow-edges">
                {workflow.edges.map((edge, index) => (
                  <li key={index}>
                    <span>{edge.source}</span><span aria-hidden="true">→</span><span>{edge.target}</span>
                    <em>{edge.label}</em>
                  </li>
                ))}
              </ul>
              <details className="devconsole-details"><summary>查看 Mermaid 流程图源码</summary><pre>{workflow.engine.mermaid}</pre></details>
            </div>
          )}

          {tab === 'traces' && traces && (
            <div className="devconsole-stack">
              <div className="devtrace-toolbar">
                <span className="devconsole-note">共 {traces.length} 次运行记录</span>
                <button className="devconsole-back" type="button" onClick={() => { setTraces(null); setSelectedRun(null); }}>↻ 刷新</button>
              </div>
              {traces.length === 0 && <p className="devconsole-note">还没有运行记录。在首页执行一次搜索后回到这里，就能看到每个节点的耗时与状态。</p>}
              {!selectedRun && traces.length > 0 && (
                <ul className="devtrace-list">
                  {traces.map((run) => (
                    <li key={run.run_id}>
                      <button type="button" onClick={() => void openRun(run.run_id)}>
                        <span className="devtrace-id">
                          {run.label ?? '运行'}{run.place_type ? ` · ${run.place_type}` : ''}
                        </span>
                        <span className="devtrace-meta">
                          {STATUS_LABEL[String(run.status ?? '')] ?? run.status ?? '已记录'}
                          {run.event_count ? ` · ${run.event_count} 项` : ''}
                          {formatTime(run.started_at) ? ` · ${formatTime(run.started_at)}` : ''}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {selectedRun && (
                <div className="devtrace-detail">
                  <button className="devconsole-back" type="button" onClick={() => setSelectedRun(null)}>← 返回列表</button>
                  <h3>{selectedRun.label ?? selectedRun.run_id}{formatTime(selectedRun.started_at) ? ` · ${formatTime(selectedRun.started_at)}` : ''}</h3>
                  {eventLines(selectedRun).length === 0 && <p className="devconsole-note">该次运行暂无可展开的节点事件。</p>}
                  <ol className="devtrace-events">
                    {eventLines(selectedRun).map((line, index) => (
                      <li key={index}><span className="devtrace-dot" aria-hidden="true" /><div><strong>{line.name}</strong>{line.status && <em>{line.status}</em>}{line.detail && <small>{line.detail}</small>}</div></li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
          )}

          {tab === 'metrics' && metrics && (
            <div className="devconsole-stack">
              <div className="devmetric-cards">
                <div className="devmetric-card"><small>条件抽取准确率</small><strong>{asText(metrics.end_to_end.interpret_accuracy)}</strong></div>
                <div className="devmetric-card"><small>多源召回覆盖</small><strong>{asText(metrics.end_to_end.recall_coverage)}</strong></div>
                <div className="devmetric-card"><small>降级率</small><strong>{asText(metrics.end_to_end.degraded_rate)}</strong></div>
                <div className="devmetric-card"><small>决策确定性</small><strong>{asText(metrics.end_to_end.decision_determinism)}</strong></div>
                <div className="devmetric-card"><small>条件完整率</small><strong>{asText(metrics.end_to_end.condition_complete_rate)}</strong></div>
              </div>
              <p className="devconsole-note">基于 {metrics.cases} 条离线样本（{metrics.source}），不触发任何真实供应商请求。</p>
              <table className="devmetric-table">
                <thead><tr><th>节点</th><th>调用</th><th>成功</th><th>错误</th><th>降级</th><th>平均耗时</th></tr></thead>
                <tbody>
                  {metrics.node_metrics.map((node) => (
                    <tr key={node.node}>
                      <td>{node.node}</td><td>{node.calls}</td><td>{node.ok}</td><td>{node.errors}</td><td>{node.degraded}</td><td>{node.avg_ms.toFixed(2)} 毫秒</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'evaluations' && (
            <div className="devconsole-stack">
              {!evalReports && !evalDetail && <p className="devconsole-note">正在读取评测报告…</p>}
              {evalReports && evalReports.reports.length === 0 && !evalDetail && (
                <p className="devconsole-note">尚未生成评测报告。可在离线环境运行 <code>scripts/evaluation/run_offline_eval.py</code> 生成后刷新；此页面不触发真实模型或网络。</p>
              )}
              {evalReports && evalReports.reports.length > 0 && !evalDetail && (
                <>
                  <p className="devconsole-note">共 {evalReports.count} 份已验证报告（目录 {evalReports.root}）；真实调用固定为 0，无效文件会被拒绝展示。</p>
                  <table className="devmetric-table">
                    <thead><tr><th>报告</th><th>类型 / 版本</th><th>模式</th><th>样本</th><th>失败</th><th>真实/模拟</th><th>主要指标</th><th>导出</th></tr></thead>
                    <tbody>
                      {evalReports.reports.map((rep) => (
                        <tr key={rep.id}>
                          <td>
                            {rep.id}
                            {rep.valid === false ? <em>（无效：{rep.reason}）</em>
                              : <button className="devconsole-back" type="button" onClick={() => void openEvaluation(rep.id)}>查看</button>}
                          </td>
                          <td>{rep.kind ?? '—'}<br /><small>{rep.dataset_version ?? ''}{rep.split ? ` / ${rep.split}` : ''}</small></td>
                          <td>{rep.mode ?? '—'}<br /><small>{rep.interpreter_id ?? ''}</small></td>
                          <td>{rep.n_samples ?? '—'}</td>
                          <td>{rep.n_failures ?? '—'}</td>
                          <td>{rep.real_calls ?? 0} / {rep.fake_calls ?? 0}</td>
                          <td>
                            {rep.headline && Object.keys(rep.headline).length > 0
                              ? Object.entries(rep.headline).map(([key, value]) => (
                                <div key={key}><small>{key}</small> {metricText(value)}</div>
                              ))
                              : '—'}
                          </td>
                          <td>
                            {rep.valid !== false && (
                              <>
                                <a className="devconsole-back" href={devEvaluationExportUrl(rep.id, 'json')} download>JSON</a>{' '}
                                <a className="devconsole-back" href={devEvaluationExportUrl(rep.id, 'csv')} download>CSV</a>
                              </>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="devconsole-subhead">版本对照</div>
                  <div className="policy-toolbar">
                    <select className="policy-input" value={compareA} onChange={(event) => setCompareA(event.target.value)}>
                      <option value="">报告 A</option>
                      {evalReports.reports.filter((rep) => rep.valid !== false).map((rep) => <option key={rep.id} value={rep.id}>{rep.id}</option>)}
                    </select>
                    <select className="policy-input" value={compareB} onChange={(event) => setCompareB(event.target.value)}>
                      <option value="">报告 B</option>
                      {evalReports.reports.filter((rep) => rep.valid !== false).map((rep) => <option key={rep.id} value={rep.id}>{rep.id}</option>)}
                    </select>
                    <button className="policy-secondary" type="button" onClick={() => void runCompare()}>比较</button>
                  </div>
                  {evalMsg && <p className="settings-error" role="alert">{evalMsg}</p>}
                  {compareResult && (compareResult.comparable ? (
                    <div className="devconsole-note">
                      <p>可比报告，共 {compareResult.n_changed ?? 0} 条样本发生变化。</p>
                      {compareResult.metric_deltas && Object.keys(compareResult.metric_deltas).length > 0 && (
                        <table className="devmetric-table">
                          <thead><tr><th>指标</th><th>差值</th></tr></thead>
                          <tbody>
                            {Object.entries(compareResult.metric_deltas).map(([key, value]) => (
                              <tr key={key}><td>{key}</td><td>{metricText(value)}</td></tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                  ) : (
                    <p className="settings-error" role="alert">不可比：{compareResult.reason ?? '条件不一致'}</p>
                  ))}
                </>
              )}
              {evalDetail && (
                <div className="devconsole-stack">
                  <button className="devconsole-back" type="button" onClick={() => { setEvalDetail(null); setEvalSelected(''); }}>← 返回报告列表</button>
                  <h3>{evalSelected}</h3>
                  <p className="devconsole-note">
                    {String(evalDetail.config.dataset_kind)} / {String(evalDetail.config.dataset_version)} · split {String(evalDetail.config.split ?? '—')} · {String(evalDetail.config.mode)} · 真实 {evalDetail.real_calls ?? 0} / 模拟 {evalDetail.fake_calls ?? 0}
                  </p>
                  <div className="devconsole-subhead">指标</div>
                  <table className="devmetric-table">
                    <thead><tr><th>指标</th><th>数值</th></tr></thead>
                    <tbody>
                      {Object.entries(evalDetail.metrics).filter(([, value]) => value === null || typeof value !== 'object').map(([key, value]) => (
                        <tr key={key}><td>{key}</td><td>{metricText(value)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  {Object.entries(evalDetail.metrics).filter(([, value]) => value !== null && typeof value === 'object').map(([key, value]) => (
                    <details className="devconsole-details" key={key}><summary>{key}（明细）</summary><pre>{JSON.stringify(value, null, 2)}</pre></details>
                  ))}
                  <div className="devconsole-subhead">失败样本（预期 / 实际 / 原因）</div>
                  {evalDetail.sample_results.filter((sample) => sample.status && sample.status !== 'ok').length === 0 && (
                    <p className="devconsole-note">本次没有失败样本。</p>
                  )}
                  <ol className="devtrace-events">
                    {evalDetail.sample_results.filter((sample) => sample.status && sample.status !== 'ok').map((sample) => (
                      <li key={String(sample.case_id)}>
                        <div>
                          <strong>{sample.case_id}</strong><em>{sample.status}</em>
                          <small>{sample.error ?? ''}</small>
                          <details className="devconsole-details"><summary>预期 / 实际</summary>
                            <pre>{JSON.stringify({ expected: sample.expected, predicted: sample.predicted }, null, 2)}</pre>
                          </details>
                        </div>
                      </li>
                    ))}
                  </ol>
                  {evalDetail.limitations && evalDetail.limitations.length > 0 && (
                    <>
                      <div className="devconsole-subhead">口径限制</div>
                      <ul className="policy-advice">{evalDetail.limitations.map((line) => <li key={line}>{line}</li>)}</ul>
                    </>
                  )}
                  <div className="policy-toolbar">
                    <a className="devconsole-back" href={devEvaluationExportUrl(evalSelected, 'json')} download>导出 JSON</a>{' '}
                    <a className="devconsole-back" href={devEvaluationExportUrl(evalSelected, 'csv')} download>导出 CSV</a>
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === 'policy' && policy && policyDraft && (
            <div className="devconsole-stack">
              <p className="devconsole-note">当前策略可直接手动调整并保存，保存后立即用于故障重试、幂等与降级（默认值即原有行为）。</p>
              <div className="policy-status">
                <span className={`policy-badge${policy.source === 'file' ? ' is-custom' : ''}`}>
                  {policy.source === 'file' ? '已自定义' : '默认值'}
                </span>
                {metrics?.resilience && (
                  <span className="devconsole-note">
                    故障演练：瞬时故障{metrics.resilience.transient.ok ? '可恢复' : '未恢复'}（额外重试 {metrics.resilience.transient.retries} 次）；
                    硬故障补偿 {metrics.resilience.hard_failure.compensations.length} 个节点
                  </span>
                )}
              </div>
              <table className="devmetric-table">
                <thead><tr><th>分组</th><th>参数</th><th>当前值（可编辑）</th><th>默认值</th></tr></thead>
                <tbody>
                  {Object.keys(policyDraft).flatMap((group) =>
                    Object.keys(policyDraft[group]).map((key) => {
                      const value = policyDraft[group][key];
                      const def = policy.default[group]?.[key];
                      return (
                        <tr key={`${group}.${key}`}>
                          <td>{group}</td><td>{key}</td>
                          <td>
                            {typeof value === 'boolean' ? (
                              <select className="policy-input" value={String(value)} onChange={(event) => setPolicyField(group, key, event.target.value === 'true')}>
                                <option value="true">true</option><option value="false">false</option>
                              </select>
                            ) : (
                              <input className="policy-input" type="number" value={value as number} onChange={(event) => setPolicyField(group, key, Number(event.target.value))} />
                            )}
                          </td>
                          <td>{String(def ?? '—')}</td>
                        </tr>
                      );
                    }),
                  )}
                </tbody>
              </table>
              <div className="policy-toolbar">
                <button className="settings-console-btn policy-save" type="button" disabled={policyBusy} onClick={() => void savePolicy()}>保存策略</button>
                <button className="policy-secondary" type="button" disabled={policyBusy} onClick={() => void resetPolicy()}>恢复默认</button>
                <button className="policy-secondary" type="button" disabled={!metrics} onClick={suggestPolicy}>根据评测生成建议</button>
              </div>
              {policyNotes.length > 0 && (
                <ul className="policy-advice">{policyNotes.map((note) => <li key={note}>{note}</li>)}</ul>
              )}
              {policyMsg && <p className="settings-error" role="alert">{policyMsg}</p>}
              <p className="devconsole-note">调整思路：先看「运行评测」的降级率、召回覆盖与确定性，再按建议微调重试次数、退避与是否允许部分降级，保存后回到评测复核效果。</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
