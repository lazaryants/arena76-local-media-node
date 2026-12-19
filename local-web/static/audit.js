"use strict";
const $=id=>document.getElementById(id);
const actions={
    login:["Вход","auth"],logout:["Выход","auth"],users_update:["Изменение пользователя","users"],
    save:["Сохранение ссылки","profiles"],profile_add:["Добавление получателя","profiles"],
    profile_edit:["Изменение получателя","profiles"],profile_select:["Выбор получателя","profiles"],
    profile_delete:["Удаление получателя","profiles"],start:["Запуск трансляции","streams"],stop:["Остановка трансляции","streams"],
    remote_action:["Передача на VPS","remote"],encoding_save:["Сохранение битрейта","encoding"],encoding_apply:["Применение битрейта","encoding"]
};
const results={accepted:"Принято",rejected:"Отклонено",unknown:"Не подтверждено"};
let events=[],loaded=false;
function roleLabel(scope){
    return {admin:"Администратор",volleyball:"Волейбол",curling:"Керлинг",viewer:"Наблюдатель"}[scope]||scope;
}
function details(e){
    const parts=[];
    if(Array.isArray(e.slots))parts.push(e.slots.map(i=>i<=6?"Волейбол "+i:"Керлинг "+(i-6)).join(", "));
    if(e.target&&e.command)parts.push((e.target==="relay"?"Видео RTMP":e.target==="jpeg"?"JPEG":e.target)+" / "+({start:"запуск",stop:"остановка",enable:"включение автозапуска",disable:"отключение автозапуска"}[e.command]||e.command));
    if(Number.isInteger(e.bitrate))parts.push((e.bitrate/1000).toFixed(1)+" Мбит/с");
    if(e.audio_mode)parts.push("Звук: "+({auto:"авто",source:"с камеры",silent:"тишина",none:"без аудиодорожки"}[e.audio_mode]||e.audio_mode));
    if(e.target_scope)parts.push(roleLabel(e.target_scope),[e.login_changed?"логин":"",e.password_changed?"пароль":""].filter(Boolean).join(", "));
    return parts.filter(Boolean).join(" · ")||"—";
}
function render(){
    if(!loaded)return;
    const filter=$("actor").value.trim().toLowerCase(),category=$("category").value;
    const rows=events.filter(e=>actions[e.action]&&(!filter||(e.actor+" "+e.scope+" "+roleLabel(e.scope)).toLowerCase().includes(filter))&&(category==="all"||actions[e.action][1]===category));
    const fragment=document.createDocumentFragment();
    for(const e of rows){
        const tr=document.createElement("tr");
        for(const [i,value] of [new Date(e.time*1000).toLocaleString("ru-RU"),e.actor+" / "+roleLabel(e.scope),actions[e.action][0],details(e),results[e.status]||"—"].entries()){
            const td=document.createElement("td");td.textContent=value;
            if(i===4)td.className="audit-"+e.status;
            tr.append(td);
        }
        fragment.append(tr);
    }
    $("events").replaceChildren(fragment);
    $("status").textContent="События: "+rows.length+" из "+events.length+(!events.length?". Новые события появятся после действий пользователей.":"");
}
async function refresh(){
    $("refresh").disabled=true;$("status").textContent="Загрузка…";
    try{
        const r=await window.arenaApi("/api/audit",{cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();
        if(!r.ok||!d.ok||!Array.isArray(d.events))throw Error();
        events=d.events;loaded=true;render();
    }catch(_){loaded=false;$("status").textContent="Журнал недоступен. Попробуйте обновить."; $("events").replaceChildren();}
    finally{$("refresh").disabled=false}
}
$("actor").oninput=render;$("category").onchange=render;$("refresh").onclick=refresh;
window.arenaSession.then(a=>{if(a.scope==="admin")refresh();else location.replace("/monitoring")}).catch(()=>{$("status").textContent="Сессия недоступна."});
