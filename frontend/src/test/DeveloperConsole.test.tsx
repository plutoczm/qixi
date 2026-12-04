import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DeveloperConsole from '../DeveloperConsole';
import * as api from '../api';

vi.mock('../api', () => ({
  devWorkflow: vi.fn(),
  devTraces: vi.fn(),
  devTrace: vi.fn(),
  devMetrics: vi.fn(),
  devPolicy: vi.fn(),
  saveDevPolicy: vi.fn(),
  resetDevPolicy: vi.fn(),
  devEvaluations: vi.fn(),
  devEvaluation: vi.fn(),
  devEvaluationCompare: vi.fn(),
  devEvaluationExportUrl: (id: string, format: string) => `/api/dev/evaluations/${id}/export?format=${format}`,
}));

const workflow = { version: 'w1', entry: 'interpret', terminal: 'guard', nodes: [], edges: [], engine: { name: 'x', version: '1', compiled: true, node_count: 0, edge_count: 0, mermaid: '' } };

const listing = {
  count: 2,
  root: 'evaluation/reports',
  real_calls_allowed: false,
  reports: [
    { id: 'requirement-dev-fake', valid: true, report_version: 'xunqi.eval.report.v1', kind: 'requirement', dataset_version: 'xunqi.req.v1', split: 'dev', mode: 'fake', interpreter_id: 'fake-heuristic', n_samples: 100, n_failures: 60, real_calls: 0, fake_calls: 100, headline: { micro_f1: 0.9441 }, n_a: {} },
    { id: 'requirement-dev-rule', valid: true, report_version: 'xunqi.eval.report.v1', kind: 'requirement', dataset_version: 'xunqi.req.v1', split: 'dev', mode: 'rule', interpreter_id: 'rule-parser', n_samples: 100, n_failures: 80, real_calls: 0, fake_calls: 0, headline: { micro_f1: 0.5909 }, n_a: {} },
    { id: 'bad-report', valid: false, reason: 'REPORT_INVALID' },
  ],
};

const detail = {
  report_version: 'xunqi.eval.report.v1',
  config: { dataset_kind: 'requirement', dataset_version: 'xunqi.req.v1', split: 'dev', mode: 'fake', interpreter_id: 'fake-heuristic' },
  dataset_summary: { kind: 'requirement', records: 1 },
  metrics: { micro_f1: 0.5, counts: { samples: 1 }, n_a: { p_at_5: 'no_independent_relevance_label' } },
  sample_results: [
    { case_id: 'req-dev-001', status: 'parse_error', error: 'ValueError:DATASET_CITY_UNSUPPORTED', expected: { nights: 2 }, predicted: null },
  ],
  limitations: ['离线基线，非真实 LLM 准确率。'],
  real_calls: 0,
  fake_calls: 1,
};

beforeEach(() => {
  vi.clearAllMocks();
  (api.devWorkflow as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(workflow);
  (api.devEvaluations as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(listing);
  (api.devEvaluation as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(detail);
  (api.devEvaluationCompare as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({ comparable: true, n_changed: 1, metric_deltas: { micro_f1: 0.1 } });
});

describe('DeveloperConsole evaluation reports', () => {
  it('lists verified and invalid reports with headline metrics and export links', async () => {
    render(<DeveloperConsole open onClose={() => {}} />);
    fireEvent.click(screen.getByRole('tab', { name: '评测报告' }));
    await waitFor(() => expect(screen.getAllByText('requirement-dev-fake').length).toBeGreaterThan(0));
    expect(screen.getByText(/无效：REPORT_INVALID/)).toBeInTheDocument();
    expect(screen.getAllByText('micro_f1').length).toBeGreaterThan(0);
    const csvLink = screen.getAllByText('CSV')[0].closest('a');
    expect(csvLink?.getAttribute('href')).toContain('format=csv');
    expect(screen.getByText(/真实调用固定为 0/)).toBeInTheDocument();
  });

  it('opens a report and shows failure sample expected/actual and limitations', async () => {
    render(<DeveloperConsole open onClose={() => {}} />);
    fireEvent.click(screen.getByRole('tab', { name: '评测报告' }));
    await waitFor(() => expect(screen.getAllByText('查看').length).toBeGreaterThan(0));
    fireEvent.click(screen.getAllByText('查看')[0]);
    await waitFor(() => expect(screen.getByText('req-dev-001')).toBeInTheDocument());
    expect(screen.getByText('parse_error')).toBeInTheDocument();
    expect(screen.getByText(/DATASET_CITY_UNSUPPORTED/)).toBeInTheDocument();
    expect(screen.getAllByText(/预期 \/ 实际/).length).toBeGreaterThan(0);
    expect(screen.getByText(/离线基线/)).toBeInTheDocument();
  });

  it('compares two reports and shows the metric delta', async () => {
    render(<DeveloperConsole open onClose={() => {}} />);
    fireEvent.click(screen.getByRole('tab', { name: '评测报告' }));
    await waitFor(() => expect(screen.getByText('比较')).toBeInTheDocument());
    const selects = screen.getAllByRole('combobox');
    fireEvent.change(selects[0], { target: { value: 'requirement-dev-fake' } });
    fireEvent.change(selects[1], { target: { value: 'requirement-dev-rule' } });
    fireEvent.click(screen.getByText('比较'));
    await waitFor(() => expect(screen.getByText(/可比报告，共 1 条样本发生变化/)).toBeInTheDocument());
    expect(screen.getAllByText('micro_f1').length).toBeGreaterThan(0);
  });
});
