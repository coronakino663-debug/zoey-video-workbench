'use strict';
const $ = selector => document.querySelector(selector);
let selectedSourcePaths = [];
const state = {preparations: [], projects: [], selected: sessionStorage.getItem('preparation'), signature: '', filter: 'all', project: null, polling: false};
function node(tag, text, cls) { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; }
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await response.json(); if (!response.ok) throw Error(data.error || '本机请求失败'); return data;
}
function page(name) {
  document.querySelectorAll('.page').forEach(n => n.hidden = n.id !== 'page-' + name);
  document.querySelectorAll('nav button').forEach(n => { if (n.dataset.page === name) n.setAttribute('aria-current', 'page'); else n.removeAttribute('aria-current'); });
}
document.querySelectorAll('nav button').forEach(n => n.onclick = () => page(n.dataset.page));
document.querySelectorAll('[data-open-page]').forEach(button => button.onclick = () => {
  page(button.dataset.openPage);
  if (button.dataset.openPage === 'models') $('#models-heading').focus();
  else document.querySelector('nav button[data-page="home"]').focus();
});
// Responsibility names remain stable when a provider/model is added later.
const debugGroups = [
  {name: '内容理解', items: [
    {name: '语音转写与时间定位', status: '已有本地转写 · 调试待接入', responsibility: '把素材声音转换为原话，保留词句与源视频时间的对应关系。', tuning: '预留语言、术语提示和时间定位参数；支持范围以接入的转写模型为准。'},
    {name: '术语纠错与转写复核', status: '待接入', responsibility: '标记专业术语、同音字及否定词分歧，保留原始识别和复核依据。', tuning: '预留术语表、自然语言复核规则及回听样例；不能凭语境猜测后覆盖原话。'},
    {name: '主题识别与文案编排', status: '待接入', responsibility: '识别或筛选主题，合并相关观点，用真实原话引用生成最终播放顺序。', tuning: '预留选题偏好、文案组织指令、目标时长和好坏示例。'},
    {name: '标题生成与内容匹配', status: '待接入', responsibility: '生成视频与封面标题，检查标题是否准确表达所选原话。', tuning: '预留标题风格、长度、避免夸大等自然语言要求。'},
    {name: '敏感内容与语意复检', status: '待接入', responsibility: '按项目规则检查内容，建议删减并复检语意、前提与否定关系；不确定时暂停。', tuning: '预留审核规则、上下文条件及删减前后示例；规则检查不等于自动取得发布许可。'}
  ]},
  {name: '画面与声音', items: [
    {name: '院长识别与居中跟踪', status: '待接入', responsibility: '根据参考照片识别院长，并在镜头变化时持续跟踪构图。', tuning: '预留参考照片、构图范围与置信度参数；自然语言仅作辅助说明。'},
    {name: '现场其他人物遮挡', status: '待接入', responsibility: '跟踪并遮挡现场其他真人面部，区分海报、屏幕图像与现场真人。', tuning: '预留检测范围、遮挡强度与失败样例；需检测和跟踪模型支持。'},
    {name: '赞助标识识别与遮挡', status: '待接入', responsibility: '识别线下课背景板、Logo、文字和二维码等需遮挡标识，跟踪位置变化。', tuning: '预留标识参考图、文字清单、遮挡范围和置信度参数。'},
    {name: '画面与人声优化', status: '已有基础声音处理 · 调试待接入', responsibility: '处理人声与画面噪点、响度、亮度、白平衡及对比度，保留自然声音。', tuning: '预留强度参数与前后对比；此环节可能采用信号处理算法，不一定依赖大语言模型。'},
    {name: '封面清晰帧挑选', status: '待接入', responsibility: '在候选视频中选择院长清晰、适合封面排版的画面。', tuning: '预留参考样例、清晰度与表情偏好；排版由包装规则负责。'}
  ]},
  {name: '共用规则与交付', items: [
    {name: '全流程共用规则', status: '规则占位 · 尚不可编辑', responsibility: '集中管理原话不可增写、人工确认后建项、异常暂停等各环节共同遵循的约定。', tuning: '预留共用自然语言规则、版本记录和适用范围；不能用模型指令替代后台强制校验。'},
    {name: '字幕音效与封面包装', status: '已有基础技术模板 · 调试待接入', responsibility: '管理字幕样式、重点词、适量音效、轻量特效和封面排版，不添加背景音乐。', tuning: '预留风格说明、模板和数值参数；属于包装配置，不代表需要独立模型。'},
    {name: '工程导出与交付检查', status: '已有实验工程 · 调试待接入', responsibility: '核对MP4、封面与剪映独立轨道工程，检查效果、路径和输出完整性。', tuning: '预留输出参数和验收清单；由导出及检查程序执行，不能靠自然语言宣称通过。'}
  ]}
];
function showDebugModule(module, button) {
  document.querySelectorAll('[data-debug-module]').forEach(n => n.setAttribute('aria-pressed', String(n === button)));
  const root = $('#debug-detail'); root.replaceChildren();
  root.append(node('small', module.status), node('h3', module.name), node('p', module.responsibility), node('h4', '后续调试方式'), node('p', module.tuning), node('p', '真实模型 / 处理器：待接入或后续绑定'), node('p', '指令编辑、选择测试样例、结果对比、保存并应用版本均待接入。', 'notice'));
  const actions = node('div', undefined, 'actions');
  for (const text of ['编辑指令或参数', '选择样例并测试', '保存并应用版本']) { const action = node('button', text + ' · 待接入', 'secondary'); action.disabled = true; actions.append(action); }
  root.append(actions);
}
function renderDebugModules() {
  const root = $('#debug-modules'); let first = true;
  for (const group of debugGroups) {
    const section = node('section', undefined, 'debug-group'); section.append(node('h3', group.name));
    const grid = node('div', undefined, 'debug-grid');
    for (const module of group.items) {
      const button = node('button', undefined, 'debug-module'); button.type = 'button'; button.dataset.debugModule = module.name;
      button.setAttribute('aria-controls', 'debug-detail'); button.setAttribute('aria-pressed', 'false');
      button.append(node('span', module.name), node('small', module.status));
      button.onclick = () => { showDebugModule(module, button); if (window.matchMedia('(max-width:800px)').matches) $('#debug-detail').scrollIntoView({behavior:'smooth', block:'start'}); }; grid.append(button);
      if (first) { first = false; showDebugModule(module, button); button.setAttribute('aria-pressed', 'true'); }
    }
    section.append(grid); root.append(section);
  }
}
renderDebugModules();
const backToWorkbench = node('a', '返回工作台', 'secondary');
backToWorkbench.href = '/#list';
$('header').append(backToWorkbench);

function date(value) { return new Date(value).toLocaleString('zh-CN', {hour12: false}); }
const prepState = {queued: '等待识别资源', recognizing: '识别中', recognized: '识别完成 · 待修改确认', failed: '识别失败'};
const projectState = {creating: '创作中', needs_review: '需审核', failed: '失败', completed: '已完成'};
function selectedPreparation(force = false) {
  const p = state.preparations.find(p => p.id === state.selected);
  if (!p) { $('#preparation-detail').replaceChildren(); return; }
  // Polling updates progress, never replaces an editor while someone is changing words.
  const candidates = p.candidates.filter(card => card.state !== 'discarded');
  const signature = p.id + ':' + p.recognition_complete + ':' + candidates.map(c => c.id + ':' + (c.project_id || '')).join(',');
  if (!force && state.signature === signature && p.recognition_complete) return;
  state.signature = signature;
  const root = $('#preparation-detail');
  const preserved = new Map();
  if (!force) root.querySelectorAll('[data-candidate-id]').forEach(n => preserved.set(n.dataset.candidateId, n));
  root.replaceChildren();
  const progress = node('details', undefined, 'card recognition-progress');
  progress.open = !p.recognition_complete || !!p.error || p.sources.some(source => source.error);
  progress.append(node('summary', prepState[p.state] || p.state));
  progress.append(node('small', `素材已处理 ${p.completed_sources}/${p.sources.length} · ${p.stage} · 准备记录，不是正式项目`));
  const list = node('ul', undefined, 'progress-list');
  for (const source of p.sources) {
    const stage = {queued:'等待资源',done:'转写与原话分段已完成',failed:'失败'}[source.stage] || source.stage;
    const li = node('li', `${source.name} · ${stage}`);
    if (source.cache_reused) li.append(node('p', '已复用本地转写，未重跑识别。'));
    if (source.cache_note) li.append(node('small', source.cache_note));
    if (source.error) li.append(node('p', source.error, 'error'));
    list.append(li);
  }
  progress.append(list);
  if (p.error) progress.append(node('p', p.error, 'error'));
  if (p.state === 'failed' || (p.state === 'recognized' && p.sources.some(s=>s.stage==='failed'||s.screening_incomplete))) {
    const retry = node('button', '重试识别', 'secondary');
    retry.onclick = async () => { retry.disabled = true; try { await api(`/api/preparations/${p.id}/retry`, {}); await refresh(true); } catch(e) { retry.disabled = false; progress.append(node('p', e.message, 'error')); } };
    progress.append(retry);
  }
  root.append(progress);
  if (p.recognition_complete && candidates.length) {
    const picker = node('div', undefined, 'candidate-picker');
    const label = node('label', `文案候选（${candidates.length} 条）`);
    label.htmlFor = 'candidate-picker';
    const select = node('select');
    select.id = 'candidate-picker';
    const editors = node('div');
    for (const [index, card] of candidates.entries()) {
      const title = card.review?.selection.title || card.title;
      const status = card.project_id ? ' · 已建项' : card.review ? ' · 已保存' : '';
      const option = node('option', `${index + 1}. ${title} · ${card.duration.toFixed(1)} 秒${status}`);
      option.value = card.id;
      select.append(option);
      const previous = preserved.get(card.id);
      if (previous && previous.dataset.projectId === (card.project_id || '') && previous.dataset.preparationId === p.id) {
        editors.append(previous);
      }
    }
    const showCandidate = () => {
      const card = candidates.find(candidate => candidate.id === select.value);
      if (![...editors.children].some(editor => editor.dataset.candidateId === card.id)) renderEditor(editors, p, card);
      for (const editor of editors.children) editor.hidden = editor.dataset.candidateId !== card.id;
      root.dataset.activeCandidate = card.id;
    };
    if (candidates.some(card => card.id === root.dataset.activeCandidate)) select.value = root.dataset.activeCandidate;
    select.onchange = showCandidate;
    picker.append(label, select, node('small', '按原话时间分段，主题识别待接入。'));
    root.append(picker, editors);
    showCandidate();
  } else if (p.recognition_complete && p.candidates.length) {
    root.append(node('p', '此准备记录没有剩余候选。', 'empty'));
  }
}
function renderEditor(root, prep, card) {
  const box = node('article', undefined, 'card' + (card.project_id ? ' created' : ''));
  box.dataset.candidateId = card.id; box.dataset.projectId = card.project_id || ''; box.dataset.preparationId = prep.id;
  const saved = card.review;
  let token = saved?.token || null, version = card.edit_version || 0;
  const keep = new Set(saved ? saved.selection.words.map(w => w.id) : card.words.map(w => w.id));
  box.append(node('small', `候选 ${card.id.slice(-6)} · 原始约 ${card.duration.toFixed(1)} 秒 · ${card.selection_method}`));
  const titleLabel = node('label', '主题 / 视频与封面标题');
  const title = document.createElement('input'); title.type = 'text'; title.maxLength = 60;
  title.value = saved?.selection.title || card.title; title.disabled = !!card.project_id;
  const titleId = `title-${prep.id}-${card.id}`; title.id = titleId; titleLabel.htmlFor = titleId;
  box.append(titleLabel, title, node('p', card.warnings.join('；'), 'notice'));
  if (!card.project_id) box.append(node('small', '点击原话删词，再次点击恢复；不能增写、替换或调换文案。'));
  const words = node('div', undefined, 'words');
  const savedStatus = node('p', card.project_id ? '已确认创建，审核版本已冻结。' : saved ? '修改已保存，等待确认创建。' : '识别完成，请核对并保存修改。', 'status-message');
  const save = node('button', '修改完成 · 保存');
  const confirm = node('button', '确认创建项目');
  const acknowledgement = document.createElement('input'); acknowledgement.type = 'checkbox';
  const ackLabel = node('label', undefined, 'ack');
  ackLabel.append(acknowledgement, node('span', '我已回听并核对本条原话与标题，确认此版本；知悉完整语意合规与遮挡检查尚未接入，创建后仍可能暂停。'));
  const update = () => { confirm.disabled = !token || !acknowledgement.checked || !!card.project_id; };
  const dirty = () => { token = null; acknowledgement.checked = false; update(); savedStatus.textContent = '内容有修改，请先保存，再确认创建。'; };
  title.oninput = dirty; acknowledgement.onchange = update;
  for (const word of card.words) {
    const b = node('button', word.text, 'word' + (keep.has(word.id) ? '' : ' removed'));
    b.type = 'button'; b.disabled = !!card.project_id;
    b.title = `${word.source.split('/').pop()} ${word.start.toFixed(2)}–${word.end.toFixed(2)}秒`;
    b.setAttribute('aria-pressed', String(!keep.has(word.id)));
    b.onclick = () => { if (keep.has(word.id)) keep.delete(word.id); else keep.add(word.id); b.classList.toggle('removed', !keep.has(word.id)); b.setAttribute('aria-pressed', String(!keep.has(word.id))); dirty(); };
    words.append(b);
  }
  box.append(words);
  const payload = () => ({title: title.value.trim(), revision: card.revision, edit_version: version, keep_ids: card.words.filter(w => keep.has(w.id)).map(w => w.id)});
  save.onclick = async () => {
    save.disabled = true; confirm.disabled = true;
    // Snapshot exactly the submitted edit; typing during a save must invalidate its confirmation token.
    const submitted = payload();
    try {
      const result = await api(`/api/preparations/${prep.id}/candidates/${card.id}/review`, submitted);
      version = result.edit_version;
      const latest = payload();
      if (latest.title === submitted.title && JSON.stringify(latest.keep_ids) === JSON.stringify(submitted.keep_ids)) {
        token = result.review_token; acknowledgement.checked = false; savedStatus.textContent = result.message;
      } else { token = null; savedStatus.textContent = '保存期间内容又有修改，请再次保存最新版本。'; }
    } catch(e) { token = null; savedStatus.textContent = e.message; }
    finally { save.disabled = false; update(); }
  };
  confirm.onclick = async () => {
    confirm.disabled = true; save.disabled = true;
    try {
      const project = await api(`/api/preparations/${prep.id}/candidates/${card.id}/confirm`, {...payload(), review_token: token, acknowledged: acknowledgement.checked});
      state.project = project.id;
      await refresh(); page('tasks'); $('#formal-projects').open = true; renderProjectDetail();
    } catch(e) { savedStatus.textContent = e.message; }
    finally { save.disabled = false; update(); }
  };
  if (!card.project_id) {
    const discard = node('button', '删除此条', 'secondary discard-candidate');
    discard.onclick = async () => {
      if (!window.confirm('删除当前文案候选？此操作仅移除此条候选。')) return;
      discard.disabled = true;
      try {
        await api(`/api/preparations/${prep.id}/candidates/${card.id}/discard`, {edit_version: version});
        await refresh();
        ($('#candidate-picker') || $('#refresh-preparations')).focus();
      } catch (e) {
        savedStatus.textContent = e.message;
        discard.disabled = false;
      }
    };
    box.append(ackLabel);
    const actions = node('div', undefined, 'actions');
    actions.append(save, confirm, discard);
    box.append(actions);
  }
  else {
    const go = node('button', '查看正式项目', 'secondary');
    go.onclick = () => { state.project = card.project_id; page('tasks'); $('#formal-projects').open = true; renderProjectDetail(); };
    box.append(go);
  }
  box.append(savedStatus); update(); root.append(box);
}
function renderPreparations(force) {
  const root = $('#preparation-list'); root.replaceChildren();
  if (!state.preparations.length) root.append(node('p', '尚无准备记录。导入后会自动开始识别。'));
  for (const p of state.preparations) {
    const button = node('button', undefined, 'preparation-button');
    const name = p.sources[0]?.name || '准备记录';
    button.append(node('strong', p.sources.length > 1 ? `${name} 等 ${p.sources.length} 份` : name),
      node('small', prepState[p.state] || p.state), node('small', date(p.created_at)));
    button.setAttribute('aria-pressed', String(state.selected === p.id));
    button.onclick = () => {
      if (state.selected !== p.id && !window.confirm('切换准备记录会离开当前编辑区，未保存的修改将丢失。继续吗？')) return;
      state.selected = p.id; sessionStorage.setItem('preparation', p.id); state.signature = ''; renderPreparations(true);
      $('#analysis-heading').focus({preventScroll: true});
    };
    root.append(button);
  }
  selectedPreparation(force);
}
function renderProjects() {
  const root = $('#task-rows'); root.replaceChildren();
  const filtered = state.projects.filter(p => state.filter === 'all' || (state.filter === 'creating' ? ['creating','failed'].includes(p.status) : p.status === state.filter));
  if (!filtered.length) { const row = node('tr'); const cell = node('td', state.filter === 'all' ? '暂无正式项目。请先识别完成、保存修改，再确认创建。' : '此状态下暂无任务。'); cell.colSpan = 4; row.append(cell); root.append(row); }
  for (const p of filtered) {
    const row = node('tr'), timeCell = node('td'), time = node('time', date(p.created_at)); time.dateTime = p.created_at; timeCell.append(time);
    const status = node('td'), button = node('button', projectState[p.status] || p.status, 'status-button');
    button.onclick = () => { state.project = p.id; renderProjectDetail(); $('#project-detail').scrollIntoView({behavior:'smooth', block:'start'}); };
    status.append(button, node('p', p.stage));
    row.append(timeCell, node('td', p.title), node('td', p.text, 'text-preview'), status); root.append(row);
  }
  renderProjectDetail();
  const history = $('#history-list'); history.replaceChildren();
  const completed = state.projects.filter(p => p.status === 'completed');
  if (!completed.length) history.append(node('p', '暂无已完成的正式视频。技术测试不会计入此处。'));
  for (const p of completed) history.append(node('p', `${date(p.created_at)} · ${p.title}`));
}
function renderProjectDetail() {
  const root = $('#project-detail'), p = state.projects.find(p => p.id === state.project); root.replaceChildren();
  if (!p) return;
  const box = node('article', undefined, 'card');
  box.append(node('h3', p.title), node('small', `${p.id} · 审核版本 ${p.plan.version}`), node('p', `${projectState[p.status]} · ${p.stage}`));
  if (p.error) box.append(node('p', p.error, 'error'));
  if (p.blockers?.length) {
    box.append(node('p', '项目已正式创建，但以下检查尚未通过，未开始正式渲染：', 'notice'));
    const list = node('ul'); for (const reason of p.blockers) list.append(node('li', reason)); box.append(list);
  }
  box.append(node('p', p.text)); root.append(box);
}
document.querySelectorAll('[data-filter]').forEach(button => button.onclick = () => {
  state.filter = button.dataset.filter;
  document.querySelectorAll('[data-filter]').forEach(n => n.setAttribute('aria-pressed', String(n === button))); renderProjects();
});
async function refresh(force = false) {
  const results = await Promise.all([api('/api/preparations'), api('/api/projects')]);
  state.preparations = results[0]; state.projects = results[1];
  if (!state.preparations.some(p => p.id === state.selected)) state.selected = state.preparations[0]?.id || null;
  renderPreparations(force); renderProjects(); $('#connection').hidden = true;
}
$('#refresh-preparations').onclick = () => {
  if (window.confirm('重新载入会丢弃尚未保存的页面修改，继续吗？')) refresh(true).catch(showConnectionError);
};
function showConnectionError(error) { $('#connection').hidden = false; $('#connection').textContent = `无法读取本机服务：${error.message}。页面修改尚未自动保存。`; }
$('#choose-files').onclick = async () => {
  const button = $('#choose-files'); button.disabled = true; $('#import-status').textContent = '请在系统窗口选择素材…';
  try { const result = await api('/api/choose-sources', {}); if (result.paths.length) { selectedSourcePaths = result.paths;
    $('#selected-sources').replaceChildren(...result.paths.map(path => node('li', path.split('/').pop()))); $('#import-status').textContent = '已选择素材，点击“导入并识别”开始。'; } else $('#import-status').textContent = result.message; }
  catch(e) { $('#import-status').textContent = e.message; } finally { button.disabled = false; }
};
$('#import-sources').onclick = async () => {
  const paths = [...selectedSourcePaths];
  document.querySelectorAll('#sample-sources input:checked').forEach(n => paths.push(n.value));
  const button = $('#import-sources'); button.disabled = true;
  try {
    const selectedPaths=[...new Set(paths)],checked=await api('/api/inspect-sources',{paths:selectedPaths});
    const mediaChoices=await chooseMediaFraming(checked.sources);if(!mediaChoices){$('#import-status').textContent='已取消，尚未创建任务。';return}
    const prep = await api('/api/preparations', {paths:selectedPaths,mediaChoices, kind: $('#source-kind').value});
    state.selected = prep.id; sessionStorage.setItem('preparation', prep.id); state.signature = '';
    $('#import-status').textContent = '已登记识别准备记录，尚未创建项目。';
    selectedSourcePaths = []; $('#selected-sources').replaceChildren(); document.querySelectorAll('#sample-sources input').forEach(n => n.checked = false);
    page('tasks');
    $('#analysis-heading').focus();
    await refresh(true);
  } catch(e) {
    $('#import-status').textContent = e.message;
    if (!$('#page-tasks').hidden) showConnectionError(e);
  } finally { button.disabled = false; }
};
async function start() {
  if (location.hash === '#tasks') page('tasks');
  try {
    const sources = await api('/api/sources');
    if (sources.length) {
      const details = node('details'), list = node('div', undefined, 'source-picks'); details.append(node('summary', '使用已有本地测试素材（优先复用转写缓存）'));
      for (const source of sources) { const label = node('label'); const input = document.createElement('input'); input.type = 'checkbox'; input.value = source.path; label.append(input, document.createTextNode(' ' + source.name)); list.append(label); }
      details.append(list); $('#sample-sources').append(details);
    }
    await refresh();
  } catch(e) { showConnectionError(e); }
  setInterval(async () => {
    if (state.polling || document.hidden) return; state.polling = true;
    try { await refresh(); } catch(e) { showConnectionError(e); } finally { state.polling = false; }
  }, 2000);
}
window.addEventListener('beforeunload', event => {
  if (document.querySelector('.word') && [...document.querySelectorAll('.status-message')].some(n => n.textContent.includes('请先保存') || n.textContent.includes('再次保存'))) { event.preventDefault(); event.returnValue = ''; }
});
start();
