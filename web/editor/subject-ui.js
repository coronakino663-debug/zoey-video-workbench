const subjectReferences=__SUBJECT_REFERENCES__;
function subjectTools(r,v){
 const reports=(r?.faceReview||[]).filter(p=>p.part>=0),automatic=r?.subject?.mode==='auto-presenter';
 const frames=reports.reduce((n,p)=>n+p.frames,0),tracked=reports.reduce((n,p)=>n+(p.trackFrames||0),0);
 const gaps=reports.flatMap(p=>(p.uncertain||[]).map(([a,b])=>({part:p.part,a,b,ms:Math.round((p.targetStart??r.ranges[p.part]?.targetStart??0)+a*1000/(p.fps||data.fps))})));
 const weak=reports.flatMap(p=>{
  const fps=p.fps||data.fps,offset=p.targetStart??r.ranges[p.part]?.targetStart??0,groups=[];
  for(const [a,b] of p.weakDetectionRanges||[]){
   const previous=groups[groups.length-1];
   if(previous&&a-previous[1]<=fps*.6)previous[1]=b;else groups.push([a,b]);
  }
  return groups.map(([a,b])=>({ms:Math.round(offset+a*1000/fps),end:Math.round(offset+(b+1)*1000/fps)}));
 });
 return '<div class="sub stack"><div class="spread"><h3>主讲跟踪与旁人打码</h3><span class="pill good">自动</span></div>'+
 '<small>按讲台位置、持续出现时长和位置连续性跟踪主讲主体。点击开始后直接执行，无需框选。</small>'+
 (frames?'<small>'+(automatic?'本版自动检查 '+frames+' 帧 · 定位 '+tracked+' 帧':'当前为历史定位版；重新生成将使用自动跟踪')+'</small>':'')+
 (r?.status==='ready'&&r.guestSticker?'<small>'+(r.guestStickerCount?'已添加 '+r.guestStickerCount+' 段独立贴纸，底层保留打码。':'本版没有满足连续检测条件的旁人贴纸；仍需复核漏检。')+'</small>':'')+
 (gaps.length?'<div class="help warning"><b>'+gaps.length+' 段位置不确定，需复看画面与遮挡</b><div class="wraprow">'+gaps.map(g=>'<button class="small quiet" data-f="seek" data-ms="'+g.ms+'">'+time(g.ms)+' 复看</button>').join('')+'</div><small>多人并列、遮挡或换镜时不会凭脸猜测。可在本版审片反馈中记录需要调整的时间点。</small></div>':'')+
 (weak.length?'<details class="help warning"><summary>'+weak.length+' 处疑似人脸待复看</summary><small>相邻疑点已合并。这些区域可能是图表或手部，尚未自动打码；也不能排除漏检人脸。请回看确认，发现旁人时在审片反馈记录时间点。</small><div class="wraprow">'+weak.map(g=>'<button class="small quiet" data-f="seek" data-ms="'+g.ms+'">'+time(g.ms)+'–'+time(g.end)+' 复看</button>').join('')+'</div></details>':'')+
 (subjectReferences.length?'<button class="quiet small" data-subject-photos>查看院长参考照片 · '+subjectReferences.length+' 张</button>':'')+'</div>';
}
document.addEventListener('click',e=>{
 if(!e.target.closest('[data-subject-photos]'))return;
 modal('院长参考照片','<p class="muted">照片供审片对照，不参与人脸身份匹配；剪辑无需在这里选人。</p><div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px">'+subjectReferences.map((src,i)=>'<figure style="margin:0"><img src="'+src+'" alt="院长参考照片 '+(i+1)+'" style="width:100%;height:260px;object-fit:contain;background:#0a1011;border-radius:8px"><figcaption class="muted">参考 '+(i+1)+'</figcaption></figure>').join('')+'</div>');
});
