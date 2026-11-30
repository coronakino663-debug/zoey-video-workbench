// Pure text/timeline regression test; no browser or production data access.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../web/editor/app.js'),'utf8');
const groups=JSON.parse(process.argv[2]);
const block=source.slice(source.indexOf('const unitPatterns='),source.indexOf('const flagged='))
  .replace('__WORD_GROUPS__',JSON.stringify(groups));
const rangeBlock=source.slice(source.indexOf('function ranges('),source.indexOf('const total='));
const cueBlock=source.slice(source.indexOf('function getCues('),source.indexOf('function msg('));
const context=vm.createContext({assert});
vm.runInContext(`
const cache=new Map(),s={edits:{}};
const card={id:'01',label:'标题',first:0,last:3};
const raw=['这是','运','线','结束'].map((x,i)=>({i,last:i,a:i*1000,b:(i+1)*1000,x,t:x}));
const inClip=()=>raw,clip=()=>card;
${block}
${rangeBlock}
${cueBlock}
const old={first:0,last:3,keep:{2:true},heard:{},fix:{}};
const fresh=originalDraft(card);
assert.equal(fresh.unitRevision,'v2');
assert.equal(units(card,fresh).map(w=>w.x).join('|'),'这是|运线|结束');
fresh.fix[1]='孕线';s.edits['01']={d:fresh};
assert.equal(manuscript(card,fresh),'这是孕线结束');
assert.equal(manuscript(card,old),'这是运结束');
assert.equal(JSON.stringify(ranges(card,old)),JSON.stringify([[0,2000],[3000,4000]]));
assert.equal(getCues(card,old).map(c=>c.t).join(''),'这是运结束');
s.edits['01'].d=old;
assert.equal(units(card).map(w=>w.i).join(','),'0,1,2,3');
assert.equal(manuscript(card,fresh),'这是孕线结束');
`,context);
console.log('Browser manuscript / restore / source intervals: passed');
