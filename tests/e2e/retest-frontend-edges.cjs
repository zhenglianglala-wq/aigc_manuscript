/* Independent follow-up GUI audit. Requires tests/e2e/photo_platform_server.py
 * (its /api/test/metrics isolation marker) with fixture text mode; never targets
 * a normal user service. Browser execution belongs to the primary reviewer.
 * PLAYWRIGHT_MODULE=... CHROMIUM_EXECUTABLE=... STUDIO_URL=...
 * STUDIO_API_URL=... node tests/e2e/retest-frontend-edges.cjs
 */
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

async function main() {
  const pkg = process.env.PLAYWRIGHT_MODULE || '/Users/zhengliang/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright';
  const {chromium, request} = require(pkg);
  const {expect} = require(path.join(pkg, 'test.js'));
  const web = process.env.STUDIO_URL || 'http://127.0.0.1:5173';
  const baseURL = process.env.STUDIO_API_URL || 'http://127.0.0.1:8120';
  const dir = path.resolve(__dirname, '../artifacts', `retest-frontend-edges-${Date.now()}`);
  fs.mkdirSync(dir, {recursive:true});
  const report = {data:'synthetic', model:'fixture text; no image generation', checks:[], pageErrors:[], cleanupErrors:[], source_hashes:{}};
  for (const f of ['frontend/src/app/App.tsx','frontend/src/features/storyboard/Storyboard.tsx','frontend/src/features/photos/PhotoPromptEditor.tsx','frontend/src/features/photos/PhotoWorkspace.tsx','frontend/src/features/photos/PhotoSettings.tsx'])
    report.source_hashes[f] = crypto.createHash('sha256').update(fs.readFileSync(path.resolve(__dirname,'../..',f))).digest('hex');
  const api = await request.newContext({baseURL});
  const created = [];
  let browser, originalModel, originalImage, originalVideoPosition, originalPhotoPosition, isolated = false;
  async function call(url, method='GET', data) {
    const r = await api.fetch(`/api${url}`, {method, ...(data===undefined?{}:{data})});
    assert.ok(r.ok(), `${method} ${url}: HTTP ${r.status()} ${await r.text()}`);
    return r.status()===204 ? null : r.json();
  }
  async function completed(run) {
    await expect.poll(async()=>{ run=await call(`/runs/${run.id}`);return run.status },{timeout:20000}).toMatch(/^(succeeded|failed|cancelled|interrupted)$/);
    assert.equal(run.status,'succeeded',JSON.stringify(run.error));return run;
  }
  async function video(timeline=true) {
    let p=await call('/projects','POST',{title:`复验视频 ${crypto.randomUUID()}`,brief:{description:'窗边橘猫缓慢接近白色陶瓷杯',duration_seconds:5}});
    created.push(['/projects',p.id]);
    for(const kind of timeline?['expand','timeline']:['expand']) {
      const r=await completed(await call(`/projects/${p.id}/runs`,'POST',{kind,base_revision:p.current_revision,idempotency_key:crypto.randomUUID()}));
      p=await call(`/proposals/${r.proposal_id}/apply`,'POST',{base_revision:p.current_revision});
      if(kind==='expand')p=await call(`/projects/${p.id}/story/confirm`,'POST',{base_revision:p.current_revision});
    }
    return p;
  }
  async function photo(brief={}) {
    let p=await call('/photo-projects','POST',{title:`复验照片 ${crypto.randomUUID()}`,brief:{description:'窗边橘猫与白色陶瓷杯',...brief}});
    created.push(['/photo-projects',p.id]);
    const r=await completed(await call(`/photo-projects/${p.id}/prompt-runs`,'POST',{base_revision:p.current_revision,idempotency_key:crypto.randomUUID()}));
    return call(`/photo-proposals/${r.proposal_id}/apply`,'POST',{base_revision:p.current_revision});
  }
  async function check(id, fn) {
    if(process.env.RETEST_ONLY&&!process.env.RETEST_ONLY.split(',').includes(id))return;
    const context=await browser.newContext({viewport:{width:1440,height:1100}});
    const page=await context.newPage();page.setDefaultTimeout(8000);
    page.on('pageerror',e=>report.pageErrors.push({id,error:String(e)}));
    try{await fn(page);report.checks.push({id,status:'passed'});console.log('PASS '+id)}
    catch(e){report.checks.push({id,status:'failed',error:String(e.stack||e)});console.log('FAIL '+id+': '+e)}
    finally{
      try{await page.screenshot({path:path.join(dir,id+'.png'),fullPage:true,timeout:3000})}catch{}
      await context.close();fs.writeFileSync(path.join(dir,'report.json'),JSON.stringify(report,null,2));
    }
  }
  async function holdPatch(page,pattern) {
    let release,seen;
    const gate=new Promise(r=>{release=r}),arrived=new Promise(r=>{seen=r});
    const handler=async route=>{
      if(route.request().method()!=='PATCH')return route.continue();
      const response=await route.fetch();seen();await gate;await route.fulfill({response});
    };
    await page.route(pattern,handler);
    return {release,wait:()=>Promise.race([arrived,new Promise((_,reject)=>setTimeout(()=>reject(Error('PATCH not observed')),8000))]),remove:()=>page.unroute(pattern,handler)};
  }
  async function openBeat(page,p) {
    await page.goto(`${web}/?project=${p.id}`);
    await page.getByRole('button',{name:'分镜',exact:true}).click();
    await page.getByRole('button',{name:'编辑镜头 1',exact:true}).click();
    return page.locator('.beat-editor').getByLabel('画面',{exact:false});
  }
  try {
    if(process.env.RETEST_ISOLATED!=='1') {
      const marker=await call('/test/metrics');assert.equal(marker.simulation,true,'Refuse normal user service');
    }
    originalModel=await call('/settings/model');assert.equal(originalModel.mode,'fixture','No real text calls permitted');
    originalImage=await call('/photo-settings/image');
    if(process.env.RETEST_ISOLATED==='1')for(const config of [originalModel,originalImage]) {
      assert.equal(config.mode,'fixture','Explicit isolated mode requires both fixture models');
      assert.equal(config.key_present,false,'Explicit isolated mode requires no keys');
      assert.equal(config.paid_calls_enabled,false,'Explicit isolated mode requires disabled paid calls');
    }
    isolated=true;
    originalVideoPosition=await call('/workspace-state/video');originalPhotoPosition=await call('/workspace-state/photo');
    browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{})});

    await check('beat-consecutive-saves-use-new-baseline',async page=>{
      const p=await video(),input=await openBeat(page,p);
      await input.fill('首次保存画面 A');await page.getByRole('button',{name:'保存这一秒',exact:true}).click();
      await expect(page.getByRole('status').filter({hasText:'这一秒已保存'})).toBeVisible();
      await input.fill('第二次保存画面 B');await page.getByRole('button',{name:'保存这一秒',exact:true}).click();
      await expect.poll(async()=>(await call(`/projects/${p.id}`)).document.beats[0].visual).toBe('第二次保存画面 B');
      await page.reload();await page.getByRole('button',{name:'分镜',exact:true}).click();
      await page.getByRole('button',{name:'编辑镜头 1',exact:true}).click();await expect(page.locator('.beat-editor').getByLabel('画面',{exact:false})).toHaveValue('第二次保存画面 B');
    });
    await check('photo-consecutive-saves-use-new-baseline',async page=>{
      const p=await photo();await page.goto(`${web}/?photo_project=${p.id}&photo_view=prompt`);
      const input=page.getByRole('textbox',{name:'主体',exact:true});
      await input.fill('首次保存橘猫 A');await page.getByRole('button',{name:'保存照片 Prompt',exact:true}).click();
      await expect(page.getByRole('status').filter({hasText:'照片 Prompt 已保存'})).toBeVisible();
      await input.fill('第二次保存橘猫 B');const save=page.getByRole('button',{name:'保存照片 Prompt',exact:true});await expect(save).toBeEnabled();await save.click();
      await expect.poll(async()=>(await call(`/photo-projects/${p.id}`)).prompt.subject).toBe('第二次保存橘猫 B');
    });
    await check('photo-merged-constraints-remain-editable',async page=>{
      let p=await photo({must_avoid:['简介禁项']});
      p=await call(`/photo-projects/${p.id}/prompt`,'PATCH',{base_revision:p.current_revision,changes:{negative_constraints:Array.from({length:30},(_,i)=>`手动禁项${i}`)}});
      assert.equal(p.prompt.negative_constraints.length,31);
      await page.goto(`${web}/?photo_project=${p.id}&photo_view=prompt`);
      await page.getByRole('textbox',{name:'光线',exact:true}).fill('修改后窗边柔光');
      const response=page.waitForResponse(r=>r.url().endsWith(`/api/photo-projects/${p.id}/prompt`)&&r.request().method()==='PATCH');
      await page.getByRole('button',{name:'保存照片 Prompt',exact:true}).click();
      const saved=await response;
      assert.equal(saved.status(),200,await saved.text());
      assert.equal((await call(`/photo-projects/${p.id}`)).prompt.lighting,'修改后窗边柔光');
    });
    await check('story-save-retains-later-edit',async page=>{
      const p=await video(false);await page.goto(`${web}/?project=${p.id}`);await page.getByRole('button',{name:'编辑故事',exact:true}).click();
      const input=page.getByRole('textbox',{name:'故事内容',exact:true});await input.fill('第一次提交的故事 A');
      const delay=await holdPatch(page,`**/api/projects/${p.id}/story`);
      try{
        await page.getByRole('button',{name:'保存故事',exact:true}).click();await delay.wait();
        if(await input.isDisabled()){delay.release();return}
        await input.fill('保存中继续写的故事 B');delay.release();
        await expect.poll(async()=>(await call(`/projects/${p.id}`)).document.story.synopsis).toBe('第一次提交的故事 A');
        await expect(page.getByRole('status').filter({hasText:'故事已保存'})).toBeVisible();await page.reload();
        await page.getByRole('button',{name:'故事',exact:true}).click();await page.getByRole('button',{name:'编辑故事',exact:true}).click();await expect(page.getByRole('textbox',{name:'故事内容',exact:true})).toHaveValue('保存中继续写的故事 B');
        await page.getByRole('button',{name:'保存故事',exact:true}).click();
        await expect.poll(async()=>(await call(`/projects/${p.id}`)).document.story.synopsis).toBe('保存中继续写的故事 B');
      }finally{delay.release();await delay.remove()}
    });
    await check('bible-save-retains-later-edit',async page=>{
      const p=await video(false);await page.goto(`${web}/?project=${p.id}`);await page.getByText('编辑人物与场景',{exact:true}).click();
      const input=page.getByRole('textbox',{name:'人物 1 固定描述',exact:true});await input.fill('第一次提交的人物描述 A');
      const delay=await holdPatch(page,`**/api/projects/${p.id}/story`);
      try{
        await page.getByRole('button',{name:'保存人物与场景',exact:true}).click();await delay.wait();
        if(await input.isDisabled()){delay.release();return}
        await input.fill('保存中继续写的人物描述 B');delay.release();
        await expect(page.getByRole('status').filter({hasText:'人物与场景已保存'})).toBeVisible();await page.reload();
        await page.getByRole('button',{name:'故事',exact:true}).click();await page.getByText('编辑人物与场景',{exact:true}).click();await expect(page.getByRole('textbox',{name:'人物 1 固定描述',exact:true})).toHaveValue('保存中继续写的人物描述 B');
        await page.getByRole('button',{name:'保存人物与场景',exact:true}).click();
        await expect.poll(async()=>(await call(`/projects/${p.id}`)).document.story.characters[0].description).toBe('保存中继续写的人物描述 B');
      }finally{delay.release();await delay.remove()}
    });
    await check('video-project-switch-resets-consent',async page=>{
      await call('/settings/model','PATCH',{input_price_per_million:null,output_price_per_million:null});
      const a=await video(false),b=await video(false);await page.goto(`${web}/?project=${a.id}`);
      await page.getByRole('button',{name:'⚙ 设置',exact:true}).click();
      const consent=page.getByRole('checkbox',{name:'我接受价格未知时按上述调用次数执行，费用可能无法预估。',exact:true});await consent.check();
      await page.getByRole('navigation',{name:'项目列表',exact:true}).getByRole('button',{name:b.title}).click();
      await expect(page.locator('.toolbar-title strong')).toHaveText(b.title);await page.getByRole('button',{name:'⚙ 设置',exact:true}).click();
      await expect(consent).not.toBeChecked();
    });
    await check('photo-address-change-resets-consent',async page=>{
      await call('/photo-settings/image','PATCH',{estimated_price_per_image:null});
      const p=await photo();await page.goto(`${web}/?photo_project=${p.id}&photo_view=settings`);
      const consent=page.getByRole('checkbox',{name:'我接受图片价格未知时按上述次数执行，费用可能无法预估。',exact:true});await consent.check();
      await page.getByRole('textbox',{name:'图片服务地址',exact:true}).fill('https://different-image-model.invalid/v1');
      await page.getByRole('button',{name:'保存图片设置',exact:true}).click();
      await expect(page.getByRole('status').filter({hasText:'图片设置已保存'})).toBeVisible();
      await expect(consent).not.toBeChecked();await expect(page.getByRole('button',{name:'批准图片调用',exact:true})).toBeDisabled();
    });
  }catch(e){report.blocked=String(e.stack||e)}
  finally{
    await browser?.close();
    if(isolated){
      for(const [url,id] of created)try{await call(`${url}/${id}`,'DELETE')}catch(e){report.cleanupErrors.push(String(e))}
      if(originalModel){const {id,key_present,paid_calls_enabled,...patch}=originalModel;try{await call('/settings/model','PATCH',patch)}catch(e){report.cleanupErrors.push(String(e))}}
      if(originalImage){const {mode,base_url,model,size,response_format,estimated_price_per_image,price_date}=originalImage;try{await call('/photo-settings/image','PATCH',{mode,base_url,model,size,response_format,estimated_price_per_image,price_date})}catch(e){report.cleanupErrors.push(String(e))}}
      for(const [product,state] of [['video',originalVideoPosition],['photo',originalPhotoPosition]])if(state)try{const {project_id,conversation_id,view,side}=state;await call(`/workspace-state/${product}`,'PATCH',{project_id,conversation_id,view,side})}catch(e){report.cleanupErrors.push(String(e))}
    }
    await api.dispose();
    report.status=report.blocked?'blocked':report.checks.some(c=>c.status==='failed')||report.cleanupErrors.length?'failed':'passed';
    fs.writeFileSync(path.join(dir,'report.json'),JSON.stringify(report,null,2));console.log('Evidence: '+dir);if(report.status!=='passed')process.exitCode=1;
  }
}
main().catch(e=>{console.error(e);process.exitCode=1});
