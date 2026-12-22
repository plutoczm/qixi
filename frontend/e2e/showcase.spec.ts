import {test,expect} from '@playwright/test';

test.skip(process.env.XUNQI_SHOWCASE_TEST!=='1','Requires the separate static showcase build');
for (const width of [1360,390]) {
  test('offline showcase at '+width, async ({page,baseURL},info)=>{
    const errors:string[]=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('console',msg=>{if(msg.type()==='error') errors.push(msg.text())});
    await page.route('**/*',route=>{
      const url=new URL(route.request().url());
      if(url.origin===baseURL && !url.pathname.startsWith('/api/')) return route.continue();
      errors.push(url.origin);
      return route.abort();
    });
    await page.setViewportSize({width,height:900});
    await page.goto('/');
    const cards=page.locator('.result');
    await expect(cards).toHaveCount(4,{timeout:2500});
    await expect(cards.first()).toContainText('云岸');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({path:info.outputPath('home.png')});
    await page.locator('#walk').click();
    await expect(cards.first()).toContainText('木棉');
    await page.locator('#timeout').click();
    await expect(cards).toHaveCount(3);
    await expect(page.locator('#detail')).toContainText('云岸');
    await page.locator('#timeout').click();
    await page.getByRole('button',{name:'沙面岛'}).click();
    await expect(cards.first()).toContainText('南风');
    await page.getByRole('button',{name:'定位木棉里酒店'}).click();
    await expect(page.locator('#detail')).toContainText('木棉');
    await page.locator('#budget').press('Home');
    await expect(cards).toHaveCount(1);
    await expect(cards).toContainText('待询价');
    await page.locator('#budget').press('End');
    await expect(cards).toHaveCount(5);
    await cards.last().click();
    await expect(page.locator('#detail')).toContainText('榕下');
    await page.getByRole('link',{name:'模型评测'}).click();
    await expect(page).toHaveURL(/#eval$/);
    expect(errors).toEqual([]);
  });
}
