/* Route selection contract audit; executes the current source initializer.
 * No browser, server, credentials, network, or persistent data required.
 * Run: node --test tests/e2e/audit-frontend-contract.cjs
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('../../frontend/node_modules/typescript');

const file = path.resolve(__dirname, '../../frontend/src/app/App.tsx');
const source = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
let initializer;
function visit(node) {
  if (ts.isVariableDeclaration(node) && ts.isArrayBindingPattern(node.name)
      && node.name.elements[0]?.name?.getText(source) === 'product'
      && ts.isCallExpression(node.initializer)) {
    initializer = node.initializer.arguments[0].getText(source);
  }
  ts.forEachChild(node, visit);
}
visit(source);
assert.ok(initializer, 'Find the actual App product state initializer');

function selectedProduct(search, previousProduct) {
  return vm.runInNewContext(`(${initializer})()`, {
    URLSearchParams,
    location: {search},
    localStorage: {getItem: key => key === 'studio:product' ? previousProduct : null},
  });
}

if (!process.argv.includes('--gui')) {
test('photo project deep link selects the photo workspace', () => {
  assert.equal(selectedProduct('?photo_project=photo-id', 'video'), 'photo');
});

test('without an explicit route the saved workspace preference is restored', () => {
  assert.equal(selectedProduct('', 'photo'), 'photo');
  assert.equal(selectedProduct('', 'video'), 'video');
});

test('video project deep link takes precedence over the last photo workspace', () => {
  assert.equal(selectedProduct('?project=video-id', 'photo'), 'video');
});
} else {
  runGui().catch(error => { console.error(error); process.exitCode = 1; });
}

/* Actual user-input reproductions. API calls only prepare downstream state;
 * saves, settings changes and navigation under test use visible UI controls.
 * Run: STUDIO_URL=... API_URL=... PLAYWRIGHT_MODULE=... node ... --gui
 */
async function runGui() {
  const crypto = require('node:crypto');
  const pkg = process.env.PLAYWRIGHT_MODULE || '/Users/zhengliang/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright';
  const {chromium, request} = require(pkg);
  const {expect} = require(path.join(pkg, 'test.js'));
  const web = process.env.STUDIO_URL || 'http://127.0.0.1:5173';
  const baseURL = process.env.API_URL || process.env.STUDIO_API_URL || 'http://127.0.0.1:8100';
  const dir = path.resolve(__dirname, '../artifacts', `frontend-audit-${Date.now()}`);
  fs.mkdirSync(dir, {recursive:true});
  const report = {service:'real local FastAPI/SQLite', model:'fixture', data:'synthetic', injection:'delay actual save responses', checks:[], pageErrors:[], screenshots:[]};
  report.source_hashes={};
  for(const relative of ['frontend/src/app/App.tsx','frontend/src/features/storyboard/Storyboard.tsx','frontend/src/features/photos/PhotoWorkspace.tsx','frontend/src/features/photos/PhotoPromptEditor.tsx','frontend/src/features/profile/SettingsPanel.tsx','backend/main.py','backend/photo_api.py']) {
    report.source_hashes[relative]=crypto.createHash('sha256').update(fs.readFileSync(path.resolve(__dirname,'../..',relative))).digest('hex');
  }
  const created = [];
  let browser, api, originalSettings;
  async function call(url, method='GET', data) {
    const r = await api.fetch(`/api${url}`, {method, ...(data === undefined ? {} : {data})});
    assert.ok(r.ok(), `${method} ${url}: HTTP ${r.status()} ${await r.text()}`);
    return r.json();
  }
  async function terminalRun(run) {
    await expect.poll(async()=>{
      run = await call(`/runs/${run.id}`);
      return run.status;
    }, {timeout:15000}).toMatch(/^(succeeded|failed|cancelled|interrupted)$/);
    assert.equal(run.status, 'succeeded', JSON.stringify(run.error));
    return run;
  }
  async function video(withTimeline=true) {
    let p = await call('/projects', 'POST', {title:'审查视频 '+Date.now(), brief:{description:'窗边橘猫轻轻靠近白色陶瓷杯',duration_seconds:5}});
    created.push(['/projects',p.id]);
    for (const kind of (withTimeline ? ['expand','timeline'] : ['expand'])) {
      const r = await terminalRun(await call(`/projects/${p.id}/runs`,'POST',{kind,base_revision:p.current_revision,idempotency_key:crypto.randomUUID()}));
      p = await call(`/proposals/${r.proposal_id}/apply`,'POST',{base_revision:p.current_revision});
      if (kind === 'expand') p = await call(`/projects/${p.id}/story/confirm`,'POST',{base_revision:p.current_revision});
    }
    return p;
  }
  async function photo() {
    let p = await call('/photo-projects','POST',{title:'审查照片 '+Date.now(),brief:{description:'窗边橘猫与白色陶瓷杯'}});
    created.push(['/photo-projects',p.id]);
    const r = await terminalRun(await call(`/photo-projects/${p.id}/prompt-runs`,'POST',{base_revision:p.current_revision,idempotency_key:crypto.randomUUID()}));
    return call(`/photo-proposals/${r.proposal_id}/apply`,'POST',{base_revision:p.current_revision});
  }
  async function check(id, fn) {
    if(process.env.AUDIT_ONLY && !process.env.AUDIT_ONLY.split(',').includes(id)) return;
    const context = await browser.newContext({viewport:{width:1440,height:1100}});
    const page = await context.newPage(); page.setDefaultTimeout(7000);
    page.on('pageerror',e=>report.pageErrors.push({id,error:String(e)}));
    try { await fn(page); report.checks.push({id,status:'passed'}); console.log('PASS '+id); }
    catch(error) { report.checks.push({id,status:'failed',error:String(error.stack||error)}); console.log('FAIL '+id+': '+error); }
    finally {
      const file = path.join(dir,id+'.png');
      try { await page.screenshot({path:file,fullPage:true,timeout:3000});report.screenshots.push({file,visual_review:'pending'}); } catch {}
      await context.close();
      fs.writeFileSync(path.join(dir,'report.json'),JSON.stringify(report,null,2));
    }
  }
  function delaySave(page, pattern) {
    let unblock, signal, seenTimeout;
    const gate = new Promise(resolve=>{unblock=resolve});
    const seen = new Promise((resolve,reject)=>{
      signal=()=>{clearTimeout(seenTimeout);resolve()};
      seenTimeout=setTimeout(()=>reject(new Error('Expected PATCH response did not arrive within 7 seconds')),7000);
    });
    const handler = async route=>{
      if (route.request().method() !== 'PATCH') return route.continue();
      try { const response=await route.fetch();signal();await gate;await route.fulfill({response}); }
      catch(error) { signal();throw error; }
    };
    return {seen,release:()=>{clearTimeout(seenTimeout);unblock()},install:()=>page.route(pattern,handler),remove:()=>page.unroute(pattern,handler)};
  }
  try {
    api = await request.newContext({baseURL});
    originalSettings = await call('/settings/model');
    assert.equal(originalSettings.mode,'fixture','Must use an isolated fixture service');
    assert.equal((await call('/photo-settings/image')).mode,'fixture');
    browser = await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{})});
    await check('beat-save-retains-later-edit',async page=>{
      const p = await video();
      await page.goto(`${web}/?project=${p.id}`);
      await page.getByRole('button',{name:'分镜',exact:true}).click();
      await page.getByRole('button',{name:'编辑镜头 1',exact:true}).click();
      const input=page.locator('.beat-editor').getByLabel('画面',{exact:false});
      await input.fill('第一次保存的画面 A');
      const delay=delaySave(page,`**/api/projects/${p.id}/beats/0`);await delay.install();
      try {
        await page.getByRole('button',{name:'保存这一秒',exact:true}).click();await delay.seen;
        if (await input.isDisabled()) { delay.release();return; }
        await input.fill('保存中继续输入的草稿 B');delay.release();
        await expect(page.getByRole('button',{name:'保存这一秒',exact:true})).toBeVisible();
        assert.equal((await call(`/projects/${p.id}`)).document.beats[0].visual,'第一次保存的画面 A');
        await page.reload();await page.getByRole('button',{name:'分镜',exact:true}).click();
        await page.getByRole('button',{name:'编辑镜头 1',exact:true}).click();
        await expect(page.locator('.beat-editor').getByLabel('画面',{exact:false})).toHaveValue('保存中继续输入的草稿 B');
      } finally {delay.release();await delay.remove();}
    });
    await check('photo-save-retains-later-edit',async page=>{
      const p=await photo();await page.goto(`${web}/?photo_project=${p.id}&photo_view=prompt`);
      const input=page.getByRole('textbox',{name:'主体',exact:true});await input.fill('首次保存的橘猫 A');
      const delay=delaySave(page,`**/api/photo-projects/${p.id}/prompt`);await delay.install();
      try {
        await page.getByRole('button',{name:'保存照片 Prompt',exact:true}).click();await delay.seen;
        if(await input.isDisabled()){delay.release();return;}
        await input.fill('保存中继续输入的橘猫 B');delay.release();
        await expect(page.getByRole('status').filter({hasText:'照片 Prompt 已保存'})).toBeVisible();
        assert.equal((await call(`/photo-projects/${p.id}`)).prompt.subject,'首次保存的橘猫 A');
        await page.reload();await expect(page.getByRole('textbox',{name:'主体',exact:true})).toHaveValue('保存中继续输入的橘猫 B');
      } finally {delay.release();await delay.remove();}
    });
    await check('model-change-resets-pending-consent',async page=>{
      await call('/settings/model','PATCH',{input_price_per_million:null,output_price_per_million:null});
      const p=await video();await page.goto(`${web}/?project=${p.id}`);
      await page.getByRole('button',{name:'⚙ 设置',exact:true}).click();
      const consent=page.getByRole('checkbox',{name:'我接受价格未知时按上述调用次数执行，费用可能无法预估。',exact:true});
      await consent.check();
      await page.getByText('生成参数（可选）',{exact:true}).click();
      const changed=originalSettings.max_output_tokens===12001?12002:12001;
      await page.getByLabel('输出 Token 上限',{exact:true}).fill(String(changed));
      await page.getByRole('button',{name:'保存模型设置',exact:true}).click();
      await expect(page.getByRole('status').filter({hasText:'模型设置已保存'})).toBeVisible();
      assert.equal((await call('/settings/model')).max_output_tokens,changed);
      await expect(consent).not.toBeChecked();
      await expect(page.getByRole('button',{name:'批准当前项目调用',exact:true})).toBeDisabled();
    });
    await check('timeline-pending-request-blocks-repeat',async page=>{
      const p=await video(false);await page.goto(`${web}/?project=${p.id}`);
      await page.getByRole('button',{name:'分镜',exact:true}).click();
      let release,seen;const gate=new Promise(r=>{release=r}),firstSeen=new Promise(r=>{seen=r});
      const responses=[];
      await page.route(`**/api/projects/${p.id}/runs`,async route=>{
        if(route.request().method()!=='POST')return route.continue();
        const response=await route.fetch();responses.push(await response.json());
        if(responses.length===1){seen();await gate;}
        await route.fulfill({response});
      });
      try{
        const button=page.getByRole('button',{name:'生成分镜',exact:true});
        await button.click();await firstSeen;
        if(await button.isEnabled()){
          await button.click();
          await expect.poll(()=>responses.length,{timeout:5000}).toBe(2);
        }
        release();
        const runs=await call(`/projects/${p.id}/runs`);
        const timeline=runs.filter(r=>r.kind==='timeline');
        assert.equal(timeline.length,1,'A pending generate action must not create another task');
      }finally{release();}
    });
    await check('video-deeplink-overrides-photo-preference',async page=>{
      const p=await video();await page.goto(`${web}/?project=${p.id}`);
      await page.getByRole('button',{name:'照片创作',exact:true}).click();
      await expect(page.getByRole('button',{name:'照片创作',exact:true})).toHaveAttribute('aria-pressed','true');
      await page.goto(`${web}/?project=${p.id}`);
      await expect(page.getByRole('button',{name:'视频剧本',exact:true})).toHaveAttribute('aria-pressed','true');
      await expect(page.locator('.toolbar-title strong')).toHaveText(p.title);
    });
  } catch(error) { report.blocked=String(error.stack||error); }
  finally {
    if (api) {
      if(originalSettings) {
        const {id,key_present,paid_calls_enabled,...patch}=originalSettings;
        try{await call('/settings/model','PATCH',patch)}catch(error){report.cleanup_error=String(error)}
      }
      for(const [url,id] of created)try{await api.delete(`/api${url}/${id}`)}catch{}
      await api.dispose();
    }
    await browser?.close();
    report.status=report.blocked?'blocked':report.checks.some(c=>c.status==='failed')?'failed':'passed';
    fs.writeFileSync(path.join(dir,'report.json'),JSON.stringify(report,null,2));
    console.log('Evidence: '+dir);
    if(report.status!=='passed')process.exitCode=1;
  }
}
