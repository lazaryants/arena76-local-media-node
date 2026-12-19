"use strict";
const $=id=>document.getElementById(id);
const chosen=new Set();
const nodes=new Map();
const remoteNodes=new Map(), remoteGroupNodes=new Map();
let remoteRows=[], remoteAvailable=false;
let rows=[], available=false, busy=false, polling=false, epoch=0, role="", remoteBusy=false, remotePolling=false, remoteEpoch=0;
const audioLabels={auto:"Авто — звук камеры или тишина",source:"Звук камеры (AAC)",silent:"Тишина (AAC)",none:"Без аудиодорожки"};
const names=["Волейбол 1","Волейбол 2","Волейбол 3","Волейбол 4","Волейбол 5","Волейбол 6","Керлинг 1","Керлинг 2"];
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}

// Native HTML dialog, styled by the portal rather than the browser's confirm().
let pendingConfirmation=null;
function confirmOperation(title,details,label,danger=false){
    if(pendingConfirmation)return Promise.resolve(false);
    const dialog=el("dialog",undefined,"operation-confirm");
    dialog.setAttribute("aria-labelledby","operation-confirm-title");
    dialog.setAttribute("aria-describedby","operation-confirm-details");
    const heading=el("h2",title);heading.id="operation-confirm-title";
    const description=el("p",details);description.id="operation-confirm-details";
    const actions=el("div",undefined,"operation-confirm-actions");
    const cancel=el("button","Отмена"),accept=el("button",label,danger?"stop":"primary");
    cancel.type=accept.type="button";
    cancel.autofocus=true;
    actions.append(cancel,accept);dialog.append(heading,description,actions);
    document.querySelector("main").append(dialog);
    pendingConfirmation=dialog;
    return new Promise(resolve=>{
        function finish(accepted){
            pendingConfirmation=null;dialog.remove();resolve(accepted);
        }
        cancel.onclick=()=>dialog.close("cancel");
        accept.onclick=()=>dialog.close("accept");
        dialog.addEventListener("close",()=>finish(dialog.returnValue==="accept"),{once:true});
        try{dialog.showModal();cancel.focus()}
        catch(_){finish(false)}
    });
}

function message(text,error=false){$("message").textContent=text;$("message").classList.toggle("error",error)}
function controls(){
    remoteControls();
    $("selected").textContent=chosen.size;
    const disabled=role==="viewer"||busy||remoteBusy||!available;
    $("start").disabled=disabled||!chosen.size||rows.some(i=>chosen.has(i.slot)&&!i.configured);
    $("stop").disabled=disabled||!chosen.size;
    $("selectAll").disabled=disabled||!rows.some(i=>i.configured);
    $("clear").disabled=disabled||!chosen.size;
    for(const [slot,node] of nodes){
        const i=rows.find(x=>x.slot===slot);
        node.check.checked=chosen.has(slot);
        node.check.disabled=disabled||!i||(!i.configured&&i.state==="inactive");
        node.card.classList.toggle("chosen",chosen.has(slot));
        const locked=disabled||!i?.editable;
        node.edit.disabled=locked||(i?.profiles?.length??0)>=16;
        node.save.disabled=locked;
        node.url.readOnly=locked||node.loadingProfile;
        node.profileName.readOnly=locked||node.loadingProfile;
        node.audioMode.disabled=locked||node.loadingProfile;
        node.save.disabled=locked||node.loadingProfile;
        for(const b of node.profileList.querySelectorAll("button,input"))b.disabled=b.dataset.read==="true"?disabled:locked||b.dataset.selected==="true";
        node.diagButton.disabled=disabled||node.diagLoading;
        node.start.disabled=disabled||!i?.configured||!["inactive","failed"].includes(i?.state);
        node.stop.disabled=disabled||!["active","activating","reloading"].includes(i?.state);
    }
}
function create(item){
    const card=el("article",undefined,"camera"),label=el("label"),check=el("input");
    check.type="checkbox";const title=el("span");label.append(check,title);
    const image=el("img");image.alt="Локальное превью камеры";image.loading="lazy";
    const detail=el("div",undefined,"detail"),status=el("div"),rate=el("small"),camera=el("small");
    const configured=el("small"), edit=el("button","+ Добавить получателя","url-button");
    edit.type="button";
    const profileList=el("div",undefined,"profile-list");
    const form=el("form",undefined,"url-editor");form.hidden=true;form.autocomplete="off";
    const hint=el("small","Полная ссылка RTMP/RTMPS с ключом. Не передавайте её посторонним.");
    const profileName=el("input");profileName.type="text";profileName.maxLength=64;profileName.required=true;profileName.placeholder="Название (VK, YouTube…)";profileName.setAttribute("aria-label","Название получателя");
    const url=el("input");url.type="text";url.maxLength=2048;url.autocomplete="off";url.autocapitalize="off";url.placeholder="rtmp(s)://…";url.spellcheck=false;url.setAttribute("aria-label","Полная ссылка вещания");
    const buttons=el("div",undefined,"url-actions");
    const save=el("button","Сохранить");save.type="submit";
    const cancel=el("button","Отмена");cancel.type="button";
    const audioMode=el("select");audioMode.setAttribute("aria-label","Звуковая дорожка");
    for(const [value,label] of Object.entries(audioLabels)){const option=el("option",label);option.value=value;audioMode.append(option)}
    const audioLabel=el("label","Звуковая дорожка");audioLabel.className="audio-label";audioLabel.append(audioMode);
    buttons.append(save,cancel);form.append(profileName,hint,url,audioLabel,buttons);
    let editing=null, formEpoch=0;
    async function openForm(profile=null){
        if(!available||busy||remoteBusy)return;
        const n=nodes.get(item.slot), seq=++formEpoch;
        editing=profile?.id??null;
        form.hidden=false;profileName.value=profile?.name??"";url.value="";
        audioMode.value=profile?.audio_mode??(profile?"source":"auto");
        url.required=true;
        url.placeholder=profile?"Загрузка ссылки…":"rtmp(s)://…";
        n.loadingProfile=!!profile;controls();
        if(!profile){profileName.focus();return;}
        try{
            const r=await window.arenaApi("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify({op:"profile_read",slot:item.slot,id:profile.id}),cache:"no-store",signal:AbortSignal.timeout(15000)});
            const d=await r.json();
            if(seq!==formEpoch)return;
            if(!r.ok||!d.ok||typeof d.profile?.url!=="string"||d.profile.id!==profile.id)throw Error();
            profileName.value=d.profile.name;
            url.value=d.profile.url;
            audioMode.value=d.profile.audio_mode||"source";
            url.placeholder="rtmp(s)://…";
            url.focus();
        }catch(_){
            if(seq!==formEpoch)return;
            form.hidden=true;url.value="";editing=null;
            message("Не удалось открыть сохранённую ссылку.",true);
        }finally{
            if(seq===formEpoch){n.loadingProfile=false;controls();}
        }
    }
    edit.addEventListener("click",()=>openForm());
    cancel.addEventListener("click",()=>{++formEpoch;nodes.get(item.slot).loadingProfile=false;form.hidden=true;url.value="";editing=null;controls()});
    form.addEventListener("submit",async event=>{
        event.preventDefault();
        const value=url.value.trim(),name=profileName.value.trim();
        if(!name||!value||!available||busy||remoteBusy||nodes.get(item.slot).loadingProfile||!rows.find(i=>i.slot===item.slot)?.editable)return;
        const payload={op:editing?"profile_edit":"profile_add",slot:item.slot,name,url:value,audio_mode:audioMode.value};
        if(editing)payload.id=editing;
        if(await submit(payload,"Сохранение получателя…")){
            form.hidden=true;url.value="";editing=null;
        }
    });
    const individual=el("div",undefined,"individual url-actions");
    const start=el("button","▶ Запустить","primary"),stop=el("button","■ Остановить","stop");
    start.type=stop.type="button";
    start.onclick=()=>action("start",[item.slot]);
    stop.onclick=()=>action("stop",[item.slot]);
    individual.append(start,stop);
    const diagButton=el("button","Диагностика","url-button diagnostic-toggle");diagButton.type="button";
    const diagPanel=el("div",undefined,"diagnostic-panel");diagPanel.hidden=true;
    diagButton.onclick=()=>openDiagnostics(item.slot);
    detail.append(status,rate,camera,configured,profileList,edit,form,individual,diagButton,diagPanel);card.append(label,image,detail);
    check.addEventListener("change",()=>{if(check.checked)chosen.add(item.slot);else chosen.delete(item.slot);controls()});
    $("cards").append(card);return {card,check,title,image,status,rate,camera,configured,edit,save,url,form,profileName,audioMode,profileList,openForm,start,stop,lastImage:0,profileSignature:null,loadingProfile:false,diagButton,diagPanel,diagLoading:false};
}
const diagnosticLabels={
    starting:"Запуск ретрансляции",
    audio_source:"Аудио: исходная AAC-дорожка",
    audio_silent:"Аудио: синтетическая тишина AAC",
    audio_none:"Аудио отключено",
    audio_missing:"В локальном потоке нет AAC; выберите «Авто» или «Тишина»",
    audio_metadata_unavailable:"Не удалось получить сведения о дорожках MediaMTX",
    audio_source_unavailable:"Локальный H.264-источник не готов",
    bytes_sent:"Передано данных",
    startup_failed:"Не удалось запустить медиаконвейер",
    pipeline_error:"Ошибка медиаконвейера (точная причина неизвестна)",
    source_error:"Ошибка локального RTSP-источника",
    output_error:"Ошибка RTMP/RTMPS-выхода: проверьте адрес, ключ, сеть и принимающий сервер",
    mux_error:"Ошибка объединения аудио и видео",
    unexpected_eos:"Источник или конвейер неожиданно завершился",
    send_timeout:"30 секунд без прогресса отправки данных",
    worker_failure:"Ошибка службы ретрансляции"
};
async function openDiagnostics(slot){
    const n=nodes.get(slot);
    if(!n||role==="viewer"||!available||busy||remoteBusy||n.diagLoading)return;
    n.diagLoading=true;n.diagPanel.hidden=false;n.diagPanel.textContent="Загрузка диагностики…";controls();
    try{
        const r=await window.arenaApi("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify({op:"diagnostics",slot}),cache:"no-store",signal:AbortSignal.timeout(15000)});
        const d=await r.json();
        if(!r.ok||!d.ok||!Array.isArray(d.events))throw Error();
        n.diagPanel.replaceChildren();
        n.diagPanel.append(el("strong","Служба: "+d.state+" / "+d.substate),
            el("small","Результат: "+({success:"успешно","exit-code":"ошибка процесса",timeout:"тайм-аут",unknown:"нет данных"}[d.result]||d.result)+" · Перезапуски: "+(d.restarts??"—")));
        n.diagPanel.append(el("small",d.journal_available?"Последние события (до 30 минут, включая прежние попытки):":"Журнал недоступен"));
        if(d.journal_available&&!d.events.length)n.diagPanel.append(el("small","Нет событий в журнале за выбранный период."));
        for(const e of d.events.slice().reverse()){
            const label=diagnosticLabels[e.code];
            if(!label)continue;
            const time=new Date(e.time*1000).toLocaleTimeString();
            n.diagPanel.append(el("small",time+" · "+label+(e.code==="bytes_sent"&&Number.isFinite(e.bytes)?": "+(e.bytes/1e6).toFixed(2)+" МБ":"")));
        }
    }catch(_){n.diagPanel.textContent="Диагностика недоступна. Попробуйте обновить."}
    finally{
        n.diagLoading=false;
        const close=el("button","Закрыть","url-button");close.type="button";
        close.onclick=()=>{n.diagPanel.hidden=true;n.diagPanel.replaceChildren();n.diagButton.textContent="Диагностика"};
        n.diagPanel.append(close);n.diagButton.textContent="Обновить диагностику";controls();
    }
}
function renderProfiles(n,i){
    const profiles=Array.isArray(i.profiles)?i.profiles:[];
    const signature=JSON.stringify([profiles,i.selected_profile]);
    if(n.profileSignature===signature)return;
    n.profileSignature=signature;
    n.profileList.replaceChildren();
    for(const p of profiles){
        const selected=p.id===i.selected_profile;
        const line=el("div",undefined,"profile-row"+(selected?" active":""));
        const choose=el("button",selected?"●":"○","profile-select");
        choose.type="button";choose.dataset.selected=String(selected);
        choose.title=selected?"Выбранный получатель":"Выбрать "+p.name;
        choose.setAttribute("aria-label",choose.title);choose.setAttribute("aria-pressed",String(selected));
        choose.onclick=()=>submit({op:"profile_select",slot:i.slot,id:p.id},"Выбор получателя…");
        const info=el("div",undefined,"profile-info");
        info.append(el("strong",p.name),el("small",p.host||"RTMP"),el("small","Звук: "+({auto:"авто",source:"с камеры",silent:"тишина",none:"без аудиодорожки"}[p.audio_mode||"source"]||"нет данных")));
        const actions=el("div",undefined,"profile-actions");
        const edit=el("button","✎");edit.type="button";edit.dataset.read="true";edit.title="Открыть ссылку / редактировать "+p.name;edit.setAttribute("aria-label",edit.title);edit.onclick=()=>n.openForm(p);
        const remove=el("button","×");remove.type="button";remove.title="Удалить "+p.name;remove.setAttribute("aria-label",remove.title);
        remove.onclick=async()=>{
            if(!await confirmOperation("Удалить получателя?","«"+p.name+"» · "+(names[i.camera-1]||i.name),"Удалить",true))return;
            const current=rows.find(row=>row.slot===i.slot);
            if(!current?.editable||!current.profiles?.some(profile=>profile.id===p.id&&profile.name===p.name))return;
            await submit({op:"profile_delete",slot:i.slot,id:p.id},"Удаление получателя…");
        };
        actions.append(edit,remove);line.append(choose,info,actions);n.profileList.append(line);
    }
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
        if(role==="viewer"){
            const remote=i.remote_state==="active"&&i.remote_substate==="running";
            n.configured.textContent="Передача на VPS: "+(remote?"запущена":i.remote_state==="inactive"?"Остановлено":i.remote_state==="failed"?"Ошибка":i.remote_state==="activating"?"Подключение":"Неизвестно");
            n.configured.className=remote?"live":"warn";
        }else{
            const selected=i.profiles?.find(p=>p.id===i.selected_profile);
            n.configured.textContent=selected?"Получатель: "+selected.name:"Получатель не выбран";
            n.configured.className=i.configured?"configured":"unconfigured";
            renderProfiles(n,i);
        }
        n.camera.textContent=i.local_ready===true?"Локальный H.264: готов":i.local_ready===false?"Локальный H.264: не готов":"Локальный H.264: неизвестно";
        const active=i.state==="active"&&i.substate==="running";
        if(active)running++;
        const speed=Number.isFinite(i.bitrate)?i.bitrate:null;
        if(active&&speed!==null){total+=speed;measured++}
        n.status.textContent=active?(speed>0?"Данные отправляются":"Запущено · ожидание данных"):i.state==="inactive"?(i.configured||role==="viewer"?"Остановлено":"Ожидание ссылки"):i.state==="failed"?"Ошибка":i.state==="activating"?"Запуск / повторное подключение":i.state==="deactivating"?"Остановка":"Состояние неизвестно";
        if(role==="viewer")n.status.textContent="Прямое вещание: "+n.status.textContent;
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
        document.body.classList.toggle("viewer-mode",role==="viewer");
        $("remoteNav").hidden=role!=="admin";
        $("monitorNav").href="/monitoring";
        $("pageTitle").textContent=role==="volleyball"?"Трансляции — Волейбол":role==="curling"?"Трансляции — Керлинг":"Трансляции — Все площадки";
        updateView();
        available=true;render(d.items);
        if(!rows.length)message("Нет доступных камер.");
        else if($("message").textContent==="Загрузка…"||$("message").textContent==="Связь потеряна. Управление отключено.")message(role==="viewer"?"Режим наблюдения.":"Готово к управлению.");
    }catch(_){if(seen===epoch){available=false;controls();message("Связь потеряна. Управление отключено.",true)}}
    finally{polling=false}
}
async function action(op,selection=null){
    if(role==="viewer"||!available||busy||remoteBusy)return;
    const slots=selection||[...chosen].sort((a,b)=>a-b);
    if(!slots.length)return;
    const starting=op==="start";
    const targets=()=>rows.filter(i=>slots.includes(i.slot));
    const snapshot=()=>JSON.stringify(targets().map(i=>[i.slot,i.camera,...(starting?[i.configured,i.selected_profile,i.profiles?.find(p=>p.id===i.selected_profile)?.name]:[])]));
    if(targets().length!==slots.length||(starting&&targets().some(i=>!i.configured)))return;
    const original=snapshot(),originalRole=role;
    const list=targets().map(i=>(names[i.camera-1]||i.name)+(starting?" → "+(i.profiles?.find(p=>p.id===i.selected_profile)?.name||"Получатель"):"")).join("\n");
    const label=starting?"Запустить":"Остановить";
    if(!await confirmOperation(label+(slots.length===1?" трансляцию?":" трансляции?"),list,label,!starting))return;
    if(role!==originalRole||$("broadcastSection").hidden||!available||busy||remoteBusy||snapshot()!==original){
        message("Состояние изменилось. Проверьте камеры и повторите команду.",true);return;
    }
    await submit({op,slots},"Команда отправляется…");
}
async function submit(payload,text){
    if(role==="viewer"||!available||busy||remoteBusy)return false;
    busy=true;epoch++;controls();message(text);
    try{
        const r=await window.arenaApi("/api/operator",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify(payload),cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();
        if(!r.ok||!d.ok){
            if(payload.op.startsWith("profile_")||payload.op==="save")message("Изменение не выполнено. Проверьте название и ссылку, наличие дубликатов и состояние трансляции.",true);
            else message("Команда не подтверждена. Проверьте состояния камер.",true);
            return false;
        }
        message(payload.op.startsWith("profile_")?"Получатели обновлены.":payload.op==="save"?"Ссылка сохранена.":"Команда принята. Проверьте состояния камер.");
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
    document.title="Arena76 Local — "+(view==="remote"?"Передача на VPS":"Трансляции");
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
        const start=remoteButton("Запустить",()=>remoteAction(target,"start",[camera]),"primary");
        const stop=remoteButton("Остановить",()=>remoteAction(target,"stop",[camera]),"stop");
        const auto=remoteButton("Автозапуск",()=>{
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
            !i.relay||!i.jpeg))throw Error("Некорректное состояние служб VPS");
    remoteRows=items;
    const groups=$("remoteGroups");
    for(const [target,label] of [["relay","Видео"],["jpeg","JPEG"]]){
        if(!remoteGroupNodes.has(target)){
            const start=remoteButton("Запустить все",()=>remoteAction(target,"start",remoteRows.map(i=>i.camera)),"primary");
            const stop=remoteButton("Остановить все",()=>remoteAction(target,"stop",remoteRows.map(i=>i.camera)),"stop");
            groups.append(el("strong",label),start,stop);
            remoteGroupNodes.set(target,{start,stop});
        }
    }
    for(const i of items){
        if(!remoteNodes.has(i.camera))remoteNodes.set(i.camera,createRemoteCard(i.camera));
        const node=remoteNodes.get(i.camera);
        for(const [target,parts] of node.lines){
            const info=i[target],running=info.state==="active"&&info.substate==="running";
            setText(parts.status,parts.label+": "+(running?"Работает":({inactive:"Остановлено",failed:"Ошибка",activating:"Запуск",deactivating:"Остановка",reloading:"Перезагрузка"}[info.state]||"Нет данных")));
            const cls=running?"live":info.state==="failed"?"error":"warn";
            if(parts.status.className!==cls)parts.status.className=cls;
            setText(parts.meta,"Перезапуски: "+(info.restarts??"—")+" · Автозапуск: "+({enabled:"включён",disabled:"отключён"}[info.enabled]||"нет данных"));
            setText(parts.auto,info.enabled==="enabled"?"Отключить автозапуск":info.enabled==="disabled"?"Включить автозапуск":"Автозапуск");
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
    const label={start:"Запустить",stop:"Остановить",enable:"Включить автозапуск",disable:"Отключить автозапуск"}[action];
    const media=target==="relay"?"Видео RTMP":"JPEG";
    const auto=action==="enable"||action==="disable";
    const snapshot=()=>JSON.stringify(remoteRows.filter(i=>slots.includes(i.camera)).map(i=>[i.camera,...(auto?[i[target]?.enabled]:[])]));
    const original=snapshot();
    if(!await confirmOperation(label+" — "+media+"?",slots.map(i=>names[i-1]).join("\n"),label,action==="stop"||action==="disable"))return;
    if(role!=="admin"||remoteBusy||busy||!remoteAvailable||$("remoteSection").hidden||snapshot()!==original){
        $("remoteMessage").textContent="Состояние изменилось. Проверьте службы и повторите команду.";return;
    }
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
window.addEventListener("hashchange",()=>{if(pendingConfirmation?.open)pendingConfirmation.close("cancel");updateView();remoteRefresh()});
refresh();setInterval(refresh,4000);setInterval(remoteRefresh,4000);
