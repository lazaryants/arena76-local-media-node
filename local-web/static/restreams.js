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
}
function accessInfo() {
    byId("accessMode").textContent = control ? "SSH control · 0.5.1" : "Read-only · 0.5.1";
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
refresh();
setInterval(refresh,3000);
