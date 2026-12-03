import {test,expect} from '@playwright/test';
import {searchFixture} from '../src/test/fixtures';

// 离线完整用户路径验收：全程 page.route 伪造 /api/*，由前端静态产物托管，
// 不触达后端、不发起任何真实供应商请求。覆盖用户要求的五条路径：
// 搜索、条件修改、取消、来源故障、开发者模式切换。

const health = {status: 'ok', provider: 'rollinggo', credential_configured: true};

test.beforeEach(async ({page}) => {
  // 只放行同源静态资源，其余（含任意外部域名）一律 abort，杜绝任何外呼。
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    return url.hostname === '127.0.0.1' && !url.pathname.startsWith('/api/')
      ? route.continue()
      : route.abort();
  });
  await page.route('**/api/health', route => route.fulfill({json: health}));
  await page.goto('/');
});

async function submitSearch(page: import('@playwright/test').Page) {
  await page.getByRole('textbox', {name: '希望住在哪个地方附近？'}).fill('广州');
  await page.getByRole('button', {name: '查询房价'}).click();
}

test('offline: 搜索返回合成住宿并渲染结果面板', async ({page}) => {
  await page.route('**/api/search', route => route.fulfill({json: searchFixture()}));
  await submitSearch(page);
  await expect(page.locator('#results-panel')).toBeVisible();
  await expect(page.getByText('界面测试住宿', {exact: true}).first()).toBeVisible();
  await expect(page.getByText('测试数据 · 仅用于界面验证').first()).toBeVisible();
  await page.screenshot({path: '../runtime/artifacts/offline-full-path-search.png', fullPage: true});
});

test('offline: 修改搜索条件后再次查询，请求体反映新的目的地', async ({page}) => {
  const bodies: Array<{place?: string}> = [];
  await page.route('**/api/search', route => {
    bodies.push(route.request().postDataJSON() as {place?: string});
    return route.fulfill({json: searchFixture()});
  });
  await submitSearch(page);
  await expect.poll(() => bodies.length).toBe(1);
  expect(bodies[0].place).toBe('广州');
  await page.getByRole('textbox', {name: '希望住在哪个地方附近？'}).fill('深圳');
  await page.getByRole('button', {name: '查询房价'}).click();
  await expect.poll(() => bodies.length).toBe(2);
  expect(bodies[1].place).toBe('深圳');
});

test('offline: 进行中的查询可被停止，界面给出停止提示', async ({page}) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/search', async route => {
    await pending;
    try { await route.fulfill({json: searchFixture()}); } catch { /* 浏览器已中断旧请求 */ }
  });
  await submitSearch(page);
  await page.getByRole('button', {name: '停止查询'}).click();
  release();
  await expect(page.getByText(/已请求停止/)).toBeVisible();
});

test('offline: 来源故障展示错误，不渲染任何合成住宿', async ({page}) => {
  await page.route('**/api/search', route => route.fulfill({
    json: {
      request_id: null, status: 'unavailable', context: null, queried_at: null,
      source: null, data_mode: 'test', hotels: [], coverage: null, warnings: [],
      error: {code: 'SOURCE_DAILY_LIMIT', message: '来源日额度已达上限。'},
      current_page: 1, next_page: null,
    },
  }));
  await submitSearch(page);
  const alert = page.getByRole('alert');
  await expect(alert).toBeVisible();
  await expect(alert).toContainText('额度');
  await expect(page.getByText('界面测试住宿', {exact: true})).toHaveCount(0);
});

test('offline: 开发者模式可开启与关闭，控制台入口随之显隐', async ({page}) => {
  let mode = 'user';
  await page.route('**/api/dev/settings', route => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as {open_mode?: string};
      mode = body.open_mode ?? mode;
    }
    return route.fulfill({json: {open_mode: mode, developer: mode === 'developer'}});
  });
  await page.getByRole('button', {name: '打开设置'}).click();
  const devRadio = page.getByRole('radio', {name: /开发者模式/});
  await expect(devRadio).toBeEnabled();
  await devRadio.click();
  await expect(page.getByRole('button', {name: /打开开发者控制台/})).toBeVisible();
  const userRadio = page.getByRole('radio', {name: /用户模式/});
  await expect(userRadio).toBeEnabled();
  await userRadio.click();
  await expect(page.getByRole('button', {name: /打开开发者控制台/})).toHaveCount(0);
});
