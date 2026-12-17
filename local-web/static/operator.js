"use strict";
const $=id=>document.getElementById(id);
const chosen=new Set();
const nodes=new Map();
const remoteNodes=new Map(), remoteGroupNodes=new Map();
let remoteRows=[], remoteAvailable=false;
let rows=[], available=false, busy=false, polling=false, epoch=0, role="", remoteBusy=false, remotePolling=false, remoteEpoch=0;
const names=["Волейбол 1","Волейбол 2","Волейбол 3","Волейбол 4","Волейбол 5","Волейбол 6","Керлинг 1","Керлинг 2"];
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function message(text,error=false){$("message").textContent=text;$("message").classList.toggle("error",error)}
function controls(){
    remoteControls();
    $("selected").textContent=chosen.size;
    const disabled=busy||remoteBusy||!available;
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
        node.start.disabled=disabled||!i?.configured||!["inactive","failed"].includes(i?.state);
        node.stop.disabled=disabled||!["active","activating","reloading"].includes(i?.state);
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
    const individual=el("div",undefined,"individual url-actions");
    const start=el("button","▶ Start","primary"),stop=el("button","■ Stop","stop");
    start.type=stop.type="button";
    start.onclick=()=>action("start",[item.slot]);
    stop.onclick=()=>action("stop",[item.slot]);
    individual.append(start,stop);
    detail.append(status,rate,camera,configured,edit,form,individual);card.append(label,image,detail);
    check.addEventListener("change",()=>{if(check.checked)chosen.add(item.slot);else chosen.delete(item.slot);controls()});
    $("cards").append(card);return {card,check,title,image,status,rate,camera,configured,edit,save,url,form,start,stop,lastImage:0};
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
        n.camera.textContent=i.local_ready===true?"Локальный H.264: готов":i.local_ready===false?"Локальный H.264: не готов":"Локальный H.264: неизвестно";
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
        const r=await window.arenaApi("/api/operator",{cache:"no-store",signal:AbortSignal.timeout(15000)});
        const d=await r.json();
        if(seen!==epoch)return;
        if(!r.ok||!d.ok||!Array.isArray(d.items))throw Error();
        const roleChanged=role!==d.role;
        role=d.role;
        if(roleChanged)initRestreamLayout();
        $("accountName").textContent=role;
        $("remoteNav").hidden=role!=="admin";
        $("monitorNav").href="/monitoring";
        $("pageTitle").textContent=role==="volleyball"?"Трансляции — Волейбол":role==="curling"?"Трансляции — Керлинг":"Трансляции — Все площадки";
        updateView();
        available=true;render(d.items);
        if(!rows.length)message("Нет доступных камер.");
        else if($("message").textContent==="Загрузка…"||$("message").textContent==="Связь потеряна. Управление отключено.")message("Готово к управлению.");
    }catch(_){if(seen===epoch){available=false;controls();message("Связь потеряна. Управление отключено.",true)}}
    finally{polling=false}
}
async function action(op,selection=null){
    if(!available||busy||remoteBusy)return;
    const slots=selection||[...chosen].sort((a,b)=>a-b);
    if(!slots.length)return;
    const list=rows.filter(i=>slots.includes(i.slot)).map(i=>names[i.camera-1]||i.name).join(", ");
    if(!confirm((op==="start"?"Запустить":"Остановить")+" трансляции: "+list+"?"))return;
    await submit({op,slots},"Команда отправляется…");
}
async function submit(payload,text){
    if(!available||busy||remoteBusy)return false;
    busy=true;epoch++;controls();message(text);
    try{
        const r=await window.arenaApi("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify(payload),cache:"no-store",signal:AbortSignal.timeout(16000)});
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

function initRestreamLayout(){
    const buttons=[...document.querySelectorAll("[data-restream-columns]")];
    const key="arena-restream-columns:"+role;
    const fallback=role==="curling"?"2":role==="volleyball"?"3":"4";
    function apply(value){
        const columns=["1","2","3","4"].includes(value)?value:fallback;
        $("cards").dataset.columns=columns;
        for(const b of buttons){
            const active=b.dataset.restreamColumns===columns;
            b.classList.toggle("active",active);
            b.setAttribute("aria-pressed",String(active));
        }
    }
    let saved=null;
    try{saved=localStorage.getItem(key)}catch(_){}
    apply(saved);
    for(const b of buttons){
        b.disabled=false;
        b.onclick=()=>{
            const value=b.dataset.restreamColumns;
            apply(value);
            try{localStorage.setItem(key,value)}catch(_){}
        };
    }
}
function updateView(){
    if(role&&location.hash==="#monitoring"){location.replace("/monitoring");return;}
    const view=location.hash==="#remote"&&role==="admin"?"remote":"broadcast";
    $("broadcastSection").hidden=view==="remote";
    $("remoteSection").hidden=view!=="remote";
    document.body.classList.toggle("monitor-only",view==="monitoring");
    const sport=role==="volleyball"?"Волейбол":role==="curling"?"Керлинг":"Все площадки";
    $("pageTitle").textContent=(view==="monitoring"?"Мониторинг — ":"Трансляции — ")+sport;
    $("monitorNav").classList.toggle("active",view==="monitoring");
    $("broadcastNav").classList.toggle("active",view==="broadcast");
    $("remoteNav").classList.toggle("active",view==="remote");
}
function remoteButton(text,fn,cls=""){
    const b=el("button",text,cls);b.type="button";b.disabled=true;b.onclick=fn;return b;
}
function setText(node,value){
    if(node.textContent!==value)node.textContent=value;
}
function remoteControls(){
    const disabled=!remoteAvailable||remoteBusy||busy||role!=="admin";
    for(const group of remoteGroupNodes.values()){
        group.start.disabled=disabled||!remoteRows.length;
        group.stop.disabled=disabled||!remoteRows.length;
    }
    for(const [camera,node] of remoteNodes){
        const item=remoteRows.find(i=>i.camera===camera);
        for(const [target,parts] of node.lines){
            const info=item?.[target];
            parts.start.disabled=disabled||!["inactive","failed"].includes(info?.state);
            parts.stop.disabled=disabled||!["active","activating","reloading"].includes(info?.state);
            parts.auto.disabled=disabled||!["enabled","disabled"].includes(info?.enabled);
        }
    }
}
function createRemoteCard(camera){
    const card=el("article",undefined,"camera"),detail=el("div",undefined,"detail"),lines=new Map();
    detail.append(el("strong",names[camera-1]));
    for(const [target,label] of [["relay","Видео RTMP"],["jpeg","JPEG"]]){
        const line=el("div",undefined,"remote-line"),actions=el("div",undefined,"url-actions");
        const status=el("strong"),meta=el("small");
        const start=remoteButton("Start",()=>remoteAction(target,"start",[camera]),"primary");
        const stop=remoteButton("Stop",()=>remoteAction(target,"stop",[camera]),"stop");
        const auto=remoteButton("Auto",()=>{
            const info=remoteRows.find(i=>i.camera===camera)?.[target];
            if(!["enabled","disabled"].includes(info?.enabled))return;
            remoteAction(target,info.enabled==="enabled"?"disable":"enable",[camera]);
        });
        line.append(status,meta);actions.append(start,stop,auto);
        line.append(actions);detail.append(line);
        lines.set(target,{label,status,meta,start,stop,auto});
    }
    card.append(detail);$("remoteCards").append(card);return {card,lines};
}
function remoteRender(items){
    if(!Array.isArray(items)||items.length!==8||
        new Set(items.map(i=>i?.camera)).size!==8||
        items.some(i=>!Number.isInteger(i?.camera)||i.camera<1||i.camera>8||
            !i.relay||!i.jpeg))throw Error("Invalid remote status");
    remoteRows=items;
    const groups=$("remoteGroups");
    for(const [target,label] of [["relay","Видео"],["jpeg","JPEG"]]){
        if(!remoteGroupNodes.has(target)){
            const start=remoteButton("Start all",()=>remoteAction(target,"start",remoteRows.map(i=>i.camera)),"primary");
            const stop=remoteButton("Stop all",()=>remoteAction(target,"stop",remoteRows.map(i=>i.camera)),"stop");
            groups.append(el("strong",label),start,stop);
            remoteGroupNodes.set(target,{start,stop});
        }
    }
    for(const i of items){
        if(!remoteNodes.has(i.camera))remoteNodes.set(i.camera,createRemoteCard(i.camera));
        const node=remoteNodes.get(i.camera);
        for(const [target,parts] of node.lines){
            const info=i[target],running=info.state==="active"&&info.substate==="running";
            setText(parts.status,parts.label+": "+(running?"Running":info.state==="inactive"?"Stopped":info.state));
            const cls=running?"live":info.state==="failed"?"error":"warn";
            if(parts.status.className!==cls)parts.status.className=cls;
            setText(parts.meta,"Restarts: "+(info.restarts??"—")+" · Autostart: "+info.enabled);
            setText(parts.auto,info.enabled==="enabled"?"Auto OFF":info.enabled==="disabled"?"Auto ON":"Auto");
        }
    }
    remoteAvailable=true;
    remoteControls();
}
async function remoteRefresh(){
    if(role!=="admin"||$("remoteSection").hidden||remoteBusy||remotePolling||busy)return;
    remotePolling=true;const seen=remoteEpoch;
    try{
        const r=await window.arenaApi("/api/remote",{cache:"no-store",signal:AbortSignal.timeout(15000)});
        const d=await r.json();if(seen!==remoteEpoch)return;
        if(!r.ok||!d.ok)throw Error();
        remoteRender(d.items);
        if($("remoteMessage").textContent.startsWith("Состояние VPS недоступно"))$("remoteMessage").textContent="Состояние служб обновлено.";
    }catch(_){if(seen===remoteEpoch){remoteAvailable=false;remoteControls();$("remoteMessage").textContent="Состояние VPS недоступно. Последние данные не актуальны; управление отключено.";}}
    finally{remotePolling=false}
}
async function remoteAction(target,action,slots){
    if(role!=="admin"||remoteBusy||busy||!remoteAvailable||!slots.length)return;
    if(!confirm(action.toUpperCase()+" "+target+" — "+slots.map(i=>names[i-1]).join(", ")+"?"))return;
    remoteBusy=true;remoteAvailable=false;remoteEpoch++;controls();
    for(const b of $("remoteSection").querySelectorAll("button"))b.disabled=true;
    $("remoteMessage").textContent="Команда отправляется…";
    try{
        const r=await window.arenaApi("/api/remote",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify({op:"remote_action",target,action,slots}),cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();if(!r.ok||!d.ok)throw Error();
        $("remoteMessage").textContent="Команда принята. Проверьте состояние служб.";
    }catch(_){$("remoteMessage").textContent="Результат не подтверждён. Проверьте состояние перед повтором."}
    finally{remoteBusy=false;controls();remoteRefresh()}
}
window.addEventListener("hashchange",()=>{updateView();remoteRefresh()});
refresh();setInterval(refresh,4000);setInterval(remoteRefresh,4000);
