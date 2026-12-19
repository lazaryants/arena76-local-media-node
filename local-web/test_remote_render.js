"use strict";
// Lightweight regression test: the real renderer must retain the same DOM
// nodes and handlers across polling, including when a service changes state.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
class Element {
    constructor(){this.children=[];this.textContent="";this.className="";this.disabled=false;}
    append(...nodes){this.children.push(...nodes);}
}
const groups=new Element(),cards=new Element();
const source=fs.readFileSync(__dirname+"/static/operator.js","utf8");
const start=source.indexOf("function remoteButton("),end=source.indexOf("async function remoteRefresh()",start);
assert(start>=0&&end>start);
const context=vm.createContext({assert,groups,cards,Element});
vm.runInContext(`
const $=id=>id==="remoteGroups"?groups:cards;
const el=(tag,text="",cls="")=>Object.assign(new Element(),{textContent:text,className:cls});
const names=Array.from({length:8},(_,i)=>"Camera "+(i+1));
const remoteNodes=new Map(),remoteGroupNodes=new Map();
let remoteRows=[],remoteAvailable=false,remoteBusy=false,busy=false,role="admin";
let called;
function remoteAction(...args){called=args;}
`+source.slice(start,end)+`
const info=()=>({state:"inactive",substate:"dead",enabled:"enabled",restarts:0});
const items=Array.from({length:8},(_,i)=>({camera:i+1,relay:info(),jpeg:info()}));
remoteRender(items);
const card=cards.children[0],button=remoteNodes.get(1).lines.get("relay").start;
const group=groups.children[1];
assert.equal(cards.children.length,8);
assert.equal(groups.children.length,6);
remoteRender(items);
assert.equal(cards.children[0],card);
assert.equal(groups.children[1],group);
assert.equal(remoteNodes.get(1).lines.get("relay").start,button);
assert.equal(button.disabled,false);
items[0].relay={state:"active",substate:"running",enabled:"disabled",restarts:1};
remoteRender(items);
assert.equal(cards.children[0],card);
assert.equal(button.disabled,true);
const line=remoteNodes.get(1).lines.get("relay");
assert.equal(line.stop.disabled,false);
assert.equal(line.status.textContent,"Видео RTMP: Работает");
assert.equal(line.auto.textContent,"Включить автозапуск");
line.auto.onclick();
assert.equal(called[1],"enable");
items[0].relay.enabled="enabled";
remoteRender(items);
assert.equal(line.auto.textContent,"Отключить автозапуск");
line.auto.onclick();
assert.equal(called[1],"disable");
assert.equal(group.textContent,"Запустить все");
remoteAvailable=false;
remoteControls();
assert.equal(line.stop.disabled,true);
assert.equal(group.disabled,true);
assert.throws(()=>remoteRender([]));
assert.equal(cards.children.length,8);
`,context);
console.log("Remote rendering regression: OK");
