"use strict";
const byId = id => document.getElementById(id);
const destinationRoot = byId("destinations");
const authForm = byId("authForm");
let token = "", control = false, polling = false, pending = false, generation = 0, latest = null;
function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
}
function message(text, error = false) {
    byId("actionMessage").textContent = text;
    byId("actionMessage").classList.toggle("error", error);
}
function lock() {
    token = "";
    byId("controlToken").value = "";
    byId("lockControl").disabled = true;
    if (latest) render(latest);
    closeEditor();
    byId("customList").replaceChildren();
    byId("customPanel").hidden=true;
}
function accessInfo() {
    byId("accessMode").textContent = control ? "SSH control · 0.5.2" : "Read-only · 0.5.2";
    byId("accessInfo").textContent = control
        ? (token ? "Control unlocked. Token is kept only in this tab's memory." : "Enter the server-generated control token to unlock external service controls.")
        : "LAN status only. Connect an SSH tunnel to 127.0.0.1:8089 on the server and open http://127.0.0.1:8089/ locally.";
    authForm.hidden = !control;
    if (control) byId("monitorLink").href = "http://studio.arena76.top/";
}
function stateText(info) {
    if (!info || !info.state || info.state === "unknown") return "Unknown";
    if (info.state === "active" && info.substate === "running") return "Running";
    if (info.state === "inactive") return "Stopped";
    return info.state + (info.substate && info.substate !== "unknown" ? " / " + info.substate : "");
}
function statusPill(info) {
    return element("span", stateText(info), "status " + (info?.state === "active" && info.substate === "running" ? "online" : info?.state === "failed" ? "offline" : "stale"));
}
function cell(row, text) {
    const td = element("td", text); row.append(td); return td;
}
function button(label, callback, disabled) {
    const b = element("button", label, "restream-button");
    b.type = "button";
    b.disabled = disabled;
    b.addEventListener("click", callback);
    return b;
}
function allowed() { return control && !!token && !pending && !!latest; }
function running(info) { return info?.state === "active" && info.substate === "running"; }
function renderService(td, dest, camera, target, info) {
    td.append(statusPill(info), element("span", "Restarts: " + (info?.restarts ?? "—"), "sub"));
    const actions = element("div", undefined, "restream-actions");
    const state = info?.state;
    const action = ["active","activating","reloading"].includes(state) ? "stop" : "start";
    actions.append(button(action === "stop" ? "Stop" : "Start",
        () => perform(dest, camera.id, target, action, camera.name),
        !allowed() || !["active","activating","reloading","inactive","failed"].includes(state)));
    td.append(actions);
}
function renderAutostart(td, dest, camera, target, info) {
    const state = info?.enabled ?? "unknown";
    const label = element("label", undefined, "restream-auto");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = state === "enabled";
    checkbox.disabled = !allowed() || !["enabled","disabled"].includes(state);
    checkbox.addEventListener("change", () => {
        const action = checkbox.checked ? "enable" : "disable";
        checkbox.checked = state === "enabled";
        perform(dest, camera.id, target, action, camera.name);
    });
    label.append(checkbox, element("span", state));
    td.append(label);
}
function render(data) {
    const fragment = document.createDocumentFragment();
    for (const dest of data.destinations || []) {
        const cameras = dest.cameras || [];
        const section = element("section", undefined, "restream-panel");
        section.append(element("h2", dest.name), element("p", dest.host + " · " + dest.protocol + " · H.264 + AAC · preconfigured destination"));
        const summary = element("div", undefined, "restream-summary");
        const relayCount = cameras.filter(c => running(c.relay)).length;
        for (const [label,value] of [
            ["Local H.264 ready", cameras.filter(c => c.local_ready === true).length + " / " + cameras.length],
            ["Running relays", relayCount + " / " + cameras.length],
            ["Running JPEG uploaders", cameras.filter(c => running(c.uploader)).length + " / " + cameras.length],
            ["Nominal video rate", (relayCount * 4.5).toFixed(1) + " Mbps"]]) {
            const item = element("div", label); item.append(element("strong",value)); summary.append(item);
        }
        section.append(summary);
        const groups = element("div", undefined, "restream-group-bar");
        for (const [target,label] of [["relay","Video relays"],["jpeg","JPEG uploaders"]]) {
            const group = element("div", undefined, "restream-actions");
            group.append(element("strong",label),
                button("Start all", () => perform(dest,"all",target,"start","all 8 cameras"), !allowed()),
                button("Stop all", () => perform(dest,"all",target,"stop","all 8 cameras"), !allowed()));
            groups.append(group);
        }
        section.append(groups);
        const wrap = element("div", undefined, "restream-table-wrap");
        const table = element("table", undefined, "restream-table");
        const head = table.createTHead().insertRow();
        for (const label of ["Camera","Local H.264","VPS relay","Relay autostart","JPEG uploader","JPEG autostart"]) head.append(element("th",label));
        const body = table.createTBody();
        for (const camera of cameras) {
            const row = body.insertRow();
            cell(row,camera.name);
            cell(row,camera.local_ready === true ? "Ready" : camera.local_ready === false ? "Not ready" : "Unknown");
            renderService(cell(row),dest,camera,"relay",camera.relay);
            renderAutostart(cell(row),dest,camera,"relay",camera.relay);
            renderService(cell(row),dest,camera,"jpeg",camera.uploader);
            renderAutostart(cell(row),dest,camera,"jpeg",camera.uploader);
        }
        wrap.append(table); section.append(wrap); fragment.append(section);
    }
    destinationRoot.replaceChildren(fragment);
}
async function refresh() {
    if (polling || pending) return;
    polling = true;
    const epoch = generation;
    try {
        const response = await fetch("/api/restreams",{cache:"no-store",signal:AbortSignal.timeout(7000)});
        if (!response.ok) throw Error("Unavailable");
        const data = await response.json();
        if (epoch !== generation) return;
        control = data.control === true;
        if (!control) token = "";
        latest = data; accessInfo(); render(data);
        byId("statusLine").textContent = "Local status updated · remote delivery not verified";
    } catch (_) {
        if (epoch !== generation) return;
        latest = null;
        destinationRoot.replaceChildren(element("section","Status unavailable — actions disabled","restream-panel"));
        byId("statusLine").textContent = "Local status unavailable";
    } finally { polling = false; }
}
async function perform(dest,camera,target,action,label) {
    if (!allowed()) return;
    const service = target === "relay" ? "video relay" : "JPEG uploader";
    const note = ["enable","disable"].includes(action)
        ? "Only autostart changes; current process state stays unchanged."
        : "Autostart and local video stay unchanged.";
    if (!window.confirm(action.toUpperCase() + " " + service + " for " + label + "? " + note)) return;
    pending = true; generation++; render(latest);
    message("Submitting " + action + " for " + label + "…");
    try {
        const response = await fetch("/api/relay/action",{
            method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer " + token},
            body:JSON.stringify({destination:dest.id,camera,target,action}),
            cache:"no-store",signal:AbortSignal.timeout(12000)
        });
        if (response.status === 401) { lock(); message("Invalid control token. Unlock again.",true); }
        else if (response.ok) message("Request accepted. Check observed service state or autostart below.");
        else message("Request not confirmed (HTTP " + response.status + "). Check state before retrying.",true);
    } catch (_) { message("Request outcome unknown. Check state before retrying.",true); }
    finally {
        pending = false; latest = null;
        destinationRoot.replaceChildren(element("section","Refreshing status…","restream-panel"));
        refresh();
    }
}
authForm.addEventListener("submit",async event => {
    event.preventDefault();
    if (!control || pending) return;
    const value = byId("controlToken").value.trim();
    if (!value) return;
    pending = true; generation++; lock();
    byId("unlockControl").disabled = true;
    try {
        const response = await fetch("/api/control/unlock",{
            method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer " + value},
            body:"{}",cache:"no-store",signal:AbortSignal.timeout(8000)
        });
        if (!response.ok) throw Error("Token not verified");
        token = value; byId("lockControl").disabled = false;
        message("Control unlocked.");
    } catch (_) { message("Token rejected or control unavailable.",true); }
    finally {
        pending = false; byId("unlockControl").disabled = false;
        accessInfo(); if (latest) render(latest); refresh();
    }
});
byId("lockControl").addEventListener("click", () => { lock(); accessInfo(); message("Control locked."); });
const cameraNames=["Volleyball 1","Volleyball 2","Volleyball 3","Volleyball 4","Volleyball 5","Volleyball 6","Curling 1","Curling 2"];
const editor=byId("destinationForm");
let editSlot=null, customBusy=false, customPolling=false, customEpoch=0;
for (const [i,name] of cameraNames.entries()) {
    const option=element("option",name); option.value=String(i+1);
    byId("destinationCamera").append(option);
}
function closeEditor() {
    editor.hidden=true; editor.reset(); editSlot=null;
    byId("destinationURL").value="";
}
function syncURLMode() {
    const replace=editSlot===null||byId("replaceDestinationURL").checked;
    const url=byId("destinationURL");
    byId("destinationURLMode").hidden=editSlot===null;
    byId("destinationURLField").hidden=!replace;
    url.disabled=!replace;
    url.required=replace;
    if (!replace) url.value="";
    byId("destinationHint").textContent=replace
        ? "Enter the full publish URL including the stream key. The saved URL will not be displayed again."
        : "The existing URL and stream key are saved securely and will remain unchanged.";
}
byId("keepDestinationURL").addEventListener("change",syncURLMode);
byId("replaceDestinationURL").addEventListener("change",syncURLMode);
function openEditor(item=null) {
    if (!allowed() || customBusy) return;
    editSlot=item?.slot ?? null;
    byId("destinationFormTitle").textContent=item?"Edit destination":"Add destination";
    byId("destinationName").value=item?.name ?? "";
    byId("destinationCamera").value=String(item?.camera ?? 1);
    byId("destinationURL").value="";
    byId("keepDestinationURL").checked=!!item;
    byId("replaceDestinationURL").checked=!item;
    syncURLMode();
    editor.hidden=false; byId("destinationName").focus();
}
function renderCustom(items) {
    const root=byId("customList");
    root.replaceChildren();
    if (!items.length) { root.append(element("p","No additional destinations.")); return; }
    const table=element("table",undefined,"restream-table");
    const head=table.createTHead().insertRow();
    for (const label of ["Destination","Camera","Status / outgoing RTMP","Autostart","Actions"]) head.append(element("th",label));
    const body=table.createTBody();
    for (const item of items) {
        const row=body.insertRow();
        cell(row,item.name).append(element("span",item.protocol+" · "+item.host+(item.port?":"+item.port:""),"sub"));
        cell(row,cameraNames[item.camera-1]);
        cell(row).append(statusPill(item),element("span",Number.isFinite(item.bitrate)?item.bitrate.toFixed(2)+" Mbps sent":"Rate unavailable","sub"),element("span","Restarts: "+(item.restarts??"—"),"sub"));
        const auto=cell(row);
        auto.append(button(item.enabled==="enabled"?"Enabled — disable":"Disabled — enable",
            ()=>customAction({op:"action",slot:item.slot,action:item.enabled==="enabled"?"disable":"enable"}),
            !allowed()||customBusy||!["enabled","disabled"].includes(item.enabled)));
        const actions=cell(row);
        const start=["inactive","failed"].includes(item.state);
        actions.append(button(start?"Start":"Stop",()=>customAction({op:"action",slot:item.slot,action:start?"start":"stop"}),!allowed()||customBusy||!["inactive","failed","active","activating","reloading"].includes(item.state)),
            button("Edit",()=>openEditor(item),!allowed()||customBusy||!item.editable),
            button("Delete",()=>customAction({op:"delete",slot:item.slot}),!allowed()||customBusy||!item.editable||item.enabled!=="disabled"));
    }
    const wrap=element("div",undefined,"restream-table-wrap"); wrap.append(table); root.append(wrap);
}
async function refreshCustom() {
    byId("customPanel").hidden=!control||!token;
    byId("addDestination").disabled=!allowed()||customBusy;
    if (!control||!token||customBusy||customPolling||pending) return;
    customPolling=true;
    const epoch=customEpoch, auth=token;
    try {
        const r=await fetch("/api/destinations",{headers:{"Authorization":"Bearer "+auth},cache:"no-store",signal:AbortSignal.timeout(15000)});
        if (epoch!==customEpoch||token!==auth) return;
        if (r.status===401) { lock(); accessInfo(); return; }
        const d=await r.json();
        if (!r.ok||!d.ok) throw Error("Unavailable");
        renderCustom(d.items);
    } catch (_) {
        if (epoch===customEpoch&&token===auth) byId("customList").replaceChildren(element("p","Destination status unavailable."));
    } finally { customPolling=false; }
}
async function customAction(payload,confirmAction=true) {
    if (!allowed()||customBusy) return;
    if (confirmAction&&!window.confirm("Apply "+(payload.action||payload.op)+" to this destination?")) return;
    customBusy=true; customEpoch++;
    byId("addDestination").disabled=true;
    byId("customList").replaceChildren(element("p","Updating destination…"));
    const auth=token;
    try {
        const r=await fetch("/api/destinations",{method:"POST",headers:{"Authorization":"Bearer "+auth,"Content-Type":"application/json"},body:JSON.stringify(payload),cache:"no-store",signal:AbortSignal.timeout(16000)});
        if (token!==auth) return;
        if (r.status===401) { lock(); accessInfo(); message("Invalid token",true); return; }
        const d=await r.json();
        if (!r.ok||!d.ok) { message(d.error||"Request not confirmed",true); return; }
        closeEditor(); message("Destination request accepted. Check actual status.");
    } catch (_) { message("Request outcome unknown. Check status before retrying.",true); }
    finally {
        customBusy=false; refreshCustom();
    }
}
editor.addEventListener("submit",event=>{
    event.preventDefault();
    if (!allowed()||customBusy) return;
    const replace=editSlot===null||byId("replaceDestinationURL").checked;
    const url=replace?byId("destinationURL").value.trim():"";
    if (replace&&!url) { message("Enter the new full publish URL and key.",true); return; }
    const config={name:byId("destinationName").value,camera:Number(byId("destinationCamera").value),url};
    byId("destinationURL").value="";
    customAction(editSlot===null?{op:"create",config}:{op:"edit",slot:editSlot,config},false);
});
byId("addDestination").addEventListener("click",()=>openEditor());
byId("cancelDestination").addEventListener("click",closeEditor);
refresh();
setInterval(refresh,3000);
setInterval(refreshCustom,3000);
