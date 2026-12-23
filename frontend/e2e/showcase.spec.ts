import {test,expect,type Page} from '@playwright/test';

test.skip(process.env.XUNQI_SHOWCASE_TEST!=='1','Requires the separate static showcase build');
test.use({reducedMotion:'reduce'});
test.setTimeout(25000);

async function open(page:Page,baseURL:string,hash=''){
  const errors:string[]=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{ if(m.type()==='error')errors.push(m.text()) });
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.origin===baseURL&&url.pathname.startsWith('/qixi/')&&!url.pathname.includes('/api/')){
      // Serve the local build at the same project subpath as GitHub Pages.
      return route.continue({url:baseURL+url.pathname.slice('/qixi'.length)});
    }
    errors.push(url.origin+url.pathname);
    return route.abort();
  });
  await page.goto('/qixi/'+hash);
  page.setDefaultTimeout(4500);
  return errors;
}

for (const width of [1360,390]) {
  test('desktop UI and parallel results at '+width, async ({page,baseURL},info)=>{
    await page.setViewportSize({width,height:900});
    const errors=await open(page,baseURL!);
    await expect(page.locator('.settings-trigger')).toHaveText('⚙设置');
    await expect(page.locator('#root')).not.toContainText('合成演示');
    await expect(page.locator('.consumer-hero h1')).toHaveText('找酒店，也看返程');
    await expect(page.locator('.hero-scene img')).toBeVisible({visible:width>640});
    await page.evaluate(()=>document.fonts.ready);
    await page.screenshot({path:info.outputPath('home.png')});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.locator('#place').fill('广州');
    await page.locator('.search-button').click();
    const sources=page.locator('.parallel-source');
    await expect(sources).toHaveCount(3);
    await expect(page.locator('.sample-note')).toHaveText('示例数据');
    await expect(page.locator('.sample-note')).toBeVisible();
    await expect(page.locator('.parallel-source-statuses')).toContainText('查询完成');
    await page.locator('.results-heading').scrollIntoViewIfNeeded();
    await page.screenshot({path:info.outputPath('results.png')});
    await page.getByRole('button',{name:/查看房型/}).first().click();
    await expect(page.getByText('舒适大床房').first()).toBeVisible();
    await expect(page.getByText('1 间 × 1 晚 · 房费合计 ¥368',{exact:true})).toBeVisible();
    await page.locator('.room-panel').first().scrollIntoViewIfNeeded();
    await page.screenshot({path:info.outputPath('rooms.png')});
    await page.getByRole('button',{name:'加入对比：云岸小筑'}).click();
    await page.getByRole('button',{name:'加入对比：南风公馆'}).click();
    await expect(page.locator('.compare-toggle[aria-pressed=true]')).toHaveCount(2);
    await page.getByRole('button',{name:'查看途牛下一页'}).click();
    await expect(sources.nth(1)).toContainText('听澜酒店');
    await page.locator('.travel-trigger').first().click();
    await page.getByLabel('目的地名称或地址').first().fill('广州塔');
    await page.getByRole('button',{name:'检索地点'}).first().click();
    await page.getByLabel('确认具体目的地').first().selectOption('origin');
    await page.locator('.travel-compute').first().click();
    await expect(page.locator('.hotel-transport-summary').first()).toContainText('860 米');
    await expect(page.locator('#root .test-banner')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}

test('assistant, map, budget, timeout and external resume link',async({page,baseURL})=>{
  const errors=await open(page,baseURL!,'#eval');
  await expect(page.locator('#eval')).toBeInViewport();
  await expect(page.locator('#eval')).toContainText('87.95%');
  await page.locator('#close-guide').click();
  await page.locator('.hero-secondary').click();
  await page.locator('#natural-message').fill('明天去广州住一晚，1 间房，2 位成人，没有儿童，每晚 400 元');
  await page.locator('.natural-actions .primary').click();
  await page.locator('.natural-apply').click();
  await expect(page.locator('#place')).toHaveValue('广州');
  await expect(page.locator('#budget')).toHaveValue('400');
  await page.locator('.search-button').click();
  await expect(page.locator('.parallel-source-statuses')).toContainText('2 家候选');
  await expect(page.locator('.parallel-source').first()).not.toContainText('栖木花园酒店');
  await page.getByRole('button',{name:/查看房型/}).first().click();
  await expect(page.getByText('低于预算 ¥32',{exact:true})).toBeVisible();
  await expect(page.getByText('超出预算 ¥26',{exact:true})).toBeVisible();
  await page.locator('#nearby-place').fill('广州塔');
  await page.locator('#nearby-city').fill('广州');
  await page.locator('.nearby-actions button').first().click();
  await page.locator('.nearby-option input').first().check();
  await page.getByRole('button',{name:/查找此地点附近/}).click();
  await page.getByRole('button',{name:'查步行路线'}).first().click();
  await expect(page.getByRole('button',{name:'已尝试核对'})).toBeVisible();
  await page.locator('.settings-trigger').click();
  await page.locator('#timeout').check();
  await page.locator('#close-guide').click();
  await page.locator('.search-button').click();
  await expect(page.locator('.parallel-source-statuses')).toContainText('查询超时');
  await expect(page.locator('.parallel-source').first()).toContainText('云岸小筑');
  expect(errors).toEqual([]);
});
