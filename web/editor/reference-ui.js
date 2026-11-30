const referenceProfiles=__REFERENCE_PROFILES__;
const refEvents=__REF_EVENTS__;
const profileFrames=__PROFILE_FRAMES__;
function compareTemplates(r){
 if(!r)return '';
 const related=clipCuts().filter(x=>x.status==='ready'&&x.version===r.version&&x.options.showTitle===r.options.showTitle&&x.options.mode==='ai');
 const choices=['',...Object.keys(referenceProfiles)].map(key=>related.find(x=>x.profile===key)).filter(Boolean);
 if(choices.length<2||!choices.some(x=>x.profile))return '';
 return '<div class="sub"><div class="spread"><h3>同一时间对照</h3><small>切换后从当前时间继续</small></div><div class="wraprow">'+choices.map(x=>'<button class="small '+(x.id===r.id?'primary':'quiet')+'" data-f="pick" data-id="'+x.id+'">'+h(profileName(x)||'Zoey 综合')+'</button>').join('')+'</div></div>';
}
function profilePrefs(){return finishPrefs().references??={}}
function draftProfile(){return profilePrefs()[s.focus]||{profile:'',reactionAsset:'',assetName:''}}
function profileName(r){return referenceProfiles[r?.profile]?.name||''}
function profilePicker(){
 const pick=draftProfile(),profile=referenceProfiles[pick.profile];
 const choices='<option value="">Zoey 综合编排</option>'+Object.entries(referenceProfiles).map(([k,p])=>
  '<option value="'+k+'" '+(pick.profile===k?'selected':'')+'>'+h(p.name)+'</option>').join('');
 const bind=pick.profile==='banter'?'<label class="upload-btn">'+h(pick.assetName?'更换反应素材 · '+pick.assetName:'选用自己的反应画中画（可选）')+'<input data-reaction-file type="file" accept="video/mp4,.mp4"></label>'+
  (pick.reactionAsset?'<button class="small quiet" data-f="dropReaction">本次不用反应素材</button>':'')+
  '<small>取所选 MP4 开头最多约 2 秒，保留讲者原声。</small>':'';
 return '<label class="field">精剪模板<select id="referenceProfile">'+choices+'</select></label>'+
  (profile?'<div class="sample-style"><img src="'+profileFrames[pick.profile]+'" alt="参考片的三处关键画面" style="display:block;width:100%;max-height:145px;object-fit:contain;background:#151a1a;margin-bottom:8px"><b>'+h(profile.suits)+'</b><p>'+h(profile.recipe)+'</p><button class="quiet small" data-f="refWatch" data-id="'+pick.profile+'">看参考片与关键时间点</button></div>'+bind:'');
}
function watchReference(key){
 const p=referenceProfiles[key];if(!p)return;
 modal(p.name+' · 参考片','<video controls playsinline preload="metadata" id="referenceVideo" style="display:block;width:100%;max-height:48vh;background:#101315" src="'+apiRoot+'/reference/'+key+'"></video>'+
  '<div class="wraprow"><button data-ref-step="-1">上一帧</button><span class="mono" id="refLabel">F0</span><button data-ref-step="1">下一帧</button><a href="'+apiRoot+'/frame-report" target="_blank">逐帧图文与测量</a></div><div class="stack">'+refEvents[key].events.map(x=>'<button class="cut-opt" data-ref-frame="'+x.start+'"><small>F'+x.start+'–'+x.last+'</small><span>'+h(x.name)+'</span></button>').join('')+'</div><details><summary>剪辑节奏时间点</summary><div class="stack">'+p.beats.map(([t,why])=>'<button class="cut-opt" data-ref-ms="'+Math.round(t*1000)+'"><span class="mono">'+time(Math.round(t*1000))+'</span> '+h(why)+'</button>').join('')+'</div></details><small>文件 '+h(p.file)+' · '+p.duration.toFixed(2)+' 秒 · '+p.fps+' fps。</small><p class="help">Rea-Video 测得 '+p.intervals+' 个画面区间，含缩幅和蒙版变化。'+h(p.sound)+'</p>');
 const m=$('referenceVideo');m.ontimeupdate=()=>{if($('refLabel'))$('refLabel').textContent='F'+Math.min(refEvents[key].frames-1,Math.floor(m.currentTime*p.fps))};
 $('dlgBody').onclick=e=>{const btn=e.target.closest('[data-ref-step],[data-ref-frame]');if(!btn||!m.readyState)return;
 const n=btn.dataset.refFrame!==undefined?+btn.dataset.refFrame:Math.floor(m.currentTime*p.fps)+Number(btn.dataset.refStep);m.pause();m.currentTime=(Math.max(0,Math.min(refEvents[key].frames-1,n))+.45)/p.fps};
 m.onerror=()=>msg('参考文件目前无法读取，请检查本机原文件');
 $('dlg').addEventListener('close',()=>{$('dlgBody').onclick=null;m.ontimeupdate=null;m.onerror=null;m.pause();m.removeAttribute('src');m.load()},{once:true});
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-ref-ms]');if(b){const v=$('referenceVideo');v.currentTime=Number(b.dataset.refMs)/1000;v.play().catch(()=>{})}});
document.addEventListener('change',async e=>{
 const t=e.target, cid=s.focus;
 if(t.id==='referenceProfile'){profilePrefs()[cid]={...draftProfile(),profile:t.value};changed();drawFinish();return}
 if(!t.matches('[data-reaction-file]')||!t.files?.length)return;
 const file=t.files[0];if(file.size>96*1024*1024){msg('请选择 96 MB 以内的反应视频');return}
 t.disabled=true;
 try{const res=await taskFetch('/reaction-video',{method:'POST',headers:{'Content-Type':'video/mp4'},body:file}),info=await res.json();if(!res.ok)throw Error(info.error);
  profilePrefs()[cid]={...profilePrefs()[cid],reactionAsset:info.asset,assetName:file.name};changed();drawFinish();msg('本机素材已就绪，可生成反差对谈版')
 }catch(err){msg(err.message);t.disabled=false}
});
