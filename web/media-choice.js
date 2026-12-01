/* An explicit per-source choice; closing or cancelling never submits a task. */
async function chooseMediaFraming(sources, saved = {}) {
 const choices = {...saved};
 const pending = sources.filter(s => s.orientation === 'landscape' && !['landscape','portrait-fit'].includes(choices[s.key]));
 if (!pending.length) return choices;
 return new Promise(resolve => {
  const dialog = document.createElement('dialog');
  Object.assign(dialog.style,{maxWidth:'600px',width:'calc(100% - 40px)',maxHeight:'85vh',overflow:'auto',background:'#182322',color:'#edf5f1',border:'1px solid #55756a',borderRadius:'14px',padding:'24px'});
  const heading = document.createElement('h2'); heading.textContent = '检测到横屏素材';
  const intro = document.createElement('p'); intro.textContent = '希望成片采用哪种方式？选择会随任务保存，重试时沿用。';
  dialog.append(heading,intro);
  const groups = [];
  for (const [index,source] of pending.entries()) {
   const group = document.createElement('fieldset');group.style.margin='16px 0';
   const title=document.createElement('legend');title.textContent=source.name+' · '+source.width+' × '+source.height;group.append(title);
   for (const [value,label,description] of [
    ['landscape','保持横屏','保留横屏画幅，适配字幕、标题和效果布局。'],
    ['portrait-fit','转为竖屏','保留完整画面，通过留边适配竖屏模板，不裁切人物或图表。']]) {
    const row=document.createElement('label');Object.assign(row.style,{display:'block',padding:'10px 4px',cursor:'pointer'});
    const input=document.createElement('input');input.type='radio';input.name='media-framing-'+index;input.value=value;input.style.width='auto';
    row.append(input,document.createTextNode(' '+label));
    const detail=document.createElement('small');detail.textContent=description;Object.assign(detail.style,{display:'block',marginLeft:'24px',color:'#b8cac2'});row.append(detail);group.append(row);
   }
   groups.push([source.key,group]);dialog.append(group);
  }
  const actions=document.createElement('div');Object.assign(actions.style,{display:'flex',justifyContent:'flex-end',gap:'12px'});
  const cancel=document.createElement('button');cancel.type='button';cancel.textContent='取消';
  const accept=document.createElement('button');accept.type='button';accept.textContent='保存选择并继续';accept.disabled=true;
  actions.append(cancel,accept);dialog.append(actions);
  let result=null;
  dialog.addEventListener('change',()=>{accept.disabled=!groups.every(([,g])=>g.querySelector('input:checked'))});
  cancel.onclick=()=>dialog.close();
  accept.onclick=()=>{if(accept.disabled)return;for(const [key,g] of groups)choices[key]=g.querySelector('input:checked').value;result=choices;dialog.close()};
  dialog.addEventListener('close',()=>{dialog.remove();resolve(result)},{once:true});
  document.body.append(dialog);dialog.showModal();
 });
}
