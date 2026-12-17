"use strict";
const $=id=>document.getElementById(id);
const chosen=new Set();
const nodes=new Map();
let rows=[], available=false, busy=false, polling=false, epoch=0;
const names=["Волейбол 1","Волейбол 2","Волейбол 3","Волейбол 4","Волейбол 5","Волейбол 6","Керлинг 1","Керлинг 2"];
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function message(text,error=false){$("message").textContent=text;$("message").classList.toggle("error",error)}
function controls(){
    $("selected").textContent=chosen.size;
    const disabled=busy||!available;
    $("start").disabled=disabled||!chosen.size;
    $("stop").disabled=disabled||!chosen.size;
    $("selectAll").disabled=disabled||!rows.length;
    $("clear").disabled=disabled||!chosen.size;
    for(const [slot,node] of nodes){node.check.checked=chosen.has(slot);node.check.disabled=disabled;node.card.classList.toggle("chosen",chosen.has(slot))}
}
function create(item){
    const card=el("article",undefined,"camera"),label=el("label"),check=el("input");
    check.type="checkbox";const title=el("span");label.append(check,title);
    const image=el("img");image.alt="Локальное превью камеры";image.loading="lazy";
    const detail=el("div",undefined,"detail"),status=el("div"),rate=el("small"),camera=el("small");
    detail.append(status,rate,camera);card.append(label,image,detail);
    check.addEventListener("change",()=>{if(check.checked)chosen.add(item.slot);else chosen.delete(item.slot);controls()});
    $("cards").append(card);return {card,check,title,image,status,rate,camera,lastImage:0};
}
function render(items){
    rows=items;
    const valid=new Set(rows.map(i=>i.slot));
    for(const slot of chosen)if(!valid.has(slot))chosen.delete(slot);
    for(const [slot,node] of nodes)if(!valid.has(slot)){node.card.remove();nodes.delete(slot)}
    let running=0,total=0,measured=0;
    for(const i of rows){
        if(!nodes.has(i.slot))nodes.set(i.slot,create(i));
        const n=nodes.get(i.slot);
        n.title.textContent=i.name;
        n.camera.textContent=names[i.camera-1]||"Камера";
        const active=i.state==="active"&&i.substate==="running";
        if(active)running++;
        const speed=Number.isFinite(i.bitrate)?i.bitrate:null;
        if(active&&speed!==null){total+=speed;measured++}
        n.status.textContent=active?(speed>0?"Вещание идёт":"Запущено · ожидание данных"):i.state==="inactive"?"Остановлено":i.state==="failed"?"Ошибка":i.state==="activating"?"Запуск / повторное подключение":i.state==="deactivating"?"Остановка":"Состояние неизвестно";
        n.status.className=active&&speed>0?"live":i.state==="failed"?"error":"warn";
        n.rate.textContent=speed!==null?speed.toFixed(2)+" Мбит/с":"Битрейт пока неизвестен";
        if(Date.now()-n.lastImage>=5000){n.image.src="/preview/"+i.camera+".jpg?t="+Date.now();n.lastImage=Date.now()}
    }
    $("running").textContent=running+" / "+rows.length;
    $("rate").textContent=running===0?"0 Мбит/с":measured===running?total.toFixed(2)+" Мбит/с":measured?total.toFixed(2)+"+ Мбит/с":"—";
    controls();
}
async function refresh(){
    if(polling||busy)return;polling=true;const seen=epoch;
    try{
        const r=await fetch("/api/operator",{cache:"no-store",signal:AbortSignal.timeout(15000)});
        const d=await r.json();
        if(seen!==epoch)return;
        if(!r.ok||!d.ok||!Array.isArray(d.items))throw Error();
        available=true;render(d.items);
        if(!rows.length)message("Администратор ещё не назначил трансляции.");
        else if($("message").textContent==="Загрузка…"||$("message").textContent==="Связь потеряна. Управление отключено.")message("Готово к управлению.");
    }catch(_){if(seen===epoch){available=false;controls();message("Связь потеряна. Управление отключено.",true)}}
    finally{polling=false}
}
async function action(op){
    if(!available||busy||!chosen.size)return;
    const slots=[...chosen].sort((a,b)=>a-b);
    const list=rows.filter(i=>chosen.has(i.slot)).map(i=>i.name).join(", ");
    if(!confirm((op==="start"?"Запустить":"Остановить")+" трансляции: "+list+"?"))return;
    busy=true;epoch++;controls();message("Команда отправляется…");
    try{
        const r=await fetch("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify({op,slots}),cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();
        if(!r.ok||!d.ok)throw Error();
        message("Команда принята. Проверьте состояния камер.");
    }catch(_){message("Результат не подтверждён. Проверьте состояния перед повтором.",true)}
    finally{busy=false;available=false;controls();refresh()}
}
$("selectAll").onclick=()=>{for(const i of rows)chosen.add(i.slot);controls()};
$("clear").onclick=()=>{chosen.clear();controls()};
$("start").onclick=()=>action("start");$("stop").onclick=()=>action("stop");
refresh();setInterval(refresh,4000);
