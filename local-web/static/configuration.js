"use strict";
const $=id=>document.getElementById(id);
let busy=false,items=[],ready=false;
const names=["Волейбол 1","Волейбол 2","Волейбол 3","Волейбол 4","Волейбол 5","Волейбол 6","Керлинг 1","Керлинг 2"];
const nodes=new Map();
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function rates(select){
    for(let i=2500;i<=8000;i+=500){const o=el("option",(i/1000).toFixed(1)+" Мбит/с");o.value=String(i);select.append(o)}
    select.value="4500";
}
rates($("groupRate"));
function message(text,error=false){$("encodingMessage").textContent=text;$("encodingMessage").classList.toggle("encoding-error",error)}
function controls(){
    $("groupSave").disabled=busy||!ready;
    $("encodingRefresh").disabled=busy;
    $("group").disabled=busy||!ready;$("groupRate").disabled=busy||!ready;
    for(const i of items){
        const n=nodes.get(i.camera);
        n.rate.disabled=busy||!ready;n.save.disabled=busy||!ready;
        n.apply.disabled=busy||!ready||i.can_apply!==true;
    }
}
function render(data){
    items=data;
    for(const i of items){
        let n=nodes.get(i.camera);
        if(!n){
            const card=el("section",undefined,"user-panel"),title=el("h2",names[i.camera-1]),status=el("small"),applied=el("small");
            const label=el("label","Сохранённый битрейт"),rate=el("select",undefined,"form-control");rates(rate);label.append(rate);
            const save=el("button","Сохранить"),apply=el("button","Применить","apply"),actions=el("div",undefined,"encoding-actions");
            save.type=apply.type="button";
            save.onclick=()=>mutate({op:"encoding_save",slots:[i.camera],bitrate:Number(rate.value)});
            apply.onclick=()=>{if(confirm("Перезапустить энкодер "+names[i.camera-1]+"? Его H.264 и ретрансляции временно прервутся."))mutate({op:"encoding_apply",slot:i.camera,confirm:true})};
            actions.append(save,apply);card.append(title,status,applied,label,actions);$("encodingCards").append(card);
            n={rate,status,applied,save,apply};nodes.set(i.camera,n);
        }
        n.rate.value=String(i.bitrate);
        const state=i.state==="active"&&i.substate==="running"?"работает":({inactive:"остановлен",failed:"ошибка",activating:"запуск",deactivating:"остановка"}[i.state]||"статус не подтверждён");
        n.status.textContent="Энкодер: "+state+(i.state==="active"&&i.substate==="running"&&i.can_apply===false?" · ожидает завершения задания":"");
        n.applied.textContent=i.applied==null?"Активный битрейт: не подтверждён журналом":"Битрейт при запуске: "+(i.applied/1000).toFixed(1)+" Мбит/с"+(i.applied!==i.bitrate?" · ожидает применения":"");
        n.applied.className=i.applied===i.bitrate?"encoding-applied":"encoding-pending";
    }
    const total=items.reduce((sum,i)=>sum+i.bitrate,0)/1000;
    $("encodingTotal").textContent="Все 8 камер: "+total.toFixed(1)+" Мбит/с · два получателя на камеру: "+(2*total).toFixed(1)+" Мбит/с.";
    controls();
}
async function load(){
    ready=false;controls();
    const r=await window.arenaApi("/api/encoding",{cache:"no-store",signal:AbortSignal.timeout(16000)});
    const d=await r.json();if(!r.ok||!d.ok||!Array.isArray(d.items))throw Error("HTTP "+r.status);
    ready=true;render(d.items);
}
async function refresh(){
    if(busy)return;busy=true;controls();
    try{await load();message("Настройки получены.")}catch(_){message("Не удалось получить состояние. Обновите страницу.",true)}
    finally{busy=false;controls()}
}
async function mutate(payload){
    if(busy||!ready)return;busy=true;controls();
    try{
        const r=await window.arenaApi("/api/encoding",{method:"POST",headers:{"Content-Type":"application/json","X-Arena-Action":"1"},body:JSON.stringify(payload),cache:"no-store",signal:AbortSignal.timeout(16000)});
        const d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||"HTTP "+r.status);
        await load();
        message(payload.op==="encoding_save"?"Сохранено. Потоки не перезапущены.":"Перезапуск запрошен. Через несколько секунд обновите состояние.");
    }catch(e){message("Результат не подтверждён: "+e.message+". Проверьте состояние перед повтором.",true)}
    finally{busy=false;controls()}
}
$("groupSave").onclick=()=>{const g=$("group").value;mutate({op:"encoding_save",slots:g==="all"?[1,2,3,4,5,6,7,8]:g==="volleyball"?[1,2,3,4,5,6]:[7,8],bitrate:Number($("groupRate").value)})};
$("encodingRefresh").onclick=refresh;
window.arenaSession.then(a=>{if(a.scope==="admin")refresh();else location.replace("/monitoring")}).catch(()=>message("Сессия недоступна.",true));
