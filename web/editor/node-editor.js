const designNames={opening:'开场包装',focus:'人物聚焦＋敲声',shrink:'缩小＋扩音器',shake:'缩小＋低频颤抖',pop:'重点弹入＋叮',link:'代表元素＋动态虚线',diagram:'磨砂底分步图解',callout:'术语花字',reaction:'反应画中画'};
Object.assign(designNames,{question:'疑问贴纸＋暗角＋敲声',check:'肯定勾选＋提示音',cross:'否定红叉＋错误音',money:'金额滚入＋Pling',glow:'重点模糊发光＋闪光音',parallel:'并列展开＋唰',burst:'情绪贴字＋放射线',typewriter:'分步打字强调'});
const labelKinds=['link','pop','diagram','callout','check','cross','money','glow','parallel','burst','typewriter'];
const soundNames={focus:'综艺清脆敲声',pop:'叮',pling:'Pling',whoosh:'唰',flash:'高音闪光转场',correct:'正确提示音',error:'错误音效'};
const designNotes={
 question:'问号在对白后层，自身从大到小；配暗角和一次敲声。口头禅式问句不自动触发。',check:'肯定勾选先出现，原词随后清晰入场，配一次正确提示音。',cross:'红叉放在所选原词后层，配错误音；仅对当前语义选用。',money:'保留原金额，滚入并配 Pling，不模拟或编造变化中的数字。',glow:'原词先形成明显光晕，再收为清晰淡黄色字，配闪光音。',parallel:'原词按口播依次向左模糊展开，前词保留；整组只配第一声。',burst:'放射线先出现，短原词分次在人物周围弹出，避免挡脸。',typewriter:'原词逐字显现，带短暂光标；后段回扣保持轻量。',
 callout:'将一个已审原词放到人物上方，出现时间对齐原声。',reaction:'在选定口播处插入自己的静音反应镜头，最多约两秒。',
 opening:'轻推近和暗角，按需叠加问号、遮脸装饰或已选标题光晕。',focus:'羽化聚焦头肩，入点敲一次，句末收尾。',shrink:'新版主画面与对白居中缩小，配扩音器与放缓颤抖；标题和风险条留在外层，句末恢复。',
 shake:'用于反例和反差；画面约 1.6 Hz 轻晃，黑底稳定，扩音器同步。',pop:'整句单行弹入，或把两个重点词放到头部两侧。本组只叮一次。',
 link:'关键词随原话依次出现，动态虚线逐步连接。有手势样本时参考指向位置。',diagram:'按关键词出现顺序绘制示意，图解期间隐藏对白，保留两处风险提示。'
};
const nativeDetails='草稿保留独立的文字、提示音、原声和画面参数。下方逐项列出本版的资源与验证限制；生成成功不代表剪映外观已验收。';
function editableNodes(r){
 const saved=finishPrefs().nodeWork?.[r.id];
 if(saved)return saved.map(n=>({...n,labels:[...n.labels]}));
 return (r.nodes||[]).map(n=>({role:n.role,type:n.type,first:n.first,last:n.last,labels:n.labels,wordSpans:n.wordSpans,enabled:n.enabled,reason:n.reason,position:n.position,decoration:n.decoration,intensity:n.intensity||'medium',scaleGroup:n.scaleGroup||'scene',provenance:n.provenance}));
}
function saveNodeWork(r,nodes){(finishPrefs().nodeWork??={})[r.id]=nodes;changed()}
let snippetEnd=null;
$('finishVideo').addEventListener('timeupdate',()=>{
 const v=$('finishVideo');if(snippetEnd!==null&&v.currentTime*1000>=snippetEnd){snippetEnd=null;v.pause()}
});
function reviewNode(r,i){
 const nodes=editableNodes(r),proposed=i===nodes.length;
 const initial=nodes[i]||{type:'pop',first:0,last:0,labels:[],reason:'人工选定',enabled:true,position:'auto',decoration:'glow'};
 const options=(items,sel)=>items.map(([value,title])=>'<option value="'+h(value)+'" '+(value===sel?'selected':'')+'>'+h(title)+'</option>').join('');
 const cues=r.captions.map(([a,b,t],i)=>[i,time(a)+'　'+t]);
 modal((proposed?'添加':'调整')+'精剪节点','<form id="nodeForm" class="stack">'+
 '<label class="field">精剪设计<select id="nodeKind">'+options(Object.entries(designNames).filter(([k])=>(k!=='reaction'||(r.profile==='banter'&&r.reactionAsset))),initial.type)+'</select></label><small id="designHelp"></small>'+
 '<label class="field">起始原话<select id="nodeFirst">'+options(cues,initial.first)+'</select></label><label class="field">结束原话<select id="nodeLast">'+options(cues,initial.last)+'</select></label>'+
 '<p class="help" id="nodeQuote"></p><label class="field" id="labelsField">按口播依次出现的原词<input id="nodeLabels" maxlength="80" placeholder="词一 / 词二 / 词三" value="'+h(initial.labels.join(' / '))+'"><small>虚线和图解选 2–3 个原词。单行弹入可以留空。</small></label>'+
 '<label class="field" id="decoField">开场装饰<select id="nodeDeco">'+options([['glow','暗角＋推近，已入画标题加光晕'],['question','暗角＋推近＋问号'],['sticker','暗角＋推近＋遮脸星标']],initial.decoration)+'</select></label>'+
 '<label class="field" id="posField">视觉位置<select id="nodePosition">'+options([['auto','按画面定位'],['left','偏左'],['center','居中'],['right','偏右']],initial.position)+'</select></label>'+
 '<label class="field">强调力度<select id="nodeIntensity">'+options([['soft','轻'],['medium','标准'],['strong','强']],initial.intensity||'medium')+'</select></label>'+
 '<label class="field">选择理由<input id="nodeReason" maxlength="160" value="'+h(initial.reason)+'"></label>'+
 '<p class="amber" role="alert" id="nodeErr"></p><button class="primary" type="submit">保存到待渲染方案</button></form>');
 const update=()=>{const k=$('nodeKind').value;$('designHelp').textContent=designNotes[k];
  $('labelsField').hidden=!labelKinds.includes(k);$('decoField').hidden=k!=='opening';$('posField').hidden=['shake','shrink'].includes(k);
  $('nodeQuote').textContent=r.captions.slice(+$('nodeFirst').value,+$('nodeLast').value+1).map(c=>c[2]).join('');};
 $('nodeKind').onchange=update;$('nodeFirst').onchange=()=>{if(+$('nodeLast').value<+$('nodeFirst').value)$('nodeLast').value=$('nodeFirst').value;update()};$('nodeLast').onchange=update;update();
 $('nodeForm').onsubmit=e=>{e.preventDefault();const type=$('nodeKind').value,first=+$('nodeFirst').value,last=+$('nodeLast').value;
  const labels=labelKinds.includes(type)?$('nodeLabels').value.split(/\s*[/／、]\s*/).map(t=>t.trim()).filter(Boolean):[];
  const text=$('nodeQuote').textContent.replace(/\s/g,'');let cursor=0,error='';
  for(const word of labels){const term=word.replace(/\s/g,'');const at=text.indexOf(term,cursor);if(at<0||word.length>13)error='请按顺序从上方原话摘取关键词，每项最多 13 字。';cursor=at+term.length}
  if(labels.length>3||(['diagram','link','parallel'].includes(type)&&labels.length<2))error='连线和图解需要 2–3 个关键词。';
  if(first>last||(type==='opening'&&first!==0))error='请检查起止范围。开场包装应从第一句开始。';
  if(['callout','check','cross','money','glow','burst','typewriter'].includes(type)&&labels.length!==1)error='术语花字需要一个原词。';
  if(error){$('nodeErr').textContent=error;return}
  nodes[i]={role:type===initial.type?(initial.role||'explanation'):'explanation',intensity:$('nodeIntensity').value,scaleGroup:'scene',provenance:'用户调整',type,first,last,labels,enabled:initial.enabled,reason:$('nodeReason').value||'人工调整',position:$('nodePosition').value,decoration:$('nodeDeco').value};
  if(first===initial.first&&last===initial.last&&JSON.stringify(labels)===JSON.stringify(initial.labels)&&initial.wordSpans)nodes[i].wordSpans=initial.wordSpans;
  saveNodeWork(r,nodes);close();drawFinish();msg('节点已保存，渲染后可试听新版');
 };
}
function nodePanel(r){
 const nodes=editableNodes(r),hasWork=!!finishPrefs().nodeWork?.[r.id];
 const soundText=kind=>r.sounds?.[kind]?'已绑定本机音效':'合成试听音';
 const actions=(name,text,i)=>'<button class="small quiet" data-f="'+name+'" data-i="'+i+'">'+text+'</button>';
 return '<div class="sub"><div class="spread"><h3>精剪节点</h3>'+actions('nodeNew','＋ 添加节点',nodes.length)+'</div>'+
 (nodes.length?nodes.map((n,i)=>{
  const a=r.captions[n.first][0],b=r.captions[n.last][1],quote=r.captions.slice(n.first,n.last+1).map(c=>c[2]).join('');
  const built=r.nodes?.find(z=>z.type===n.type&&z.first===n.first&&z.last===n.last&&z.enabled);
  return '<article class="node-card"><div class="spread"><b>'+h(designNames[n.type])+'</b><label><input type="checkbox" data-node-switch="'+i+'" '+(n.enabled?'checked':'')+'>启用</label></div>'+
  '<small class="mono">原话 '+time(a)+' – '+time(b)+'</small><p>'+h(quote)+'</p><small>'+h(n.reason)+(built?.tracking?' · '+h(built.tracking):'')+
  (built?.soundKind?' · '+soundNames[built.soundKind]+' · '+soundText(built.soundKind):'')+(built?.motion?' · '+h(built.motion):'')+(built?.restoreAt?' · '+time(built.restoreAt)+' 恢复普通讲述':'')+'</small>'+(built?.evidence&&!hasWork?'<small>'+h(built.evidence)+'</small>':'')+(built?.reference&&!hasWork?'<small>参考依据：'+h(built.reference.source)+' · '+h(built.reference.name)+'</small>':'')+'<div class="wraprow">'+actions('nodePlay',hasWork?'回看片段原版本':'试听本节点',i)+actions('nodeEdit','调整／替换',i)+actions('nodeRemove','移除',i)+'</div></article>'
 }).join(''):'<p class="help">此版保留原画。可从字幕时间线选择一句，添加精剪设计。</p>')+
 (hasWork?'<div class="wraprow"><button class="primary" data-f="nodeRender">渲染调整版</button><button class="quiet" data-f="nodeReset">撤销待渲染修改</button></div>':'')+'</div>';
}
async function nodeAction(action,b,r){
 const nodes=editableNodes(r),i=Number(b.dataset.i||0);
 if(action==='nodeNew'||action==='nodeEdit'){reviewNode(r,action==='nodeNew'?nodes.length:i);return}
 if(action==='nodePlay'){const n=nodes[i],m=$('finishVideo');m.currentTime=r.captions[n.first][0]/1000;const built=!finishPrefs().nodeWork?.[r.id]&&r.nodes?.find(x=>x.type===n.type&&x.first===n.first&&x.last===n.last&&x.enabled);snippetEnd=built?.displayEnd||r.captions[n.last][1];m.play().catch(()=>{});return}
 if(action==='nodeRemove'){nodes.splice(i,1);saveNodeWork(r,nodes);drawFinish();return}
 if(action==='nodeReset'){delete finishPrefs().nodeWork[r.id];changed();drawFinish();return}
 if(action==='nodeRender'){
  if(finishBusy)return;finishBusy='nodeRender';b.disabled=true;
  try{const cut=await apiFinish('/cut',{clip:r.clip,version:r.version,mode:'manual',titleStyle:r.titleStyle||'gold',showTitle:r.options.showTitle,guestStyle:r.options.guestStyle||'mosaic',parent:r.id,nodes,subject:{mode:'auto-presenter'}});
   finishPrefs().selections[r.clip]=cut.id;changed();msg('已提交调整版，当前成片与反馈保留');
  }finally{finishBusy='';await readFinish(true)}
 }
}
document.addEventListener('change',async e=>{
 const t=e.target;
 if(t.dataset.nodeSwitch!==undefined){const r=currentCut(),nodes=editableNodes(r);nodes[Number(t.dataset.nodeSwitch)].enabled=t.checked;saveNodeWork(r,nodes);drawFinish()}
 if(t.dataset.soundKind&&t.files?.length){
  try{const res=await taskFetch('/effect-sound/'+t.dataset.soundKind,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:t.files[0]});const out=await res.json();
   if(!res.ok)throw Error(out.error);msg('已绑定本机音效，新生成的版本将使用该文件');t.value='';
  }catch(err){msg(err.message)}
 }
});
