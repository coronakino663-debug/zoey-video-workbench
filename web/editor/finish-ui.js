const finishDB={cuts:[],handoffs:[],returns:[],deliveries:[],notes:[]};
let finishTag='', finishResume=null;
let finishPoll=null, finishReading=false, finishSignature='', finishLoaded=false, finishError='', finishBusy='', finishOptions={mode:'ai',showTitle:false,titleStyle:'gold',guestStyle:'auto'};
function confirmedClips(){
 return allClips().filter(c=>allowed(c)&&s.edits[c.id]?.versions.some(v=>v.confirmed&&v.id===s.edits[c.id].handoff));
}
function finishPrefs(){return s.finishing??={selections:{},assets:{}}}
function stageCuts(step=s.step){
 return step===4?[...finishDB.cuts,...finishDB.handoffs]:finishDB.cuts;
}
function clipCuts(){return stageCuts().filter(r=>r.clip===s.focus)}
function currentCut(id=s.focus){const list=stageCuts().filter(r=>r.clip===id);return list.find(r=>r.id===finishPrefs().selections[id])||list.find(r=>r.version===s.edits[id]?.handoff)||list[0]}
function currentAsset(r){if(s.step!==4||!r)return 'preview';const pick=finishPrefs().assets[r.id]??finishDB.returns.find(x=>x.cut===r.id)?.id;return pick&&finishDB.returns.some(x=>x.id===pick&&x.cut===r.id)?pick:'preview'}
function cutLabel(r){if(r.handoffNumber)return '历史 · V'+r.version+' · 剪辑 '+String(r.handoffNumber).padStart(2,'0');const list=finishDB.cuts.filter(x=>x.clip===r.clip).slice().reverse();return 'V'+r.version+' · 剪辑 '+String(list.findIndex(x=>x.id===r.id)+1).padStart(2,'0')}
const modeName=m=>({'manual':'人工调整精剪方案','ai':'Rea-Video AI 剪辑','base':'基础字幕','ai-muted':'Rea-Video 分析 · 关闭联动效果'}[m]);
const effectName=m=>({pop:'重点词弹入 ＋ 叮',shrink:'缩小画面 ＋ 扩音器'}[m]||'保留原声与构图');
const assetHref=(r,asset,download=false)=>apiRoot+'/artifact/'+r.id+'/'+asset+(download?'?download=1':'');
async function apiFinish(path,payload){
 const res=await taskFetch(path,payload===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const obj=await res.json().catch(()=>({error:'请通过已启动的本机原型打开此页'}));
 if(!res.ok)throw Object.assign(Error(obj.error||'本机服务未完成请求'),{code:obj.code});
 return obj;
}
async function readFinish(force=false){
 if(!server||finishReading)return;
 finishReading=true;
 try{
  const response=await taskFetch('/cuts',{cache:'no-store',headers:finishTag?{'If-None-Match':finishTag}:{}});
  if(response.status===304){if((force||finishError)&&s.step>=3){finishError='';drawFinish()}return}
  if(!response.ok)throw Error('读取剪辑记录失败');
  const result=await response.json();finishTag=response.headers.get('ETag')||'';
  const stamp=JSON.stringify(result);
  const redraw=force||stamp!==finishSignature||!!finishError;
  Object.assign(finishDB,result);finishSignature=stamp;finishLoaded=true;finishError='';
  if(redraw&&s.step>=3)drawFinish();
 }catch(error){finishError=error.message;if(s.step>=3)drawFinish()}
 finally{finishReading=false;clearTimeout(finishPoll);if(s.step>=3)finishPoll=setTimeout(()=>readFinish(),finishDB.cuts.some(r=>['queued','running'].includes(r.status)||r.draft==='running')?1200:6500)}
}
// A source check belongs to one selected cut and draft state. Ignore late replies after switching.
let draftCheck=null;
function checkDraftSource(r){
 const key=[r.id,r.draft,r.draftError].join('|');
 if(draftCheck?.key===key)return draftCheck;
 const check={key,id:r.id,pending:true};
 draftCheck=check;
 apiFinish('/draft-source',{id:r.id}).then(result=>Object.assign(check,result))
  .catch(error=>{check.error=error.message})
  .finally(()=>{check.pending=false;if(draftCheck===check&&s.step===4)drawFinish()});
 return check;
}
function draftControls(r){
 const installed=!!r.draftName;
 const check=installed||r.draft==='running'?null:checkDraftSource(r);
 const busy=finishBusy?' disabled':'';
 let action;
 if(check?.required){
  action='<small class="amber">'+h(check.message)+'</small><button class="primary" data-f="relink"'+busy+'>重新关联原片</button>';
 }else if(check?.error){
  action='<small class="amber">'+h(check.error)+'</small><button data-f="checkSource">重新检查原片</button>';
 }else if(check?.pending){
  action='<button disabled>正在检查原片…</button>';
 }else if(installed||r.draft==='ready'){
  action='<button class="primary" data-f="launch"'+busy+'>打开剪映继续精剪 ↗</button><small>请在剪映首页选择对应草稿。</small>';
 }else{
  const label=r.draft==='running'?'正在生成独立轨道…':r.draft==='failed'?'重试生成草稿':r.subject?'使用已打码底片生成草稿':'生成独立轨道草稿';
  action='<button data-f="draft"'+(r.draft==='running'?' disabled':busy)+'>'+label+'</button>';
 }
 if(r.draft==='ready')action+=finishLink(r,'draft','下载本机引用草稿 ZIP');
 if(r.draftError&&!check?.required)action+='<small class="amber">'+h(r.draftError)+'</small>';
 return action;
}
function openFinish(step,kind){
 draftCheck=null;
 close();stop();voice=null;
 const eligible=confirmedClips();
 if(!eligible.some(c=>c.id===s.focus)&&!stageCuts(step).some(r=>r.clip===s.focus)&&eligible.length)s.focus=eligible[0].id;
 s.step=step;
 if(step===4&&!clipCuts().length&&stageCuts(4).length)s.focus=stageCuts(4)[0].clip;
 if(kind==='return'&&currentCut())finishPrefs().assets[currentCut().id]='preview';
 changed();render();window.scrollTo({top:0,behavior:'instant'});
}
$('finishVideo').addEventListener('loadedmetadata',()=>{
 const v=$('finishVideo'),resume=finishResume;finishResume=null;
 if(v.videoWidth&&v.videoHeight)v.style.aspectRatio=v.videoWidth+' / '+v.videoHeight;
 if(resume&&Number.isFinite(v.duration)){
  v.currentTime=Math.min(Math.max(0,v.duration-.1),resume.at);
  if(resume.play)v.play().catch(()=>{});
 }
});
function finishLink(r,asset,label){return '<a class="filelink" href="'+assetHref(r,asset,true)+'" download>'+label+'</a>'}
function statPill(r){const st=r.status==='ready'?'可审片':r.status==='failed'?'失败':r.status==='cancelled'?'已停止':r.status==='queued'?'排队中':'处理中';return '<span class="pill '+(r.status==='ready'?'good':'warn')+'">'+st+'</span>'}
function emptyFinish(text,action,label){return '<div class="no-preview"><b>'+h(text)+'</b>'+(action?btn(action,label,'quiet'):'')+'</div>'}
function drawFinish(){
 markRoute();
 const c=clip(), ed=s.edits[s.focus],v=allowed(c)&&ed?.versions.find(x=>x.confirmed&&x.id===ed.handoff),r=currentCut(), four=s.step===4;

 useSource(c);
 const clips=allClips().filter(x=>confirmedClips().some(y=>x.id===y.id)||stageCuts().some(y=>y.clip===x.id));
 $('fLeft').innerHTML='<div class="head"><h2>已确认高光</h2></div><div class="cliplist">'+(clips.length?clips.map(x=>'<button data-f="clip" data-id="'+h(x.id)+'" class="finish-clip '+(x.id===s.focus?'picked':'')+'"><span class="id">'+h(x.id)+'</span><span><b>'+h((four&&currentCut(x.id)?.videoTitle)||s.edits[x.id]?.versions.find(v=>v.id===s.edits[x.id]?.handoff)?.d.name||x.label)+'</b><small>'+ (allowed(x)?'确认稿 V'+s.edits[x.id]?.handoff:'历史剪辑')+'</small></span></button>').join(''):'<p class="help">在 02 确认后，高光会出现在这里。</p>')+'</div><div class="sub"><h3>剪辑版本</h3>'+(clipCuts().length?clipCuts().map(x=>'<button data-f="pick" data-id="'+x.id+'" class="cut-opt '+(x.id===r?.id?'picked':'')+'"><span><b>'+cutLabel(x)+'</b><small>'+(profileName(x)||(x.options.engine?'Rea-Video AI 剪辑':x.options.mode==='base'?'基础字幕':'AI 剪辑'))+(x.options.showTitle?' · 含标题':'')+'</small></span>'+statPill(x)+'</button>').join(''):'<small>本条尚未生成剪辑版本。</small>')+'</div>';
 $('fMode').textContent=four?'04 / 剪映与交付':'03 / AI 剪辑';$('fTitle').textContent=(four&&r?.videoTitle)||r?.name||v?.d.name||'成片预览';
 $('fVersion').textContent=r?cutLabel(r):v?'确认稿 V'+v.id:'等待确认稿';
 const asset=currentAsset(r),ready=server&&r?.status==='ready';
 const working=clipCuts().some(x=>x.version===v?.id&&['running','queued'].includes(x.status));
 const actualReturn=finishDB.returns.find(x=>x.cut===r?.id&&x.id===asset);
 const media=$('finishVideo');
 const url=ready?assetHref(r,asset):'';
 if((media.getAttribute('src')||'')!==url){
  const continuity=r?r.clip+'/'+r.version:'';
  finishResume=ready&&continuity===media.dataset.timeline?{at:media.currentTime,play:!media.paused}:null;
  media.dataset.timeline=continuity;media.poster=ready&&asset==='preview'?assetHref(r,'poster'):'';
  media.pause();if(url)media.setAttribute('src',url);else media.removeAttribute('src');media.load()}
 media.classList.toggle('hide',!url);$('finishEmpty').classList.toggle('hide',!!url);
 $('finishEmpty').innerHTML=url?'':emptyFinish(!server?'请在本机服务中打开原型':finishError||(!finishLoaded?'读取剪辑记录…':r?r.phase:v?'确认稿已就绪，可以开始剪辑':'先在 02 确认一条高光'),!v&&!r?'step2':null,'返回文案编辑');
 const fx=r?.effect;
 const feedback=finishDB.notes.filter(n=>n.cut===r?.id&&n.asset===asset);
 const noteList=feedback.length?'<div class="note-list">'+feedback.map(n=>'<p><button data-f="seek" data-ms="'+n.at+'" class="small">'+time(n.at)+'</button> '+h(n.text)+'</p>').join('')+'</div>':'';
 if(!four){
  const timeline=ready?r.captions.map(([a,b,t],i)=>'<button class="cue '+(r?.nodes?.some(n=>n.enabled&&n.first<=i&&i<=n.last)||fx?.cue===i?'cue-fx':'')+'" data-f="seek" data-ms="'+a+'"><span>'+time(a)+'</span>'+h(t)+'</button>').join(''):'';
  $('fUnder').innerHTML=(ready&&r.mediaAdaptation?'<div class="sub"><b>'+h(r.mediaAdaptation)+'</b></div>':'')+(ready&&r.colorAdaptation?'<div class="sub"><b>'+h(r.colorAdaptation)+'</b><p>已自动适配，原片保留。请核对肤色、屏幕文字与亮部细节。</p></div>':'')+(ready?auditPanel(r):'')+(ready?compareTemplates(r):'')+(ready&&r.template?.startsWith('zoey-seven-')?nodePanel(r):'')+(ready?'<div class="sub"><div class="spread"><h3>字幕与效果时间线</h3><small>'+duration(r.duration)+' · '+r.ranges.length+' 段原片</small></div><div class="cue-list">'+timeline+'</div></div>':'')+
    (ready?'<div class="sub"><div class="spread"><h3>本版审片反馈</h3><button data-f="note" class="small">记录当前时间点</button></div>'+noteList+'</div>':'');
  $('fRight').innerHTML='<div class="head"><h2>剪辑设置</h2></div>'+subjectTools(r,v)+'<div class="sub stack">'+
   '<label class="field">处理方式<select id="finishMode">'+['ai','ai-muted','base'].map(m=>'<option value="'+m+'" '+(finishOptions.mode===m?'selected':'')+'>'+modeName(m)+'</option>').join('')+'</select></label>'+(finishOptions.mode==='base'?'':profilePicker())+'<label class="field">旁人遮挡<select id="finishGuestStyle"><option value="auto" '+(finishOptions.guestStyle!=='mosaic'?'selected':'')+'>帅哥贴纸 ＋ 底层打码</option><option value="mosaic" '+(finishOptions.guestStyle==='mosaic'?'selected':'')+'>仅马赛克</option></select><small>连续高置信度检测后才加贴纸。未满足条件时保留底层打码，仍需审片。</small></label>'+'<label class="wraprow"><input id="finishTitle" type="checkbox" '+(finishOptions.showTitle?'checked':'')+'> 将已选发布标题入画</label>'+'<label class="field">已选标题字效<select id="finishTitleStyle"><option value="gold" '+(finishOptions.titleStyle==='gold'?'selected':'')+'>浅金光晕 · 收光显字</option><option value="gold-native" '+(finishOptions.titleStyle==='gold-native'?'selected':'')+'>剪映原生金色花字 · 候选</option><option value="question-answer" '+(finishOptions.titleStyle==='question-answer'?'selected':'')+'>蓝白提问／粉色回答</option></select><small>仅在勾选标题入画时应用，标题文字取自 02。原生金色候选的网页预览为近似，最终外观以剪映回传为准。</small></label>'+(v?'<small>使用 02 确认稿 V'+v.id+' · '+h(v.d.title)+'</small>':'')+
   '<button class="primary" data-f="generate" '+(!server||!v||finishBusy||working?'disabled':'')+'>'+(finishBusy==='generate'?'正在提交…':working?'正在剪辑…':['failed','cancelled'].includes(r?.status)?'重新开始 AI 剪辑':'开始 AI 剪辑')+'</button><small>自动分析原片画面、编排效果并生成完整预览。离开页面后任务继续运行。</small></div>'+
   (r?.agent?'<div class="sub stack"><h3>Rea-Video 与 AI 的剪辑说明</h3>'+((r.agent.uncertainHighlightTerms||[]).length?'<small class="amber">疑词暂不做重点花字：'+h(r.agent.uncertainHighlightTerms.join('、'))+'。原字幕和声音保留；可回 02 校字或逐词核听后再生成。</small>':'')+storyBeatsPanel(r)+(r.agent.skippedNodes?.length?'<div class="help warning">'+r.agent.skippedNodes.length+' 个效果未通过校验，已跳过并保留原画与完整对白。请审看片段表达。</div>':'')+(r.agent.manualRevision?'<small>本版含人工调整，以下为初始 AI 说明。</small>':'')+(r.agent.guidance?'<small>已读取 Zoey 手册与参考手法：'+h(r.agent.guidance.referenceNames.join('、'))+'；未适用的手法可跳过。</small>':'')+'<p>'+h(r.nodes.filter(n=>n.enabled).map(n=>time(n.start)+'–'+time(n.displayEnd||n.end)+' '+designNames[n.type]+(n.labels.length?'「'+n.labels.join(' / ')+'」':'')).join('。')||'按确认稿生成基础字幕与风险提示')+'</p>'+'<small>本机 '+h(r.agent.model)+' · '+(r.agent.analysisCalls??r.agent.toolCalls)+(r.agent.analysisCalls!==undefined?' 次模型分析':' 次工具调用')+' · FFmpeg 渲染</small></div>':'')+
   (r?'<div class="sub stack"><div class="spread"><h3>'+cutLabel(r)+'</h3>'+statPill(r)+'</div><p>'+h(r.phase)+'</p>'+(ready?'<small>'+ (r.model?h(r.model):r.options.mode==='manual'?'沿用方案，未重新调用模型':'基础字幕规则')+' · 总耗时 '+r.elapsed.toFixed(1)+' 秒'+(r.model?' · 模型 '+r.modelSeconds.toFixed(1)+' 秒':'')+'</small><b>'+(r.template?.startsWith('zoey-seven-')?(r.nodes.filter(n=>n.enabled).length+' 处精剪节点 · 字幕中心 '+(r.subtitleY/320*100).toFixed(1)+'%'):effectName(fx?.type))+'</b>'+(r.profile?'<button class="quiet" data-f="refWatch" data-id="'+h(r.profile)+'">对照参考片 · '+h(profileName(r))+'</button>':'')+(fx?'<button class="quiet" data-f="seek" data-ms="'+fx.start+'">'+time(fx.start)+'　'+h(fx.quote)+'</button><small>'+h(fx.reason)+'</small>':'')+(r.fontNames?.caption?'<small>对白：'+h(r.fontNames.caption)+'<br>重点词：'+h(r.fontNames.accent)+'</small>':'')+'<button class="primary" data-f="to4">交给 04 剪映与交付 →</button>':'')+'</div>':'')+
   '<details class="sub"><summary>Zoey 画面语言与配套声音</summary>'+Object.entries(designNames).map(([k,name])=>'<p><b>'+h(name)+'</b><br>'+h(designNotes[k])+'</p>').join('')+'<p>本机可绑定指定音效，绑定前使用合成试听音。</p>'+Object.entries(soundNames).map(([k,n])=>'<label class="upload-btn">绑定「'+n+'」音频<input type="file" accept="audio/*" data-sound-kind="'+k+'"></label>').join('')+'</details>';
 }else{
  const returns=finishDB.returns.filter(x=>x.cut===r?.id);
  const delivered=finishDB.deliveries.find(x=>x.cut===r?.id&&x.asset===asset);
  $('fUnder').innerHTML=ready?'<div class="sub"><h3>选择要审的成片</h3>'+[{id:'preview',name:'03 审片 MP4',duration:r.duration},...returns].map(x=>'<button data-f="asset" data-id="'+x.id+'" class="cut-opt '+(x.id===asset?'picked':'')+'"><span>'+h(x.name)+'<small>'+ (x.id==='preview'?'AI 剪辑版':'剪映回传 · '+new Date(x.created*1000).toLocaleString('zh-CN')+(x.fps?' · '+h(x.width)+'×'+h(x.height)+' / '+h(x.fps)+' fps':''))+'</small></span><span class="mono">'+time(x.duration)+'</span></button>').join('')+'</div><div class="sub"><div class="spread"><h3>本版复核</h3><button class="small" data-f="note">记录当前时间点</button></div>'+noteList+'</div>':'';
  $('fRight').innerHTML='<div class="head"><h2>剪映与交付</h2></div>'+(ready?
   '<div class="sub stack"><h3>在剪映人工精剪</h3>'+(r.draftName?'<small>剪映首页草稿名　'+h(r.draftName)+'</small>':'')+(r.draftMedia?.length?'<small>导入的主视频文件　'+r.draftMedia.map(h).join('<br>')+'</small>':'')+(r.subject?'<small>本版使用已打码的底片，院长聚焦与旁人遮挡写入底片。字幕、标题、音效仍可分轨编辑，花字外观请在剪映复核。</small>':'<small>历史版本尚未应用院长与旁人打码。</small>')+'<small>画面、同期声、正文字幕和两处风险提示分轨。入画标题与提示音按本版方案生成。</small>'+(r.template?.startsWith('zoey-seven-')?'<small>'+nativeDetails+'</small>':'')+(r.draftWarnings?.length?'<div class="stack"><b>本版草稿需核对</b>'+r.draftWarnings.map(x=>'<small class="amber">'+h(x)+'</small>').join('')+'</div>':'')+''+
   draftControls(r)+'</div>'+
   '<div class="sub stack"><h3>取回人工精剪成片</h3><small>从剪映导出 MP4，回到此页选择文件。每次不同的回传会保留成独立版本。</small><label class="upload-btn">选择剪映导出的 MP4<input id="returnFile" type="file" accept="video/mp4,.mp4" '+(finishBusy?'disabled':'')+'></label><button class="quiet small" data-f="returnPath">从本机文件路径取回</button><small id="returnStatus" role="status">'+(finishBusy==='upload'?'正在回传并检查音画…':'')+'</small></div>'+
   '<div class="sub stack"><h3>保存本地交付</h3><small>当前选择　'+h(actualReturn?.name||'03 审片 MP4')+'</small>'+(actualReturn?.fps&&+actualReturn.fps!==+data.fps?'<small class="amber">原片 '+h(Number(data.fps))+' fps，回传 '+h(actualReturn.fps)+' fps，请复核运动和节奏。</small>':'')+(delivered?'<span class="pill good">已确认交付</span><small class="file-path">'+h(delivered.path)+'</small>'+'<button class="quiet" data-f="reveal">在 Finder 中显示</button>'+finishLink(r,asset,'另存此版 MP4'):'<button data-f="reviewDelivery" class="primary">复核并保存此版…</button>')+'</div>':'<div class="block"><p>先在 03 生成一版可审片的剪辑。</p><button data-f="to3">去 03 AI 剪辑</button></div>');
 }
 if(!server)$('fRight').insertAdjacentHTML('afterbegin','<div class="sub"><a class="filelink" href="http://127.0.0.1:8765/#0'+s.step+'">连接本机剪辑服务 ↗</a></div>');
 if(finishError)$('fRight').insertAdjacentHTML('afterbegin','<div class="sub amber">'+h(finishError)+' <button data-f="retry" class="small">重新连接</button></div>');
}
async function runFinish(action,b){
 if(action.startsWith('node')&&currentCut())return nodeAction(action,b,currentCut());
 if(action!=='note')snippetEnd=null;
 if(action==='checkSource'){draftCheck=null;drawFinish();return}
 if(action==='retry'){await readFinish(true);return}
 if(action==='clip'){s.focus=b.dataset.id;changed();drawFinish();return}
 if(action==='pick'){finishPrefs().selections[s.focus]=b.dataset.id;changed();drawFinish();return}
 if(action==='refWatch'){watchReference(b.dataset.id);return}
 if(action==='dropReaction'){profilePrefs()[s.focus]={...draftProfile(),reactionAsset:'',assetName:''};changed();drawFinish();return}
 const r=currentCut(),asset=currentAsset(r);
 if(action==='to4'||action==='to3'){openFinish(action==='to4'?4:3);return}
 if(action==='seek'){const m=$('finishVideo');if(m.hasAttribute('src')){m.currentTime=Number(b.dataset.ms)/1000;m.play().catch(()=>{})}return}
 if(action==='asset'&&r){finishPrefs().assets[r.id]=b.dataset.id;changed();drawFinish();return}
 if(action==='note'&&r){const at=Math.min(Math.round(($('finishVideo').currentTime||0)*1000),Math.round(($('finishVideo').duration||0)*1000));$('finishVideo').pause();modal('时间点反馈 · '+time(at),'<div class="stack"><label class="field">记录要调整的画面、字幕或声音<textarea id="finishNote" rows="3" maxlength="500"></textarea></label><button class="primary" data-f="saveNote" data-id="'+r.id+'" data-asset="'+asset+'" data-ms="'+at+'">保存反馈</button></div>');return}
 if(action==='reviewDelivery'&&r){modal('确认本地交付','<div class="stack"><p>高光 '+h(r.clip)+' · '+cutLabel(r)+'</p><b>'+h(asset==='preview'?'03 审片 MP4':finishDB.returns.find(x=>x.id===asset&&x.cut===r.id)?.name)+'</b><small>请核对院长聚焦、旁人及插镜人脸的打码、字幕与风险提示；剪映回传版请复看新增画面。确认后保存到本机交付目录。</small><button class="primary" data-f="saveDelivery" data-id="'+r.id+'" data-asset="'+asset+'">已复核，保存本地成片</button></div>');return}
 if(finishBusy||!server)return;
 finishBusy=action;
 try{
  if(action==='generate'){
   const cid=s.focus,v=s.edits[cid]?.handoff;if(!v)return;
   if(conflict||unavailable)throw Error('请先解决本机审稿保存状态');
   for(let i=0;(dirty||flushing)&&i<40;i++)await new Promise(res=>setTimeout(res,100));
   if(dirty||flushing)throw Error('02 尚未保存完成，请稍后重试');
   const inspected=await apiFinish('/media-options',{clip:cid,version:v});
   const saved=Object.fromEntries(inspected.sources.filter(x=>x.framing).map(x=>[x.key,x.framing]));
   const choices=await chooseMediaFraming(inspected.sources,saved);if(!choices)return;
   if(inspected.sources.some(x=>x.orientation==='landscape'&&!x.framing))await apiFinish('/media-options',{clip:cid,version:v,choices});
   const p=draftProfile(),profile=finishOptions.mode==='base'?'':p.profile;
   const cut=await apiFinish('/cut',{clip:cid,version:v,...finishOptions,profile,subject:{mode:'auto-presenter'},reactionAsset:p.reactionAsset});finishPrefs().selections[cid]=cut.id;changed();msg(cut.reused?'已复用同一剪辑版本':'已提交本条高光，自动跟踪主讲位置并继续剪辑');
  }else if((action==='relink'||action==='relinkPath')&&r){
   const cutId=b.dataset.id||r.id;
   let path;
   if(action==='relinkPath'){
    path=$('relinkPath').value.trim();
   }else{
    const picked=await fetch('/api/choose-sources',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({single:true})});
    const choice=picked.ok?await picked.json():{};
    if(choice.cancelled)return;
    path=choice.paths?.[0];
    if(!path){
     modal('重新关联原片','<label class="field">原片在这台 Mac 上的完整路径<input id="relinkPath"></label><button class="primary" data-f="relinkPath" data-id="'+h(cutId)+'">核对原片并继续生成</button>');
     return;
    }
   }
   await apiFinish('/draft',{id:cutId,path});
   if(action==='relinkPath')close();
   draftCheck=null;msg('已核对原片，正在为当前版本生成草稿');
  }else if(action==='draft'&&r){await apiFinish('/draft',{id:r.id});msg('草稿已加入本机队列')}
  else if(action==='launch'&&r){const reply=await apiFinish('/launch',{id:r.id});r.draftName=reply.name;r.draftMedia=reply.media;drawFinish();modal('已打开剪映','<p>请在剪映首页打开此草稿</p><b>'+h(reply.name)+'</b><p>若首页没有刷新，请先保存当前工程，退出并重新打开剪映。修改后导出 MP4，回此页取回。</p>')}
  else if(action==='returnPath'&&r){modal('从本机取回 MP4','<label class="field">剪映导出文件的完整路径<input id="returnPath" placeholder="/Users/…/成片.mp4"></label><button class="primary" data-f="loadReturnPath">读取并检查成片</button>')}
  else if(action==='loadReturnPath'&&r){const reply=await apiFinish('/return-path',{id:r.id,path:$('returnPath').value.trim()});finishPrefs().assets[r.id]=reply.asset;changed();close();msg('成片已留存，请复核后确认交付')}
  else if(action==='reveal'&&r){await apiFinish('/reveal',{id:r.id,asset})}
  else if(action==='saveNote'){await apiFinish('/feedback',{id:b.dataset.id,asset:b.dataset.asset,at:Number(b.dataset.ms),text:$('finishNote').value});close();msg('时间点反馈已保存')}
  else if(action==='saveDelivery'){const result=await apiFinish('/deliver',{id:b.dataset.id,asset:b.dataset.asset});close();msg(result.reused?'此版已保存':'成片已保存到本机交付目录')}
 }catch(error){
  if(error.code==='source_required'){draftCheck=null;if(s.step===4)drawFinish()}
  throw error;
 }finally{finishBusy='';await readFinish(true)}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-f]');if(b&&!b.disabled)runFinish(b.dataset.f,b).catch(err=>msg(err.message))});
document.addEventListener('change',async e=>{
 const field=e.target;
 if(field.id==='finishMode'){finishOptions.mode=field.value;drawFinish();return}
 if(field.id==='finishGuestStyle'){finishOptions.guestStyle=field.value;return}
 if(field.id==='finishTitleStyle'){finishOptions.titleStyle=field.value;return}
 if(field.id==='finishTitle'){finishOptions.showTitle=field.checked;return}
 if(field.id!=='returnFile'||finishBusy||!field.files?.length)return;
 const file=field.files[0],r=currentCut();if(!r)return;
 finishBusy='upload';drawFinish();
 try{
  const res=await taskFetch('/return/'+r.id,{method:'POST',headers:{'Content-Type':'video/mp4','X-Filename':encodeURIComponent(file.name)},body:file});
  const obj=await res.json();if(!res.ok)throw Error(obj.error||'回传失败');
  finishPrefs().assets[r.id]=obj.asset;changed();msg('成片音画检查通过，可播放复核');
 }catch(err){msg(err.message)}finally{finishBusy='';await readFinish(true)}
});

function auditPanel(r){
 const a=r.audit;if(!a)return '';
 const voices=(a.voiceEffects||[]).map(v=>'<small>'+h(time(v.startMs)+'–'+time(v.endMs)+' 扩音器 · '+v.state)+'</small>').join('');
 return '<details class="sub"><summary>成片自动检查 · '+a.checks.length+' 项通过'+(a.warnings.length?' · '+a.warnings.length+' 项待复核':'')+'</summary><div class="stack">'+a.checks.map(c=>'<small>✓ '+h(c.name)+' · '+h(c.detail)+'</small>').join('')+voices+a.warnings.map(x=>'<small class="amber">'+h(x)+'</small>').join('')+'<small>已保留 '+a.evidenceFrames+' 张效果关键帧用于核对。'+h(a.limits)+'</small>'+(a.contactSheets||[]).map(name=>'<a href="'+apiRoot+'/audit/'+r.id+'/'+encodeURIComponent(name)+'" target="_blank"><img loading="lazy" alt="成片效果关键帧" style="width:100%;border-radius:8px" src="'+apiRoot+'/audit/'+r.id+'/'+encodeURIComponent(name)+'"></a>').join('')+'</div></details>';
}

function storyBeatsPanel(r){
 const moments=r?.agent?.moments||[];
 if(moments.length)return '<details><summary>按表达选择效果 · AI 建议</summary><small>点击原话回看；每条设计可在精剪节点里关闭或调整。</small>'+moments.map(m=>{
  const effects=(r.nodes||[]).filter(n=>n.enabled&&n.evidence===m.quote), at=r.captions[m.first]?.[0];
  const issue=(r.agent.skippedNodes||[]).find(x=>x.id===m.id);
  return '<div class="sub">'+(at!==undefined?'<button class="small" data-f="seek" data-ms="'+at+'">'+time(at)+'</button> ':'')+'<b>'+h(m.role)+'</b><p>'+h(m.quote)+'</p><small>'+h(effects.map(n=>designNames[n.type]).join('、')||(issue?'设计未通过，保留原画和对白':'保留普通讲述'))+'</small></div>';
 }).join('')+'</details>';
 const beats=r?.agent?.beats||[];
 if(!beats.length)return '';
 return '<details><summary>整条节奏 · AI 建议</summary><small>按原话理解的表达作用，不改动已确认的文案和顺序。点击时间可回看。</small>'+beats.map(b=>'<div class="sub"><button class="small" data-f="seek" data-ms="'+b.start+'">'+time(b.start)+'–'+time(b.end)+'</button> <b>'+h(b.role)+'</b><p>'+h(b.reason)+'</p><small>'+h(b.quote)+'</small></div>').join('')+'</details>';
}
