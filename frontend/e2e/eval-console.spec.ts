import {test,expect} from '@playwright/test';

// EV4 / S12.58 离线浏览器用例：开发者评测工作台。
// 全部 /api/* 由 page.route 伪造，静态产物由本地服务托管；不触达后端、不发起真实调用。

const health = {status: 'ok', provider: 'rollinggo', credential_configured: true};
const workflow = {
  version: 'w1', entry: 'interpret', terminal: 'guard', nodes: [], edges: [],
  engine: {name: 'offline', version: '1', compiled: true, node_count: 0, edge_count: 0, mermaid: ''},
};
const listing = {
  count: 2, root: 'evaluation/reports', real_calls_allowed: false,
  reports: [
    {id: 'requirement-dev-fake', valid: true, report_version: 'xunqi.eval.report.v1', kind: 'requirement',
      dataset_version: 'xunqi.req.v1', split: 'dev', mode: 'fake', interpreter_id: 'fake-heuristic',
      n_samples: 100, n_failures: 60, real_calls: 0, fake_calls: 100, headline: {micro_f1: 0.9441}, n_a: {}},
    {id: 'bad-report', valid: false, reason: 'REPORT_INVALID'},
  ],
};
const detail = {
  report_version: 'xunqi.eval.report.v1',
  config: {dataset_kind: 'requirement', dataset_version: 'xunqi.req.v1', split: 'dev', mode: 'fake', interpreter_id: 'fake-heuristic'},
  dataset_summary: {kind: 'requirement', records: 100},
  metrics: {micro_f1: 0.9441, counts: {samples: 100}, n_a: {p_at_5: 'no_independent_relevance_label'}},
  sample_results: [
    {case_id: 'req-dev-001', status: 'parse_error', error: 'ValueError:DATASET_CITY_UNSUPPORTED', expected: {nights: 2}, predicted: null},
  ],
  limitations: ['离线基线，非真实 LLM 准确率。'], real_calls: 0, fake_calls: 100,
};

async function openEvalTab(page: import('@playwright/test').Page) {
  await page.getByRole('button', {name: '打开设置'}).click();
  await page.getByRole('radio', {name: /开发者模式/}).click();
  await page.getByRole('button', {name: /打开开发者控制台/}).click();
  await page.getByRole('tab', {name: '评测报告'}).click();
}

test.beforeEach(async ({page}) => {
  let mode = 'user';
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    return url.hostname === '127.0.0.1' && !url.pathname.startsWith('/api/') ? route.continue() : route.abort();
  });
  await page.route('**/api/health', route => route.fulfill({json: health}));
  await page.route('**/api/dev/settings', route => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as {open_mode?: string};
      mode = body.open_mode ?? mode;
    }
    return route.fulfill({json: {open_mode: mode, developer: mode === 'developer', unlocked: true, modes: ['user', 'developer']}});
  });
  await page.route('**/api/dev/workflow', route => route.fulfill({json: workflow}));
  await page.route('**/api/dev/evaluations/compare**', route => route.fulfill({json: {
    comparable: true, n_changed: 1, metric_deltas: {micro_f1: 0.1},
  }}));
  await page.route('**/api/dev/evaluations', route => route.fulfill({json: listing}));
  await page.route('**/api/dev/evaluations/requirement-dev-fake', route => route.fulfill({json: detail}));
  await page.goto('/');
});

test('offline: 评测报告列表展示有效/无效、指标与导出链接', async ({page}) => {
  await openEvalTab(page);
  const console_ = page.locator('.devconsole');
  await expect(console_.getByText('requirement-dev-fake').first()).toBeVisible();
  await expect(console_.getByText(/无效：REPORT_INVALID/)).toBeVisible();
  await expect(console_.getByText('micro_f1').first()).toBeVisible();
  const csv = console_.getByRole('link', {name: 'CSV'}).first();
  await expect(csv).toHaveAttribute('href', /format=csv/);
  await expect(console_.getByText(/真实调用固定为 0/)).toBeVisible();
});

test('offline: 打开单份报告可见失败样本预期/实际与口径限制', async ({page}) => {
  await openEvalTab(page);
  const console_ = page.locator('.devconsole');
  await console_.getByRole('button', {name: '查看'}).first().click();
  await expect(console_.getByText('req-dev-001')).toBeVisible();
  await expect(console_.getByText('parse_error')).toBeVisible();
  await expect(console_.getByText(/离线基线/)).toBeVisible();
  await expect(console_.getByRole('link', {name: '导出 CSV'})).toHaveAttribute('href', /format=csv/);
});

test('offline: 选择两份报告可比较并显示指标差值', async ({page}) => {
  await openEvalTab(page);
  const selects = page.locator('.devconsole .policy-toolbar select');
  await selects.nth(0).selectOption('requirement-dev-fake');
  await selects.nth(1).selectOption('requirement-dev-fake');
  await page.locator('.devconsole').getByRole('button', {name: '比较'}).click();
  await expect(page.getByText(/可比报告，共 1 条样本发生变化/)).toBeVisible();
});
