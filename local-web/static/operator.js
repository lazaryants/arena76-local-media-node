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
    $("start").disabled=disabled||!chosen.size||rows.some(i=>chosen.has(i.slot)&&!i.configured);
    $("stop").disabled=disabled||!chosen.size;
    $("selectAll").disabled=disabled||!rows.some(i=>i.configured);
    $("clear").disabled=disabled||!chosen.size;
    for(const [slot,node] of nodes){
        const i=rows.find(x=>x.slot===slot);
        node.check.checked=chosen.has(slot);
        node.check.disabled=disabled||!i||(!i.configured&&i.state==="inactive");
        node.card.classList.toggle("chosen",chosen.has(slot));
        node.edit.disabled=disabled||!i?.editable;
        node.save.disabled=disabled||!i?.editable;
        node.url.disabled=disabled||!i?.editable;
    }
}
function create(item){
    const card=el("article",undefined,"camera"),label=el("label"),check=el("input");
    check.type="checkbox";const title=el("span");label.append(check,title);
    const image=el("img");image.alt="Локальное превью камеры";image.loading="lazy";
    const detail=el("div",undefined,"detail"),status=el("div"),rate=el("small"),camera=el("small");
    const configured=el("small"), edit=el("button","Вставить ссылку","url-button");
    edit.type="button";
    const form=el("form",undefined,"url-editor");form.hidden=true;form.autocomplete="off";
    const hint=el("small","Полный RTMP/RTMPS URL с ключом из VK. Сохранённый ключ не показывается.");
    const url=el("input");url.type="password";url.required=true;url.maxLength=2048;url.autocomplete="new-password";url.placeholder="rtmp(s)://…";url.spellcheck=false;url.setAttribute("aria-label","Полная ссылка вещания");
    const buttons=el("div",undefined,"url-actions");
    const save=el("button","Сохранить ссылку");save.type="submit";
    const cancel=el("button","Отмена");cancel.type="button";
    buttons.append(save,cancel);form.append(hint,url,buttons);
    edit.addEventListener("click",()=>{form.hidden=false;url.value="";url.focus()});
    cancel.addEventListener("click",()=>{form.hidden=true;url.value=""});
    form.addEventListener("submit",async event=>{
        event.preventDefault();
        const value=url.value.trim();
        if(!value||!available||busy)return;
        url.value="";
        if(await submit({op:"save",slot:item.slot,url:value},"Сохранение ссылки…")){
            form.hidden=true;
        }
    });
    detail.append(status,rate,camera,configured,edit,form);card.append(label,image,detail);
    check.addEventListener("change",()=>{if(check.checked)chosen.add(item.slot);else chosen.delete(item.slot);controls()});
    $("cards").append(card);return {card,check,title,image,status,rate,camera,configured,edit,save,url,form,lastImage:0};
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
        n.title.textContent=names[i.camera-1]||i.name;
        n.configured.textContent=i.configured?"Ссылка сохранена":"Ссылка не задана";
        n.configured.className=i.configured?"configured":"unconfigured";
        n.edit.textContent=i.configured?"Заменить ссылку":"Вставить ссылку";
        n.camera.textContent=names[i.camera-1]||"Камера";
        const active=i.state==="active"&&i.substate==="running";
        if(active)running++;
        const speed=Number.isFinite(i.bitrate)?i.bitrate:null;
        if(active&&speed!==null){total+=speed;measured++}
        n.status.textContent=active?(speed>0?"Данные отправляются":"Запущено · ожидание данных"):i.state==="inactive"?(i.configured?"Остановлено":"Ожидание ссылки"):i.state==="failed"?"Ошибка":i.state==="activating"?"Запуск / повторное подключение":i.state==="deactivating"?"Остановка":"Состояние неизвестно";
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
        $("pageTitle").textContent=d.role==="volleyball"?"Трансляции — Волейбол":d.role==="curling"?"Трансляции — Керлинг":"Трансляции";
        available=true;render(d.items);
        if(!rows.length)message("Нет доступных камер.");
        else if($("message").textContent==="Загрузка…"||$("message").textContent==="Связь потеряна. Управление отключено.")message("Готово к управлению.");
    }catch(_){if(seen===epoch){available=false;controls();message("Связь потеряна. Управление отключено.",true)}}
    finally{polling=false}
}
async function action(op){
    if(!available||busy||!chosen.size)return;
    const slots=[...chosen].sort((a,b)=>a-b);
    const list=rows.filter(i=>chosen.has(i.slot)).map(i=>names[i.camera-1]||i.name).join(", ");
    if(!confirm((op==="start"?"Запустить":"Остановить")+" трансляции: "+list+"?"))return;
    await submit({op,slots},"Команда отправляется…");
}
async function submit(payload,text){
    if(!available||busy)return false;
    busy=true;epoch++;controls();message(text);
    try{
        const r=await fetch("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify(payload),cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();
        if(!r.ok||!d.ok){
            if(payload.op==="save")message("Ссылка не сохранена. Проверьте полный RTMP/RTMPS URL и остановите трансляцию перед изменением.",true);
            else message("Команда не подтверждена. Проверьте состояния камер.",true);
            return false;
        }
        message(payload.op==="save"?"Ссылка сохранена. Можно запускать трансляцию.":"Команда принята. Проверьте состояния камер.");
        return true;
    }catch(_){message("Результат не подтверждён. Проверьте состояния перед повтором.",true);return false}
    finally{busy=false;available=false;controls();refresh()}
}
$("selectAll").onclick=()=>{for(const i of rows)if(i.configured)chosen.add(i.slot);controls()};
$("clear").onclick=()=>{chosen.clear();controls()};
$("start").onclick=()=>action("start");$("stop").onclick=()=>action("stop");
refresh();setInterval(refresh,4000);
