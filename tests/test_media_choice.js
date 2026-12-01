// Real modal handler: multiple inputs, explicit choice, cancellation, and saved retries.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
class Element {
 constructor(tag){this.tag=tag;this.children=[];this.style={};this.handlers={};}
 append(...nodes){this.children.push(...nodes);for(const n of nodes)n.parent=this;}
 addEventListener(name,fn){this.handlers[name]=fn;}
 all(tag){return this.children.flatMap(n=>[...(n.tag===tag?[n]:[]),...n.all(tag)]);}
 querySelector(){return this.all('input').find(n=>n.checked);}
 showModal(){this.open=true;}
 close(){this.open=false;this.handlers.close();}
 remove(){this.parent.children=this.parent.children.filter(n=>n!==this);}
}
async function main(){
 const body=new Element('body'),document={body,createElement:t=>new Element(t),createTextNode:t=>Object.assign(new Element('text'),{textContent:t})};
 const ctx=vm.createContext({document});vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/media-choice.js'),'utf8'),ctx);
 const source=(key,orientation='landscape')=>({key,name:key,width:1920,height:1080,orientation});
 const choose=ctx.chooseMediaFraming;
 assert.deepEqual(Object.keys(await choose([source('portrait','portrait')])),[]);assert.equal(body.children.length,0);
 let pending=choose([source('a'),source('b')]);let dialog=body.children[0];
 assert.equal(dialog.open,true);let inputs=dialog.all('input'),[cancel,accept]=dialog.all('button');
 assert.equal(accept.disabled,true);assert.equal(inputs.some(i=>i.checked),false);
 inputs[0].checked=true;dialog.handlers.change();assert.equal(accept.disabled,true);
 inputs[3].checked=true;dialog.handlers.change();assert.equal(accept.disabled,false);
 accept.onclick();assert.equal(JSON.stringify(await pending),'{"a":"landscape","b":"portrait-fit"}');assert.equal(body.children.length,0);
 const saved={a:'landscape'};assert.equal(JSON.stringify(await choose([source('a')],saved)),JSON.stringify(saved));assert.equal(body.children.length,0);
 pending=choose([source('a')]);dialog=body.children[0];dialog.all('button')[0].onclick();assert.equal(await pending,null);
 pending=choose([source('a')]);dialog=body.children[0];dialog.close();assert.equal(await pending,null);assert.equal(body.children.length,0);
 assert.deepEqual(saved,{a:'landscape'});
}
main().catch(error=>{console.error(error);process.exitCode=1});
