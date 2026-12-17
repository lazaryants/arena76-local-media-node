"use strict";
const byId = id => document.getElementById(id);
const destinationRoot = byId("destinations");
const authForm = byId("authForm");
let token = "";
let control = false;
let polling = false;
let pending = false;
let generation = 0;
let latest = null;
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
    byId("accessMode").textContent = control ? "SSH control · 0.5.0" : "Read-only · 0.5.0";
    byId("accessInfo").textContent = control
        ? "Enter the server-generated control token. It stays in this tab's memory until locked or reloaded."
        : "LAN status only. To change relays, connect an SSH tunnel to 127.0.0.1:8089 on the server and open http://127.0.0.1:8089/ locally.";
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
    const state = info?.state;
    return element("span", stateText(info), "status " + (state === "active" && info.substate === "running" ? "online" : state === "failed" ? "offline" : "stale"));
}
function cell(row, text) {
    const td = element("td", text);
    row.append(td);
    return td;
}
function render(data) {
    const fragment = document.createDocumentFragment();
    for (const dest of data.destinations || []) {
        const cameras = dest.cameras || [];
        const section = element("section", undefined, "restream-panel");
        section.append(element("h2", dest.name), element("p", dest.host + " · " + dest.protocol + " · H.264 + AAC · preconfigured destination"));
        const summary = element("div", undefined, "restream-summary");
        const running = cameras.filter(c => c.relay?.state === "active" && c.relay?.substate === "running").length;
        for (const [label,value] of [["Local H.264 ready", cameras.filter(c => c.local_ready === true).length + " / " + cameras.length],
            ["Running relay processes", running + " / " + cameras.length],
            ["Nominal video rate (running relays)", (running * 4.5).toFixed(1) + " Mbps"]]) {
            const item = element("div", label);
            item.append(element("strong", value));
            summary.append(item);
        }
        section.append(summary);
        const wrap = element("div", undefined, "restream-table-wrap");
        const table = element("table", undefined, "restream-table");
        const head = table.createTHead().insertRow();
        for (const label of ["Camera", "Local H.264", "VPS relay", "Autostart", "JPEG uploader", "Action"]) head.append(element("th", label));
        const body = table.createTBody();
        for (const camera of cameras) {
            const row = body.insertRow();
            cell(row, camera.name);
            cell(row, camera.local_ready === true ? "Ready" : camera.local_ready === false ? "Not ready" : "Unknown");
            const relay = cell(row);
            relay.append(statusPill(camera.relay), element("span", "Restarts: " + (camera.relay?.restarts ?? "—"), "sub"));
            cell(row, camera.relay?.enabled ?? "unknown");
            cell(row).append(statusPill(camera.uploader));
            const actionCell = cell(row);
            const state = camera.relay?.state;
            const action = ["active", "activating", "reloading"].includes(state) ? "stop" : "start";
            const button = element("button", action === "stop" ? "Stop" : "Start", "restream-button");
            button.type = "button";
            button.disabled = !control || !token || pending || !["active","activating","reloading","inactive","failed"].includes(state);
            button.addEventListener("click", () => perform(dest, camera, action));
            actionCell.append(button);
        }
        wrap.append(table); section.append(wrap);
        fragment.append(section);
    }
    destinationRoot.replaceChildren(fragment);
}
async function refresh() {
    if (polling || pending) return;
    polling = true;
    const epoch = generation;
    try {
        const response = await fetch("/api/restreams", {cache:"no-store", signal:AbortSignal.timeout(7000)});
        if (!response.ok) throw Error("Unavailable");
        const data = await response.json();
        if (epoch !== generation) return;
        control = data.control === true;
        latest = data;
        accessInfo();
        render(data);
        byId("statusLine").textContent = "Local status updated · remote delivery not verified";
    } catch (_) {
        if (epoch !== generation) return;
        latest = null;
        destinationRoot.replaceChildren(element("section", "Status unavailable — actions disabled", "restream-panel"));
        byId("statusLine").textContent = "Local status unavailable";
    } finally { polling = false; }
}
async function perform(dest, camera, action) {
    if (!control || !token || pending || !latest) return;
    if (!window.confirm((action === "stop" ? "Stop" : "Start") + " VPS relay for " + camera.name + "? Local video and autostart remain unchanged.")) return;
    pending = true;
    generation++;
    render(latest);
    message("Submitting " + action + " for " + camera.name + "…");
    try {
        const response = await fetch("/api/relay/action", {
            method:"POST", headers:{"Content-Type":"application/json","Authorization":"Bearer " + token},
            body:JSON.stringify({destination:dest.id,camera:camera.id,action}),
            cache:"no-store", signal:AbortSignal.timeout(10000)
        });
        if (response.status === 401) { lock(); message("Invalid control token. Unlock again.", true); }
        else if (response.ok) message("Request accepted by systemd. Check the observed process state below.");
        else message("Request rejected or not confirmed (HTTP " + response.status + "). Check status before retrying.", true);
    } catch (_) { message("Request outcome unknown. Check status before retrying.", true); }
    finally {
        pending = false;
        latest = null;
        destinationRoot.replaceChildren(element("section","Refreshing status…","restream-panel"));
        refresh();
    }
}
authForm.addEventListener("submit", event => {
    event.preventDefault();
    if (!control) return;
    const value = byId("controlToken").value.trim();
    if (!value) return;
    token = value;
    byId("controlToken").value = "";
    byId("lockControl").disabled = false;
    message("Token loaded for this tab; verified on the first action.");
    if (latest) render(latest);
});
byId("lockControl").addEventListener("click", () => { lock(); message("Control locked."); });
refresh();
setInterval(refresh, 3000);
