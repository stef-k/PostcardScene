// Runs inside the trusted video controller closure. No text enters markup.
const root=document.querySelector("main")
const layers=plan.layers.map(layer=>({...layer,node:document.createElement("section"),cells:[]}))
const movie=layers.find(l=>l.kind==="video")
let settled=false,states=[],detached=false,animation,visible=false
let jobs=0
function detach(){
  retired=true
  pause()
  audioVolume=null
  video.removeAttribute("src")
  video.load()
  video.remove()
  if(movie)movie.cells=[]
  detached=video.muted&&video.paused&&!video.isConnected&&!video.hasAttribute("src")&&!video.currentSrc&&video.readyState===0
  return detached
}
function layout(){
  if(!innerWidth||!innerHeight){
    pause();root.hidden=true;return
  }
  root.hidden=false
  states=SceneLayout.paint(root,layers,innerWidth,innerHeight)
  if(movie&&!retired&&states[layers.indexOf(movie)]==="covered")detach()
}
function settle(){
  if(settled)return
  settled=true
  for(const layer of layers){
    layer.cells=layer.cells.filter(Boolean)
    if(layer.kind==="portrait_image_pair"&&layer.cells.length!==layer.assets.length)layer.cells=[]
  }
  if(movie&&frames&&video.paused&&video.muted&&!video.error&&video.readyState>=2){
    movie.cells=[{element:video,width:video.videoWidth,height:video.videoHeight}]
  }else detach()
  layout()
}
function finish(){
  if(!--jobs)settle()
}
function load(layer,asset,i){
  jobs++
  const img=new Image()
  img.src=asset.path
  const timeout=setTimeout(()=>img.removeAttribute("src"),3000)
  img.decode().then(()=>{
    if(!settled&&img.naturalWidth===asset.width&&img.naturalHeight===asset.height)
      layer.cells[i]={...asset,element:img}
  }).catch(()=>{}).finally(()=>{clearTimeout(timeout);finish()})
}
for(const layer of layers)layer.assets.forEach((asset,i)=>load(layer,asset,i))
if(movie&&movie.enabled){
  jobs++;video.muted=true
  video.requestVideoFrameCallback(frame)
  video.requestVideoFrameCallback(finish)
  video.addEventListener("error",finish,{once:true})
  video.src="media"
}
if(!jobs)settle()
setTimeout(settle,plan.ms)
window.postcardScene=action=>{
  if(action==="settle")settle()
  if(action==="detach")detach()
  if(action==="pause")animation?.finish()
  return {settled,detached,states,visible,ids:layers.map(l=>l.cells.map(c=>c.path||"video"))}
}
const readyToPublish=()=>settled&&!root.hidden&&states.some(s=>s==="ready"||s==="truncated")&&(retired?detached:video.paused&&video.muted&&!video.error&&video.readyState>=2)
new MutationObserver(()=>{
  if(!document.body.hasAttribute("data-prepared")){
    visible=true
    if(plan.fade)animation=SceneLayout.fade(root)
  }
}).observe(document.body,{attributes:true,attributeFilter:["data-prepared"]})
window.addEventListener("resize",()=>{
  if(!settled)return
  animation?.finish()
  const resume=wantsPlay
  pause()
  layout()
  if(resume&&!retired&&!root.hidden)play()
})
window.addEventListener("pagehide",()=>{animation?.cancel();detach()},{once:true})
