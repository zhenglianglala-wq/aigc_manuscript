export type UploadFrame={at_seconds:number;data_url:string};
function bitmapFrom(file:File,signal:AbortSignal){
 return new Promise<ImageBitmap>((resolve,reject)=>{
  let settled=false;const cleanup=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort)},fail=(e:unknown)=>{if(settled)return;settled=true;cleanup();reject(e)},abort=()=>fail(cancelled());
  const timer=setTimeout(()=>fail(new Error('图片解码超时，请换用较小的图片。')),15000);signal.addEventListener('abort',abort,{once:true});
  createImageBitmap(file).then(bitmap=>{if(settled){bitmap.close();return}settled=true;cleanup();resolve(bitmap)},fail);if(signal.aborted)abort();
 });
}
const cancelled=()=>new DOMException('操作已取消','AbortError');
function check(signal:AbortSignal){if(signal.aborted)throw cancelled()}
function jpeg(source:CanvasImageSource,width:number,height:number){
 if(!width||!height)throw new Error('素材没有可解码的画面。');
 const scale=Math.min(1,1280/Math.max(width,height)),canvas=document.createElement('canvas');
 canvas.width=Math.max(1,Math.round(width*scale));canvas.height=Math.max(1,Math.round(height*scale));
 const ctx=canvas.getContext('2d');if(!ctx)throw new Error('浏览器无法处理图片。');
 ctx.drawImage(source,0,0,canvas.width,canvas.height);return canvas.toDataURL('image/jpeg',0.82);
}
function event(target:HTMLVideoElement,name:string,signal:AbortSignal,begin:()=>void){
 return new Promise<void>((resolve,reject)=>{
  const cleanup=()=>{clearTimeout(timer);target.removeEventListener(name,done);target.removeEventListener('error',failed);signal.removeEventListener('abort',aborted)};
  const done=()=>{cleanup();resolve()},failed=()=>{cleanup();reject(new Error('视频无法解码，请使用浏览器支持的 MP4/WebM。'))},aborted=()=>{cleanup();reject(cancelled())};
  const timer=setTimeout(()=>{cleanup();reject(new Error('视频读取超时，请换用较短的视频。'))},15000);
  target.addEventListener(name,done,{once:true});target.addEventListener('error',failed,{once:true});signal.addEventListener('abort',aborted,{once:true});
  if(signal.aborted){aborted();return}try{begin()}catch(e){cleanup();reject(e)}
 });
}
export async function prepareMedia(file:File,signal:AbortSignal):Promise<{media_type:'image'|'video';duration_seconds:number;frames:UploadFrame[]}>{
 check(signal);
 if(file.type.startsWith('image/')){
  if(file.size>20*1024*1024)throw new Error('图片不能超过 20 MiB。');
  const bitmap=await bitmapFrom(file,signal);
  try{check(signal);return {media_type:'image',duration_seconds:0,frames:[{at_seconds:0,data_url:jpeg(bitmap,bitmap.width,bitmap.height)}]}}finally{bitmap.close()}
 }
 if(!file.type.startsWith('video/'))throw new Error('请选择图片或视频文件。');
 if(file.size>100*1024*1024)throw new Error('视频不能超过 100 MiB。');
 const video=document.createElement('video'),url=URL.createObjectURL(file);video.preload='auto';video.muted=true;video.playsInline=true;
 try{
  await event(video,'loadeddata',signal,()=>{video.src=url;video.load()});
  const duration=video.duration;if(!Number.isFinite(duration)||duration<=0||duration>120)throw new Error('视频时长必须在 0 至 120 秒之间。');
  const frames:UploadFrame[]=[];
  for(const ratio of [0,.2,.4,.6,.8,.95]){
   check(signal);const at=duration*ratio;
   if(Math.abs(video.currentTime-at)>.001)await event(video,'seeked',signal,()=>{video.currentTime=at});
   frames.push({at_seconds:at,data_url:jpeg(video,video.videoWidth,video.videoHeight)});
  }
  return {media_type:'video',duration_seconds:duration,frames};
 }finally{video.pause();video.removeAttribute('src');video.load();URL.revokeObjectURL(url)}
}
