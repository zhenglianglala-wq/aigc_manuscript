const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'/Users/zhengliang/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');

test('browser media preparation resizes images and cleans up failed video URLs',async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE||chromium.executablePath()});
 try{
  const page=await browser.newPage();
  const source=ts.transpileModule(fs.readFileSync(path.join(__dirname,'media.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
  await page.addScriptTag({type:'module',content:source+'\nwindow.prepareMedia=prepareMedia;'});
  const result=await page.evaluate(async()=>{
   const canvas=document.createElement('canvas');canvas.width=2600;canvas.height=1300;canvas.getContext('2d').fillRect(0,0,2600,1300);
   const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
   const prepared=await window.prepareMedia(new File([blob],'wide.png',{type:'image/png'}),new AbortController().signal);
   const decoded=await createImageBitmap(await (await fetch(prepared.frames[0].data_url)).blob());
   const output={width:decoded.width,height:decoded.height,type:prepared.media_type,count:prepared.frames.length,jpeg:prepared.frames[0].data_url.startsWith('data:image/jpeg;base64,'),oversized:false,cancelled:false,videoFailed:false,revoked:0};decoded.close();
   try{await window.prepareMedia(new File([new Uint8Array(20*1024*1024+1)],'large.png',{type:'image/png'}),new AbortController().signal)}catch(e){output.oversized=e.message.includes('20 MiB')}
   const abort=new AbortController();abort.abort();try{await window.prepareMedia(new File([blob],'cancel.png',{type:'image/png'}),abort.signal)}catch(e){output.cancelled=e.name==='AbortError'}
   const original=URL.revokeObjectURL;URL.revokeObjectURL=(url)=>{output.revoked++;original.call(URL,url)};
   try{await window.prepareMedia(new File(['not a video'],'bad.mp4',{type:'video/mp4'}),new AbortController().signal)}catch(e){output.videoFailed=e.message.includes('解码')}
   finally{URL.revokeObjectURL=original}
   return output;
  });
  assert.deepEqual(result,{width:1280,height:640,type:'image',count:1,jpeg:true,oversized:true,cancelled:true,videoFailed:true,revoked:1});
 }finally{await browser.close()}
});

test('browser samples six ordered JPEG frames from a real synthetic WebM',{skip:!process.env.FFMPEG_EXECUTABLE},async()=>{
 const os=require('node:os'),cp=require('node:child_process');
 const temporary=fs.mkdtempSync(path.join(os.tmpdir(),'style-media-'));
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE||chromium.executablePath()});
 try{
  const page=await browser.newPage();
  const source=ts.transpileModule(fs.readFileSync(path.join(__dirname,'media.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
  await page.addScriptTag({type:'module',content:source+'\nwindow.prepareMedia=prepareMedia;'});
  const jpegFrames=await page.evaluate(()=>{const canvas=document.createElement('canvas');canvas.width=160;canvas.height=90;const ctx=canvas.getContext('2d');return Array.from({length:20},(_,i)=>{ctx.fillStyle=`hsl(${i*18},100%,50%)`;ctx.fillRect(0,0,160,90);return canvas.toDataURL('image/jpeg').split(',')[1]})});
  const video=path.join(temporary,'synthetic.webm');
  cp.execFileSync(process.env.FFMPEG_EXECUTABLE,['-v','error','-f','image2pipe','-vcodec','mjpeg','-r','10','-i','pipe:0','-c:v','libvpx','-f','webm',video],{input:Buffer.concat(jpegFrames.map(frame=>Buffer.from(frame,'base64')))});
  const result=await page.evaluate(async bytes=>{let revoked=0;const original=URL.revokeObjectURL;URL.revokeObjectURL=url=>{revoked++;original.call(URL,url)};try{const prepared=await window.prepareMedia(new File([Uint8Array.from(bytes)],'synthetic.webm',{type:'video/webm'}),new AbortController().signal);return {count:prepared.frames.length,duration:prepared.duration_seconds,times:prepared.frames.map(f=>f.at_seconds),jpeg:prepared.frames.every(f=>f.data_url.startsWith('data:image/jpeg;base64,')),unique:new Set(prepared.frames.map(f=>f.data_url)).size,revoked}}finally{URL.revokeObjectURL=original}},[...fs.readFileSync(video)]);
  assert.equal(result.count,6);assert.equal(result.duration,2);assert.deepEqual(result.times,[0,.4,.8,1.2,1.6,1.9]);assert.equal(result.jpeg,true);assert.equal(result.unique,6);assert.equal(result.revoked,1);
 }finally{await browser.close();fs.rmSync(temporary,{recursive:true,force:true})}
});
