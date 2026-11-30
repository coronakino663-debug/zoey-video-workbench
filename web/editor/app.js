'use strict';
const data=JSON.parse(document.getElementById('fixture').textContent);
const $=id=>document.getElementById(id), h=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const btn=(a,text,cls='',extra='')=>'<button data-a="'+a+'" class="'+cls+'" '+extra+'>'+text+'</button>';
const time=(ms,prec=true)=>{ms=Math.max(0,Math.round(ms||0));return String(Math.floor(ms/60000)).padStart(2,'0')+':'+String(Math.floor(ms/1000)%60).padStart(2,'0')+(prec?'.'+String(Math.floor(ms%1000/10)).padStart(2,'0'):'')};
const duration=x=>(x/1000).toFixed(2)+' 秒';
const copy=x=>JSON.parse(JSON.stringify(x));
const canonical=x=>JSON.stringify(x,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const equal=(x,y)=>canonical(x)===canonical(y);
const server=location.protocol==='http:'&&['127.0.0.1','localhost'].includes(location.hostname);
const apiRoot='/task/'+encodeURIComponent(data.taskId);
const taskFetch=(path,options)=>fetch(apiRoot+path,options);
const key='zoey-task-'+data.taskId, code='01-02';
const blank=()=>({step:1,focus:data.clips[0].id,decisions:{},custom:[],edits:{},mode:'card',next:data.clips.length+1});
let s=blank(),rev=0,dirty=0,flushing=false,conflict=false,unavailable=false,voice=null,frame=0,titlesBusy=false;
let selectedRows=new Set(),query='',modalData=null,toastTimer,selectedToken='',origURL='';
const cache=new Map(),video=$('video');
const sourceWords=data.words.map(([i,a,b,t,source])=>({i,last:i,a,b,t,source,x:t.trim()}));
const byOrdinal=new Map(sourceWords.map((w,n)=>[w.i,n]));
const allClips=()=>[...data.clips,...s.custom];
const clip=()=>allClips().find(c=>c.id===s.focus)||data.clips[0];
const allowed=c=>s.decisions[c.id]==='keep';
const keptClips=()=>allClips().filter(allowed);
const inClip=c=>sourceWords.slice(byOrdinal.get(c.first),byOrdinal.get(c.last)+1);
const unitPatterns=__WORD_GROUPS__;
const unitRevision=d=>d?(d.unitRevision||'v1'):'v2';
function units(c,d=s.edits[c.id]?.d){
 const revision=unitRevision(d),patterns=unitPatterns[revision];
 if(!patterns)throw Error('未知文字分组版本，请刷新工作台');
 const key=revision+'-'+c.first+'-'+c.last;
 if(cache.has(key))return cache.get(key);
 const raw=inClip(c),out=[];
 for(let i=0;i<raw.length;i++){
  let n=i,match='',buf=raw[i].x;
  for(let j=i+1;j<Math.min(i+5,raw.length)&&raw[j].a-raw[j-1].b<230;j++){
   buf+=raw[j].x;
   if(patterns.includes(buf)){n=j;match=buf}
  }
  const w=raw[i],end=raw[n];out.push({...w,last:end.i,b:end.b,x:match||w.x,t:raw.slice(i,n+1).map(v=>v.t).join('')});i=n;
 }
 cache.set(key,out);return out;
}
function originalDraft(c){const u=units(c,null);return {unitRevision:'v2',name:c.label,title:'',copy:'',keep:{},fix:{},heard:{},first:u[0].i,last:u.at(-1).i,titleBasis:''}}
function editor(c=clip()){return s.edits[c.id]??={d:originalDraft(c),versions:[],base:null,handoff:null,choices:null}}
const val=(w,d)=>d.fix[w.i]??w.x;
const inside=(w,d)=>w.i>=d.first&&w.i<=d.last;
const included=(w,d)=>inside(w,d)&&!d.keep[w.i];
const manuscript=(c,d)=>units(c,d).filter(w=>included(w,d)).map(w=>val(w,d)).join('');
const flagged=w=>/磁舱|多丹|空丹|止营|钱高|钱低|尾舱|运线|火车一半|居前四宝|遗损|移顺|先跌后掌|旅舰|零件点|需求区论|振五千|振一萬|拼吧|相影线|\d|%/.test(w.x);
function rows(list,limit=5900){const res=[];for(const w of list){let last=res.at(-1);if(!last||w.a-last.at(-1).b>480||w.a-last[0].a>=limit||/[。！？]$/.test(last.at(-1).t))res.push(last=[]);last.push(w)}return res}
let fullRows=rows(sourceWords.filter(w=>w.source===data.clips[0].sourceId),5000),activeSource=null;
function ranges(c,d){
 const u=units(c,d),active=u.filter(w=>inside(w,d));
 if(!active.length)return [];
 let cursor=active[0].a;const out=[];
 for(const w of active){if(!d.keep[w.i])continue;if(w.a>cursor)out.push([cursor,w.a]);cursor=Math.max(cursor,w.b);}
 const end=active.at(-1).b;if(end>cursor)out.push([cursor,end]);return out;
}
const total=rr=>rr.reduce((sum,[a,b])=>sum+b-a,0);
function getCues(c,d){
 const cues=[];let group;
 for(const w of units(c,d)){
  if(!included(w,d)){group=null;continue}
  const text=val(w,d);
  if(!group||w.a-group.b>340||w.a-group.a>2800||group.t.length+text.length>12||/^[但那所要]么|^但是|^所以/.test(text)&&group.t.length>5){
   group={a:w.a,b:w.b,t:text};cues.push(group);
  }else{group.b=w.b;group.t+=text}
 }
 return cues;
}
function msg(t){$('toast').textContent=t;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').textContent='',3400)}
function saveLabel(t){$('saveStatus').textContent=t}
function changed(){dirty++;if(!conflict)saveLabel('保存中…');flush()}
async function flush(){
 if(!dirty||flushing||conflict)return;
 if(unavailable){saveLabel('服务未连接 · 草稿待保存');return}
 flushing=true;
 const at=dirty,body=JSON.stringify({rev,state:s});
 try{
  if(server){
   const response=await taskFetch('/state',{method:'POST',headers:{'Content-Type':'application/json'},body});
   if(response.status===409){conflict=true;throw Error('其他窗口已保存，请处理冲突')}
   if(!response.ok)throw Error('保存失败，点此重试');
   rev=(await response.json()).rev;
  }else{
   const existing=JSON.parse(localStorage.getItem(key)||'null');
   if(existing&&existing.rev!==rev){conflict=true;throw Error('其他窗口已保存，请处理冲突')}
   localStorage.setItem(key,JSON.stringify({state:JSON.parse(body).state,rev:rev+1}));rev++;
  }
  dirty-=at;saveLabel('✓ '+(server?'已存本机':'已存此浏览器'));
 }catch(err){saveLabel(err.message);flushing=false;return}
 flushing=false;if(dirty)flush();
}
async function load(){
 try{
  let saved;if(server){const res=await taskFetch('/state',{cache:'no-store'});if(!res.ok)throw Error('读取失败');saved=await res.json()}
  else saved=JSON.parse(localStorage.getItem(key)||'null');
  if(saved?.state){s=saved.state;rev=saved.rev}unavailable=false;
  saveLabel('✓ '+(server?'任务已存本机':'浏览器存储'));
  document.getElementById('taskName').textContent=data.taskName;
  document.getElementById('taskMeta').textContent=Object.keys(data.sources).length+' 个实拍素材 · Zoey 剪辑流程';
 }catch{unavailable=true;saveLabel('读取失败 · 点击重连')}
 const entry=location.hash.match(/^#0([1234])(?:\/(\d+))?$/);
 if(entry){s.step=Number(entry[1]);if(entry[2]&&allClips().some(c=>c.id===entry[2]))s.focus=entry[2];else if(!confirmedClips().some(c=>c.id===s.focus)&&confirmedClips().length)s.focus=confirmedClips()[0].id}
 render(true);if(s.step===2&&allowed(clip()))prepareEditorial();
}
$('saveStatus').tabIndex=0;$('saveStatus').setAttribute('role','button');$('saveStatus').onclick=()=>{
 if(conflict){modal('处理版本冲突','<p>另一窗口已保存更新。当前窗口的编辑仍可导出。</p><div class="wraprow">'+btn('exportState','导出当前窗口副本')+btn('reloadState','载入已保存记录','primary')+'</div>');return}
 if(unavailable){if(dirty)backup();load();return}if(dirty)flush();else msg(server?'审稿与剪辑记录按当前任务保存在本机':'审稿保存在此浏览器')
};$('saveStatus').onkeydown=e=>{if(e.key==='Enter')$('saveStatus').click()};
addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
function backup(){const url=URL.createObjectURL(new Blob([JSON.stringify(s,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=data.taskId+'-审稿备份.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),500)}
function modal(title,body){$('dlgTitle').textContent=title;$('dlgBody').innerHTML=body;if(!$('dlg').open)$('dlg').showModal()}
function close(){if($('dlg').open)$('dlg').close()}
function stop(){video.pause();cancelAnimationFrame(frame)}
function rawRange(c){const u=units(c);return [[u[0].a,u.at(-1).b]]}
function useSource(c){
 const sid=c.sourceId;if(activeSource===sid)return;
 const source=data.sources[sid];if(!source)return;
 stop();activeSource=sid;Object.assign(data,source);fullRows=rows(sourceWords.filter(w=>w.source===sid),5000);selectedRows.clear();
 video.src=apiRoot+'/media/'+sid;
}
function syncMedia(seek=true){
 stop();const c=clip(),d=editor().d,edit=s.step===2;useSource(c);
 voice={rr:edit?ranges(c,d):rawRange(c),idx:0,mode:edit?'edited':'raw',cues:edit?getCues(c,d):[]};
 video.poster=c.poster||'';
 if(seek&&voice.rr.length){try{video.currentTime=voice.rr[0][0]/1000}catch{}}
 $('viewerTitle').textContent=edit?d.name:c.label;$('viewerMode').textContent=edit?'剪后预览':'候选原片';$('clipNo').textContent='高光 '+c.id;
 $('stageBadge').textContent=edit?'实时字幕 · 剪后原声':'原片 · 原声';
 for(const id of ['riskL','riskB','caption'])$(id).classList.toggle('hide',!edit);
 draw();updateTime();
}
function targetAt(t,rr){let offset=0;for(const [a,b] of rr){if(t<=b)return offset+Math.max(0,t-a);offset+=b-a}return offset}
function seekAt(t){if(!voice)return;const rr=voice.rr;let offset=t;for(let i=0;i<rr.length;i++){const [a,b]=rr[i];if(offset<b-a||i===rr.length-1){voice.idx=i;video.currentTime=Math.min(b,a+offset)/1000;break}offset-=b-a}updateTime()}
function updateTime(){
 if(!voice)return;const t=video.currentTime*1000,rr=voice.rr,len=total(rr),elapsed=targetAt(t,rr);
 $('playTime').textContent=time(elapsed,false)+' / '+time(len,true);$('sourceClock').textContent='原片 '+time(t);$('seek').value=len?Math.round(elapsed*1000/len):0;
 $('play').textContent=video.paused?'▶':'Ⅱ';$('play').setAttribute('aria-label',video.paused?'播放预览':'暂停预览');
 $('caption').textContent=voice.mode==='edited'?(voice.cues.find(q=>t>=q.a&&t<q.b)?.t||''):'';
}
function playFrame(){
 if(!voice||video.paused)return;
 const rr=voice.rr,t=video.currentTime*1000;
 if(!video.seeking&&rr[voice.idx]&&t>=rr[voice.idx][1]-15){
  if(voice.idx+1<rr.length){voice.idx++;video.currentTime=rr[voice.idx][0]/1000}
  else{stop();updateTime();return}
 }
 updateTime();frame=requestAnimationFrame(playFrame)
}
async function playNow(){try{await video.play();cancelAnimationFrame(frame);frame=requestAnimationFrame(playFrame)}catch{msg('视频未能播放，可在「素材信息」中重新关联本机原片')}}
function playToggle(){
 if(!video.paused){stop();updateTime();return}
 if(!voice?.rr.length){msg('当前没有保留内容');return}
 if(voice.mode==='listen')syncMedia();
 const rr=voice.rr,t=video.currentTime*1000;let i=rr.findIndex(([a,b])=>t>=a-10&&t<b-35);if(i<0){seekAt(0);i=0}voice.idx=i;playNow()
}
function listen(a,b){stop();voice={rr:[[Math.max(0,a-260),Math.min(data.duration,b+250)]],idx:0,mode:'listen',cues:[]};
 for(const id of ['riskL','riskB','caption'])$(id).classList.add('hide');$('stageBadge').textContent='原声核听';video.currentTime=voice.rr[0][0]/1000;draw();updateTime();playNow()}
function draw(){const cv=$('wave'),rc=cv.getBoundingClientRect();if(!rc.width||!voice)return;
 const ratio=devicePixelRatio||1;cv.width=rc.width*ratio;cv.height=30*ratio;const ctx=cv.getContext('2d');ctx.scale(ratio,ratio);const rr=voice.rr,len=total(rr);
 for(let x=0;x<rc.width;x+=4){let offset=x/rc.width*len,t=0;for(const [a,b] of rr){if(offset<=b-a){t=a+offset;break}offset-=b-a}const h=Math.max(2,Math.min(26,4.8*Math.sqrt(data.wave[Math.floor(t/200)]||0)));ctx.fillStyle=x%12?'#719788':'#a4d3bb';ctx.fillRect(x,(30-h)/2,2,h)}
 if(len){let off=0;for(const [a,b] of rr.slice(0,-1)){off+=b-a;ctx.fillStyle='#e3b876';ctx.fillRect(off/len*rc.width,0,2,30)}}
}
$('seek').oninput=()=>{if(voice)seekAt(total(voice.rr)*Number($('seek').value)/1000)};
$('wave').onclick=e=>{if(voice)seekAt(total(voice.rr)*e.offsetX/$('wave').clientWidth)};
video.addEventListener('timeupdate',updateTime);video.addEventListener('pause',updateTime);
video.addEventListener('loadedmetadata',()=>{if(voice?.rr.length)video.currentTime=voice.rr[0][0]/1000;$('vmsg').textContent='';updateTime()});
video.addEventListener('error',()=>{$('vmsg').textContent='原片未加载。请打开「素材信息」重新关联同名视频。'});
new ResizeObserver(draw).observe($('wave'));
function lineCards(){const list=s.step===1?allClips():keptClips();
 return list.map(c=>{const sel=c.id===s.focus,dec=s.decisions[c.id];const v=s.edits[c.id];const hand=v?.versions.find(x=>x.id===v.handoff);
 const source=c.manual?'人工补选':c.method;
 const label=dec==='drop'?'已移出':dec==='keep'?(hand&&equal(hand.d,v.d)?'已确认':v?.versions.length?'编辑中':'已保留'):'待初筛';
 return btn('focus','<span class="id">'+c.id+'</span><span class="grow"><strong>'+h(s.step===2&&v?.d.name?v.d.name:c.label)+'</strong><small>'+h(s.step===1&&source?source:c.theme)+' · '+(s.step===2&&v?'剪后 '+duration(total(ranges(c,v.d))):duration(total(rawRange(c))))+' · '+label+'</small></span>','clip'+(sel?' on':''),'data-id="'+c.id+'" aria-pressed="'+sel+'"')
 }).join('')
}
function left(){
 const aiCount=allClips().filter(c=>c.method==='AI 初筛'&&!c.manual).length;
 return '<div class="head spread"><h2>'+(s.step===1?'高光候选':'已保留高光')+'</h2><span class="pill">'+(s.step===1?'AI 初筛 '+aiCount:keptClips().length)+' 条</span></div><div class="cliplist">'+lineCards()+'</div><div class="block stack">'+btn('source','素材信息与预检','quiet full')+(s.step===1?btn('full','从完整转写补选','quiet full'):btn('step1','← 返回素材与分析','quiet full'))+'</div>'
}
function cardPanel(){
 const c=clip(),u=units(c);return '<div class="sub"><div class="spread"><h2>内容卡</h2><span class="pill">'+(c.manual?'手动补选':h(c.method||'候选片段'))+'</span></div><small>'+(c.method==='AI 初筛'&&!c.manual?'AI 初筛概括 · 请对照下方原话核对':'请对照下方原话核对')+'</small><p class="quote">'+h(c.why)+'</p><div class="metric"><div><small>源片区间</small><b style="font-size:12px">'+time(u[0].a)+' – '+time(u.at(-1).b)+'</b></div><div><small>片段时长</small><b>'+duration(total(rawRange(c)))+'</b></div></div></div><details class="sub"><summary>首尾原话与完整候选转写</summary><dl class="outline"><dt>开头原话</dt><dd>'+h(rows(u)[0].map(w=>w.x).join(''))+'</dd><dt>结尾原话</dt><dd>'+h(rows(u).at(-1).map(w=>w.x).join(''))+'</dd><dt>完整原话</dt><dd>'+h(u.map(w=>w.x).join(''))+'</dd></dl></details>'
}
function rightOne(){
 const c=clip(),kept=allowed(c);return '<div class="head spread"><h2>初筛决定</h2><span class="pill '+(kept?'good':'')+'">'+(kept?'已保留':s.decisions[c.id]==='drop'?'已移出':'待处理')+'</span></div><div class="sub stack"><h3>表达主题</h3><p>'+h(c.theme)+'</p><div class="help warning"><strong>核听与画面依赖</strong><small>AI 初筛基于转写，数字和术语仍需对照原声。</small><p>'+h(c.note)+'</p></div><div class="btns">'+btn('enter',kept?'进入 02 文案编辑 →':'保留并进入 02 →','primary')+'<div class="row">'+btn('keep',kept?'已保留':'仅保留','grow',kept?'disabled':'')+btn('drop',s.decisions[c.id]==='drop'?'恢复待选':'移出待选','quiet grow')+'</div></div></div><div class="sub stack"><h3>本批进度</h3><small>已保留 '+keptClips().length+' / '+allClips().length+' 条 · 片号跨阶段保留</small></div>'
}
function approvedText(c,d){return '<details class="sub"><summary>审核后文案与保留区间</summary><p class="scr">'+h(manuscript(c,d)||'尚无保留原话')+'</p><small class="mono">'+ranges(c,d).map(([a,b])=>time(a)+' – '+time(b)).join('　/　')+'</small></details>'}
let adviceBusy=false;
function currentAdvice(c,d){const a=editor(c).advice;return a?.basis===manuscript(c,d)?a:null}
async function reviewAdvice(){
 if(adviceBusy)return;const c=clip(),ed=editor(c),d=ed.d,basis=manuscript(c,d),source=rows(units(c)).map(r=>r.filter(w=>included(w,d)));
 const lines=source.map(r=>r.map(w=>val(w,d)).join(''));
 if(!basis){msg('请先保留原话');return}
 adviceBusy=true;render();
 let advice;
 try{
  if(!server)throw Error('文件模式');
  const r=await taskFetch('/advice',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rows:lines})});if(!r.ok)throw Error('本机模型未能生成意见');advice=await r.json()
 }catch{
  advice={model:'规则辅助 · AI 服务未响应',notes:source.flatMap((row,i)=>{const w=row.find(v=>flagged(v)&&!d.heard[v.i])||row.find(v=>['嗯','对吧','好吧'].includes(v.x));if(!w)return [];
   return [{row:i,action:flagged(w)?'listen':'trim',quote:val(w,d),note:flagged(w)?'请按原声核对术语或数值。':'可试听删去口癖后的衔接。'}]})}
 }
 adviceBusy=false;if(manuscript(c,ed.d)===basis){ed.advice={...advice,basis};changed()}
 if(s.step===2&&s.focus===c.id)render();msg('审稿建议已更新，删减由你决定')
}
function editPanel(){
 const c=clip(),d=editor(c).d,u=units(c);
 const advice=currentAdvice(c,d);
 function note(n){const item=advice?.notes.find(x=>x.row===n);if(!item)return '';const names={keep:'建议保留',trim:'建议删减',listen:'建议核听'};
  return '<div class="help" style="margin-top:6px"><strong>'+names[item.action]+'</strong>　“'+h(item.quote)+'” · '+h(item.note)+'</div>'}
 const list=rows(u).map((line,n)=>'<div class="srow"><div class="spread"><button class="quiet small mono" data-a="listenRow" data-n="'+n+'">▷ '+time(line[0].a)+'</button>'+btn('dropRow',line.every(w=>d.keep[w.i])?'恢复本段':'剪去本段','small quiet','data-n="'+n+'"')+'</div><div class="tokens">'+line.map(w=>btn('token',h(val(w,d)),['tok',d.keep[w.i]?'cut':'',!inside(w,d)?'trim':'',flagged(w)&&!d.heard[w.i]?'marked':'',d.fix[w.i]?'fixed':''].join(' '),'data-i="'+w.i+'" title="原话 '+h(w.x)+' · '+time(w.a)+' · 校字或删词"')).join('')+'</div>'+note(n)+'</div>').join('');
 return '<div class="sub spread"><div><h2>逐词审稿</h2><small>点词可回听、校字或剪掉对应音画。</small></div>'+'<div class="wraprow">'+btn('advice',adviceBusy?'审稿中…':'AI 审当前稿','small',adviceBusy?'disabled':'')+btn('edges','调起止','small quiet')+'</div></div>'+(advice?'<div class="help">'+h(advice.model)+' · 已定位 '+advice.notes.length+' 条建议</div>':'')+'<div class="script">'+list+'</div>'+approvedText(c,d)
}
function rightTwo(){
 const c=clip(),ed=editor(c),d=ed.d,text=manuscript(c,d),orig=manuscript(c,originalDraft(c));
 const options=ed.choices?.basis===text?ed.choices:text===orig&&c.titles?{items:c.titles,source:'样例备选',basis:text}:null;
 const unresolved=units(c).filter(w=>included(w,d)&&flagged(w)&&!d.heard[w.i]);
 const latest=ed.versions.find(v=>v.id===ed.handoff),active=latest&&equal(latest.d,d);
 return '<div class="head spread"><h2>项目与发布</h2><span class="pill '+(active?'good':'')+'">'+(active?'V'+latest.id+' 已确认':'工作稿')+'</span></div><div class="sub stack"><label class="field">网页项目名<input id="nameField" maxlength="80" value="'+h(d.name)+'"></label><label class="field">视频发布标题<input id="titleField" maxlength="120" placeholder="选择下方标题或自行填写" value="'+h(d.title)+'"></label><div><div class="spread"><h3>三个备选标题</h3>'+btn('titles',titlesBusy?'生成中…':'更新标题','small quiet',titlesBusy?'disabled':'')+'</div>'+
 (options?'<small>'+h(options.source)+' · 基于当前保留稿</small>'+options.items.map((v,i)=>btn('pickTitle','<b>0'+(i+1)+'</b>'+h(v),'titleopt'+(v===d.title?' on':''),'data-title="'+h(v)+'"')).join(''):'<p class="help">文案已改变，可基于当前保留稿更新三个标题。</p>')+
 (d.title&&d.titleBasis!==text?'<p class="amber">发布标题待复核。 '+btn('sameTitle','沿用当前标题','small')+'</p>':'')+'</div><label class="field">发布配文（可选）<textarea id="copyField" rows="2" maxlength="1500" placeholder="发布时随视频展示的文字">'+h(d.copy)+'</textarea></label></div>'+
 '<div class="sub stack"><div class="spread"><h3>待核听词</h3><span class="pill '+(unresolved.length?'warn':'good')+'">'+unresolved.length+' 处</span></div>'+ (unresolved.length?'<div class="tags">'+unresolved.slice(0,4).map(w=>btn('token',h(w.x)+' · '+time(w.a,false),'small quiet amber','data-i="'+w.i+'"')).join('')+(unresolved.length>4?btn('issues','全部 '+unresolved.length+' 处','small'):'')+'</div>':'<small>当前保留稿中的标记均已处理。</small>')+
 (data.targetDuration?'<p class="help">成片目标 '+data.targetDuration.min+'–'+data.targetDuration.max+' 秒 · 当前 '+duration(total(ranges(c,d)))+'</p>':'')+'<div class="btns">'+btn('checkpoint','保存版本','quiet')+btn('confirm','确认稿件，交给 03 →','primary')+'</div></div>'
}
function markRoute(){history.replaceState(null,'',apiRoot+'/#0'+s.step+'/'+s.focus)}
function render(media=false){
 if(s.step===2&&!allowed(clip()))s.step=1;
 markRoute();
 document.querySelectorAll('.steps button').forEach((el,i)=>{el.classList.toggle('on',i===s.step-1);if(i===s.step-1)el.setAttribute('aria-current','step');else el.removeAttribute('aria-current')});
 const finishing=s.step>=3;
 $('reviewGrid').classList.toggle('hide',finishing);$('finishGrid').classList.toggle('hide',!finishing);
 document.querySelector('.intro [data-a=versions]').classList.toggle('hide',finishing);
 if(finishing){stop();drawFinish();readFinish();return}
 clearTimeout(finishPoll);$('finishVideo').pause();
 $('left').innerHTML=left();$('center').innerHTML=s.step===1?cardPanel():editPanel();$('right').innerHTML=s.step===1?rightOne():rightTwo();
 if(s.step===1&&(data.analysisFailed||data.hasFailedSources))$('right').insertAdjacentHTML('afterbegin','<div class="sub stack"><strong class="amber">'+(data.analysisFailed?'AI 分析失败':'部分高光筛选未完成')+'</strong><small>原始转写仍可审阅。重试会保留已有审稿，从未完成的素材中补选高光。</small>'+btn('retryAnalysis','重试 AI 分析','primary')+'</div>');
 if(media)syncMedia();else $('viewerTitle').textContent=s.step===2?editor().d.name:clip().label;
}
function storeVersion(c,kind){
 const e=editor(c),d=e.d;const identical=e.versions.find(v=>equal(v.d,d));
 if(identical){e.base=identical.id;if(kind==='确认'){identical.confirmed=true;e.handoff=identical.id}return identical}
 const v={id:(e.versions.at(-1)?.id||0)+1,parent:e.base,at:new Date().toISOString(),kind,confirmed:kind==='确认',d:copy(d)};
 e.versions.push(v);e.base=v.id;if(v.confirmed)e.handoff=v.id;return v;
}
function retain(c){s.decisions[c.id]='keep';if(!editor(c).versions.length)storeVersion(c,'保留原稿')}
function focusClip(id,step){stop();s.focus=id;s.step=step;selectedRows.clear();changed();render(true);if(step===2&&allowed(clip()))prepareEditorial()}
async function prepareEditorial(){
 if(!server||unavailable||conflict||titlesBusy||adviceBusy)return;
 const c=clip(),ed=editor(c),basis=manuscript(c,ed.d);if(!basis)return;
 ed.autoAttempts||={};
 if(ed.choices?.basis!==basis&&ed.autoAttempts.titles!==basis){ed.autoAttempts.titles=basis;changed();await titles()}
 if(s.step!==2||s.focus!==c.id||manuscript(c,ed.d)!==basis)return;
 if(ed.advice?.basis!==basis&&ed.autoAttempts.advice!==basis){ed.autoAttempts.advice=basis;changed();await reviewAdvice()}
}
function refreshEdit(){const t=video.currentTime*1000,st=document.querySelector('.script')?.scrollTop||0;
 render(true);if(voice?.rr.length)seekAt(Math.min(total(voice.rr),targetAt(t,voice.rr)));
 if(document.querySelector('.script'))document.querySelector('.script').scrollTop=st;changed()}
function issueDialog(){
 const c=clip(),d=editor().d,u=units(c).filter(w=>included(w,d)&&flagged(w));
 modal('逐项核听','<div class="help warning">'+h(c.note)+'</div>'+u.map(w=>btn('token','<span>'+h(w.x)+'　'+time(w.a)+'</span><span>'+(d.heard[w.i]?'已核听':'待核听')+' →</span>','issue','data-i="'+w.i+'"')).join(''));
}
function tokenDialog(i){
 const c=clip(),d=editor().d,u=units(c),w=u.find(w=>w.i===i);if(!w)return;selectedToken=w.i;const n=u.indexOf(w);
 modal('原词校对','<div class="spread"><strong>“'+h(w.x)+'”</strong><time>'+time(w.a)+' – '+time(w.b)+'</time></div><p class="muted">'+h(u.slice(Math.max(0,n-6),n+7).map(v=>v===w?'〔'+v.x+'〕':v.x).join(''))+'</p>'+
 '<div class="stack"><div>'+btn('audition','▷ 回听这处原声','quiet')+'</div><label class="field">校对后的字幕<input id="fixField" value="'+h(val(w,d))+'" maxlength="12"></label><small>校字沿用本词时间码，剪去原词才会删减画面和声音。</small>'+
 '<label><input id="heardField" type="checkbox" '+(d.heard[i]?'checked':'')+'> 已回听并核对这处原话</label>'+
 '<div class="wraprow">'+btn('saveToken','应用校对','primary')+btn('cutToken',d.keep[i]?'恢复这个词的音画':'剪去这个词的音画',d.keep[i]?'quiet':'quiet danger')+'</div></div>');
}
function edgeDialog(){
 const c=clip(),d=editor().d,u=units(c);
 const opts=(prop,end)=>u.map(w=>'<option value="'+w.i+'" '+(d[prop]===w.i?'selected':'')+'>'+time(end?w.b:w.a)+'　'+h(w.x)+'</option>').join('');
 modal('调整保留起止','<div class="stack"><label class="field">从哪个原词开始<select id="edgeFirst">'+opts('first',false)+'</select></label><label class="field">到哪个原词结束<select id="edgeLast">'+opts('last',true)+'</select></label><small>起止吸附到原词边界。已剪词和已校对文字会保留。</small>'+btn('applyEdges','应用起止','primary')+'</div>')
}
function titleFallback(c,d){const kept=units(c).filter(w=>included(w,d)),chunks=rows(kept,2300).map(a=>a.map(w=>val(w,d)).join('')).filter(Boolean);
 const snippets=[...new Set(chunks.flatMap(t=>t.match(/.{1,16}/gu)||[]))],pick=i=>snippets[i]||snippets[0]||'';
 return [pick(0)+'｜课堂原话',pick(Math.floor(snippets.length/2))+'｜片段摘录',pick(snippets.length-1)+'｜课堂节选'];
}
async function titles(){
 if(titlesBusy)return;const c=clip(),ed=editor(c),basis=manuscript(c,ed.d);if(!basis){msg('请先保留一段有声内容');return}
 titlesBusy=true;$('right').innerHTML=rightTwo();
 let items,source;
 try{
  if(!server)throw Error('文件版');
  const uncertain=[...new Set(units(c).filter(w=>included(w,ed.d)&&flagged(w)&&!ed.d.heard[w.i]).map(w=>val(w,ed.d)))];
  const res=await taskFetch('/titles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:basis,uncertain})});
  if(!res.ok)throw Error('本地模型不可用');
  const result=await res.json();items=result.titles;source=result.model;
 }catch{items=titleFallback(c,ed.d);source='原话摘录 · 无模型'}
 finally{titlesBusy=false}
 if(manuscript(c,ed.d)===basis){ed.choices={basis,items,source};changed()}
 if(s.step===2){$('right').innerHTML=rightTwo()}msg(manuscript(c,ed.d)===basis?source+' · 三个备选已更新':'文案已变化，请按新稿更新标题')
}
function diff(c,from,to){
 const changes=[];
 if(unitRevision(from)!==unitRevision(to)){
  if(manuscript(c,from)!==manuscript(c,to))changes.push('文案已修改');
  if(!equal(ranges(c,from),ranges(c,to)))changes.push('剪辑区间已修改');
  changes.push('文字分组版本不同，请对照全文');
 }
 const u=unitRevision(from)===unitRevision(to)?units(c,to):[];let removed=0,restored=0,fixed=[];
 for(const w of u){if(included(w,from)&&!included(w,to))removed++;if(!included(w,from)&&included(w,to))restored++;if(val(w,from)!==val(w,to))fixed.push(w.x+' → '+val(w,to))}
 if(removed)changes.push('剪去 '+removed+' 个词组');if(restored)changes.push('恢复 '+restored+' 个词组');if(fixed.length)changes.push('校字 '+fixed.slice(0,4).join('、'));
 if(from.title!==to.title)changes.push('发布标题 '+(to.title||'已清空'));if(from.copy!==to.copy)changes.push('发布配文已修改');if(from.name!==to.name)changes.push('项目名已修改');
 if(!equal(from.heard,to.heard))changes.push('核听记录已修改');if(!equal([from.first,from.last],[to.first,to.last]))changes.push('原片起止已调整');
 return changes.join(' · ')||'稿件内容相同';
}
function versionDialog(){
 const c=clip(),ed=editor(c),history=[...ed.versions].reverse();
 modal('高光 '+c.id+' · 版本记录','<p><strong>'+h(c.label)+'</strong></p><p class="muted">当前工作稿 · '+h(ed.base?'基于 V'+ed.base:'尚无快照')+' · '+duration(total(ranges(c,ed.d)))+'</p>'+
 (history.length?history.map(v=>{const parent=ed.versions.find(x=>x.id===v.parent);
 return '<div class="version '+(v.id===ed.base?'current':'')+'"><div class="spread"><h3>V'+v.id+'　'+(v.confirmed?'已确认':h(v.kind))+'</h3><small>'+new Date(v.at).toLocaleString('zh-CN',{hour12:false})+'</small></div><small>'+(v.parent?'来自 V'+v.parent+'　':'')+h(v.d.title||'发布标题待选')+'　·　'+duration(total(ranges(c,v.d)))+'</small><p>'+h(parent?diff(c,parent.d,v.d):'首次保留的原稿')+'</p><div class="wraprow">'+btn('compare','和工作稿对照','small quiet','data-ver="'+v.id+'"')+btn('restore','恢复此版为工作稿','small','data-ver="'+v.id+'" '+(equal(v.d,ed.d)?'disabled':''))+'</div></div>'}).join(''):'<p class="help">保留高光后，会建立第一个版本。</p>'));
}
function compare(v){
 const c=clip(),d=editor().d;modal('V'+v.id+' 与工作稿对照','<p class="help">'+h(diff(c,v.d,d))+'</p>'+[[v.d,'V'+v.id],[d,'当前工作稿']].map(([p,label])=>'<div class="version"><h3>'+label+'</h3><small>'+h(p.title||'发布标题待选')+'　·　'+duration(total(ranges(c,p)))+'</small><p class="scr">'+h(manuscript(c,p))+'</p></div>').join('')+btn('versions','← 返回版本记录'));
}
function showHandoff(){
 const items=allClips().flatMap(c=>{const ed=s.edits[c.id],v=ed?.versions.find(v=>v.id===ed.handoff);return v?[[c,ed,v]]:[]});
 modal('03 · 已接收的确认稿','<p class="help">确认稿已冻结。进入 03 后可以为本条生成实拍剪辑预览。</p>'+
 (items.length?btn('step3','进入 03 AI 剪辑 →','primary')+items.map(([c,e,v])=>'<div class="version"><div class="spread"><h3>高光 '+c.id+' · '+h(v.d.name)+'</h3><span class="pill good">V'+v.id+' 已确认</span></div><p>'+h(v.d.title)+'</p><small>'+duration(total(ranges(c,v.d)))+'　'+(allowed(c)?equal(e.d,v.d)?'与当前工作稿一致':'另有修改待审':'已从待选移出')+'</small><details><summary>查看本次交接</summary><p>'+h(manuscript(c,v.d))+'</p><p>发布配文　'+h(v.d.copy||'未填写')+'</p><p class="mono">'+ranges(c,v.d).map(([a,b])=>time(a)+'–'+time(b)).join(' / ')+'</p></details></div>').join(''):'<p>还没有确认稿。先在 02 保存并确认一条高光。</p>'))
}
function fullDialog(){
 modal('原片全文 · 补选高光','<div class="stack"><label class="field">搜索整条原片的转写<input id="fullSearch" type="search" value="'+h(query)+'" placeholder="输入原话或术语"></label><small>勾选起段与止段，中间的原话自动纳入同一候选。可先点时间回听。</small><div id="fullLines" class="fulltext"></div><div class="spread"><small id="chosen"></small>'+btn('newClip','建立候选并保留','primary')+'</div></div>');updateFull()
}
function updateFull(){
 const q=query.trim();const filtered=fullRows.map((r,i)=>[r,i,r.map(w=>w.x).join('')]).filter(([,i,text])=>!q||text.includes(q));
 const sorted=[...selectedRows].sort((a,b)=>a-b),lo=sorted[0],hi=sorted.at(-1);
 $('fullLines').innerHTML=filtered.length?filtered.map(([r,i,text])=>'<div class="fline"><label><input type="checkbox" aria-label="选取原话段 '+(i+1)+'" data-line="'+i+'" '+(i>=lo&&i<=hi?'checked':'')+'><span>'+h(text)+'</span></label>'+btn('listenFull','▷ '+time(r[0].a,false),'time quiet','data-n="'+i+'"')+'</div>').join(''):'<p>没有匹配的原话。</p>';
 $('chosen').textContent=sorted.length?time(fullRows[lo][0].a)+' – '+time(fullRows[hi].at(-1).b)+' · '+(hi-lo+1)+' 段':'尚未选取原话';
}
function createManual(){
 const chosen=[...selectedRows].sort((a,b)=>a-b);if(!chosen.length){msg('请先勾选一段原话');return}
 const lo=fullRows[chosen[0]][0],hi=fullRows[chosen.at(-1)].at(-1);
 modal('新候选的主题与名称','<div class="stack"><p class="mono">'+time(lo.a)+' – '+time(hi.b)+'</p><label class="field">候选名称<input id="manualName" maxlength="70" value="'+h(fullRows[chosen[0]].map(w=>w.x).join('').slice(0,19))+'"></label><label class="field">主题<input id="manualTheme" maxlength="34" value="人工补选"></label>'+btn('addManual','保留并进入 02','primary')+'</div>')
}
function sourceInfo(){
 modal('本任务素材','<div class="stack">'+Object.values(data.sources).map(src=>'<div class="version"><h3 class="clipinfo">'+h(src.name)+'</h3><small>'+h(src.width)+' × '+h(src.height)+' · '+h(src.fps)+' fps · '+time(src.duration)+'</small><small>'+h(src.codec)+' · '+h(src.depth)+'-bit · '+h(src.color)+'</small><p>原片只读引用，转写与剪辑版本保存在当前任务。</p></div>').join('')+'<a href="/#new">导入新素材并新建任务 →</a></div>');
}
function previewFile(file){
 return new Promise(resolve=>{const v=document.createElement('video'),url=URL.createObjectURL(file);v.preload='metadata';v.muted=true;let done=false;
 function finish(text){if(done)return;done=true;clearTimeout(timer);URL.revokeObjectURL(url);v.removeAttribute('src');resolve(text)}
 const timer=setTimeout(()=>finish('未能读取媒体头，可单独重试'),6000);
 v.onloadedmetadata=()=>finish(v.videoWidth+'×'+v.videoHeight+' · '+time(v.duration*1000)+' · '+(v.videoWidth<v.videoHeight?'竖屏':'横屏，需确认构图')+' · 色彩与位深待探测');v.onerror=()=>finish('读取失败，可单独重试');v.src=url})
}
let localFiles=[];
async function inspectFiles(){
 const target=$('preflight');if(!target)return;
 target.innerHTML=localFiles.map((file,i)=>'<div class="version"><strong>'+h(file.name)+'</strong><small id="probe'+i+'">读取媒体头…</small>'+btn('retryFile','单独重试','quiet small','data-n="'+i+'"')+'</div>').join('');
 await Promise.all(localFiles.map(async(file,i)=>{const t=await previewFile(file);if($('probe'+i))$('probe'+i).textContent=t;
 if(file.name===data.name&&file.size===data.bytes){if(origURL)URL.revokeObjectURL(origURL);origURL=URL.createObjectURL(file);video.src=origURL;msg('已重新关联样例原片')}}))
}
function confirmDraft(){
 const c=clip(),ed=editor(),d=ed.d,text=manuscript(c,d);
 const length=total(ranges(c,d)),limit=data.targetDuration;
 if(limit&&(length<limit.min*1000||length>limit.max*1000)){msg('当前 '+duration(length)+'，请保留完整表达并调整到 '+limit.min+'–'+limit.max+' 秒');return}
 if(!d.name.trim()||!text||!d.title.trim()){msg('确认前请填写项目名、保留原话并选定发布标题');return}
 if(d.titleBasis!==text){msg('删减后的文案已改变，请复核当前发布标题');return}
 const open=units(c).filter(w=>included(w,d)&&flagged(w)&&!d.heard[w.i]);
 if(open.length){modal('确认前还有 '+open.length+' 处待核听','<p>本稿可以保存版本。处理保留稿中的数字或术语后，即可交接已核听的确认稿。</p><div class="wraprow">'+btn('issues','查看核听清单','primary')+btn('checkpoint','先保存待审版本')+'</div>');return}
 const v=storeVersion(c,'确认');changed();render();showHandoff();msg('高光 '+c.id+' · V'+v.id+' 已交接')
}
function help(){modal('任务处理流程','<ol class="screen-list"><li>01 按 Zoey 规则初筛实拍高光，也可从完整转写补选。多素材候选会分别播放对应原片。</li><li>02 逐词核听、校字或删减，删词会同步移除对应音画。AI 审稿建议由人工决定是否采纳。</li><li>按当前保留稿生成三个标题，填写发布配文。保存版本并核听疑点后确认。</li><li>03 自动调用 Rea-Video 与本地模型编排并渲染；主讲位置自动跟踪，无需手动框选。</li><li>04 导出独立轨道剪映草稿、回传人工精剪 MP4，复核后保存本地交付。</li></ol><p class="help">每个任务单独保存素材映射、版本与成片。返回列表或刷新后可继续。</p>')}

document.addEventListener('input',e=>{
 const f=e.target,c=clip(),ed=editor(),d=ed.d;
 if(f.id==='nameField'){d.name=f.value;$('viewerTitle').textContent=d.name;changed()}
 if(f.id==='titleField'){d.title=f.value;d.titleBasis=manuscript(c,d);changed()}
 if(f.id==='copyField'){d.copy=f.value;changed()}
 if(f.id==='fullSearch'){query=f.value;updateFull()}
});
document.addEventListener('change',e=>{
 const field=e.target;if(field.id==='localFiles'){localFiles=[...field.files];inspectFiles();return}
 if(field.hasAttribute('data-line')){
  const n=Number(field.dataset.line),v=[...selectedRows].sort((a,b)=>a-b);
  if(field.checked){if(v.length>=2)selectedRows=new Set([n]);else selectedRows.add(n)}
  else if(selectedRows.has(n))selectedRows.delete(n);else selectedRows=new Set([n]);
  updateFull()
 }
 if(['titleField','nameField','copyField'].includes(field.id)){
  // Preserve focus and selection while typing; snapshot labels are refreshed on the next action.
  $('viewerTitle').textContent=editor().d.name;
 }
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-a]');if(!b||b.disabled)return;const a=b.dataset.a,c=clip(),ed=editor(c),d=ed.d,u=units(c);
 if(a==='close'){close();return}if(a==='help'){help();return}if(a==='versions'){versionDialog();return}
 if(a==='step3'||a==='step4'){openFinish(a==='step3'?3:4);return}if(a==='handoff'){showHandoff();return}if(a==='source'){sourceInfo();return}
 if(a==='focus'){focusClip(b.dataset.id,s.step);return}
 if(a==='step1'){focusClip(c.id,1);return}
 if(a==='step2'){if(allowed(c)){focusClip(c.id,2)}else if(keptClips().length){focusClip(keptClips()[0].id,2)}else{msg('先在 01 保留一条高光，再进入文案编辑')}return}
 if(a==='enter'||a==='keep'){retain(c);if(a==='enter')focusClip(c.id,2);else {changed();render();msg('已保留高光 '+c.id)}return}
 if(a==='drop'){s.decisions[c.id]=s.decisions[c.id]==='drop'?'pending':'drop';changed();render();return}
 if(a==='play'){playToggle();return}
 if(a==='full'){fullDialog();return}
 if(a==='listenFull'){const l=fullRows[Number(b.dataset.n)];listen(l[0].a,l.at(-1).b);return}
 if(a==='newClip'){createManual();return}
 if(a==='addManual'){
  const label=$('manualName').value.trim(),theme=$('manualTheme').value.trim();if(!label||!theme){msg('请填写候选名和主题');return}
  const v=[...selectedRows].sort((a,b)=>a-b),first=fullRows[v[0]][0].i,last=fullRows[v.at(-1)].at(-1).i;
  const existing=allClips().find(x=>x.first===first&&x.last===last);if(existing){retain(existing);close();focusClip(existing.id,2);msg('区间与高光 '+existing.id+' 相同，已使用原片号');return}
  const item={id:String(s.next++).padStart(2,'0'),sourceId:clip().sourceId,label,theme,first,last,why:'由完整转写补选，需结合前后原声审核。',note:'回听首尾，核对数字、术语与图表指代。',manual:true};
  s.custom.push(item);retain(item);close();focusClip(item.id,2);return
 }
 if(a==='token'){tokenDialog(Number(b.dataset.i));return}
 if(a==='audition'){const w=u.find(w=>w.i===selectedToken);if(w)listen(w.a,w.b);return}
 if(a==='saveToken'||a==='cutToken'){
  const w=u.find(w=>w.i===selectedToken);if(!w)return;
  if(a==='saveToken'){const text=$('fixField').value.trim();if(!text){msg('想删除音画请点「剪去这个词的音画」');return}
   if(text!==w.x)d.fix[w.i]=text;else delete d.fix[w.i];
   if($('heardField')?.checked)d.heard[w.i]=true;else delete d.heard[w.i];
  }else{if(d.keep[w.i])delete d.keep[w.i];else d.keep[w.i]=true}
  close();refreshEdit();msg(a==='saveToken'?'已应用校对，原词时间码保留':'已更新剪接和字幕');return
 }
 if(a==='retryAnalysis'){
  b.disabled=true;
  try{await flush();if(dirty||flushing||conflict)throw Error('请先保存当前审稿');
   const r=await fetch('/api/preparations/'+encodeURIComponent(data.taskId)+'/retry',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
   if(!r.ok)throw Error((await r.json()).error||'重试失败');location.reload();
  }catch(e){msg(e.message);b.disabled=false}return;
 }
 if(a==='advice'){reviewAdvice();return}
 if(a==='issues'){issueDialog();return}
 if(a==='listenRow'||a==='dropRow'){const line=rows(u)[Number(b.dataset.n)];if(a==='listenRow'){listen(line[0].a,line.at(-1).b)}else{const restore=line.every(w=>d.keep[w.i]);for(const w of line){if(restore)delete d.keep[w.i];else d.keep[w.i]=true}refreshEdit()}return}
 if(a==='edges'){edgeDialog();return}
 if(a==='applyEdges'){const first=Number($('edgeFirst').value),last=Number($('edgeLast').value);if(first>last){msg('结尾必须在开头之后');return}d.first=first;d.last=last;close();refreshEdit();return}
 if(a==='titles'){titles();return}
 if(a==='pickTitle'||a==='sameTitle'){if(a==='pickTitle')d.title=b.dataset.title;d.titleBasis=manuscript(c,d);changed();$('right').innerHTML=rightTwo();return}
 if(a==='checkpoint'){if(!d.name.trim()||!manuscript(c,d)){msg('保存前请保留原话并填写项目名');return}const v=storeVersion(c,'审稿快照');changed();close();render();msg('已保存 V'+v.id+' · 相同内容共用版本');return}
 if(a==='confirm'){confirmDraft();return}
 if(a==='compare'||a==='restore'){const v=ed.versions.find(v=>v.id===Number(b.dataset.ver));if(!v)return;if(a==='compare'){compare(v);return}
  if(!equal(ed.d,v.d)&&!ed.versions.some(x=>equal(x.d,ed.d)))storeVersion(c,'恢复前的工作稿');
  ed.d=copy(v.d);ed.base=v.id;close();refreshEdit();msg('已恢复 V'+v.id+' 的工作稿，其他高光保持原稿');return}
 if(a==='exportState'){backup();return}if(a==='reloadState'){dirty=0;conflict=false;close();load();return}
 if(a==='retryFile'){const i=Number(b.dataset.n),f=localFiles[i];if(f&&$('probe'+i))$('probe'+i).textContent=await previewFile(f);return}
});
$('dlg').addEventListener('cancel',()=>{if(voice?.mode==='listen')syncMedia()});
$('dlg').addEventListener('close',()=>{if(voice?.mode==='listen')syncMedia()});
__FINISH_UI__
load();

addEventListener('hashchange',()=>{const m=location.hash.match(/^#0([1234])(?:\/(\d+))?$/);if(m){const id=allClips().some(c=>c.id===m[2])?m[2]:s.focus;focusClip(id,Number(m[1]))}});
