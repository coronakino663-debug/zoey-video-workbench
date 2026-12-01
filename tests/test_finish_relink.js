// Exercise the stage 04 controls and the payload sent by the real button handler.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

async function test() {
  const source = fs.readFileSync(path.join(__dirname, '../web/editor/finish-ui.js'), 'utf8');
  const events = [];
  const current = {id:'cut-a', draft:'failed', draftError:'missing'};
  let controls;
  let undoProbe;
  const context = vm.createContext({
    $: () => ({addEventListener() {}}),
    document: {addEventListener() {}}, s: {step:4}, server:true, snippetEnd:null,
    h: String, current, events, msg() {}, close() {}, modal() {},
    draw: () => { controls = vm.runInContext('draftControls(current)', context); },
    choose: async () => ({ok:true, json:async () => ({paths:['/media/new.mov']})}),
    probe: () => new Promise(resolve => { undoProbe = resolve; }),
  });
  vm.runInContext(source, context);
  vm.runInContext(`
    currentCut = () => current;
    currentAsset = () => 'preview';
    drawFinish = draw;
    readFinish = async () => {};
    fetch = choose;
    apiFinish = async (route, payload) => {
      if(route==='/draft-source')return probe();
      events.push([route,payload.id,payload.path]);
      return {reused:false};
    };
  `, context);
  context.draw();
  assert.match(controls, /正在检查原片/);
  undoProbe({required:true, message:'原片已移动'});
  await new Promise(setImmediate);
  assert.match(controls, /data-f="relink"/);
  assert.doesNotMatch(controls, /data-f="draft"/);
  await vm.runInContext("runFinish('relink',{dataset:{}})", context);
  assert.deepEqual(Array.from(events[0]), ['/draft','cut-a','/media/new.mov']);
  current.draft = 'ready';
  current.draftName = '剪映保存的名字';
  context.apiRoot = '/task/test';
  context.draw();
  assert.match(controls, /data-f="launch"/);
  assert.doesNotMatch(controls, /data-f="relink"/);
}
test().catch(error => {console.error(error);process.exitCode=1});
