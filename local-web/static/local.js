"use strict";
const grid = document.getElementById("streamsGrid");
const node = document.getElementById("nodeState");
const cards = new Map();
let busy = false;
let previous = null;
let sample = null;
const playback = new Map();
const unknown = '—';
function rate(current, old, seconds) {
    return Number.isFinite(current) && Number.isFinite(old) && current >= old && seconds > 0 && seconds <= 30
        ? ((current - old) * 8 / seconds / 1e6).toFixed(2) + ' Mbps' : unknown;
}
function showHost(host, old, seconds) {
    host = host || {};
    const fmt = (v, suffix) => Number.isFinite(v) ? v.toFixed(0) + suffix : unknown;
    const ram = Number.isFinite(host.ram_total) && Number.isFinite(host.ram_available)
        ? ((host.ram_total-host.ram_available)/2**30).toFixed(1) + ' / ' + (host.ram_total/2**30).toFixed(1) + ' GiB' : unknown;
    const gpu = host.gpu || {};
    const net = host.network || {};
    const oldnet = old?.network || {};
    const values = {
        hostLoad: Array.isArray(host.load) ? host.load.map(n=>n.toFixed(2)).join(' / ') + ' · ' + (host.cpu_threads || unknown) + ' threads' : unknown,
        hostRam: ram,
        hostGpu: fmt(gpu.gpu, '%') + ' · ' + fmt(gpu.temperature, ' °C'),
        hostVideo: 'ENC ' + fmt(gpu.encoder, '%') + ' / DEC ' + fmt(gpu.decoder, '%'),
        hostVram: Number.isFinite(gpu.memory_used) && Number.isFinite(gpu.memory_total) ? gpu.memory_used + ' / ' + gpu.memory_total + ' MiB' : unknown,
        hostNet: (net.interface || 'LAN') + ' · RX ' + rate(net.rx_bytes, oldnet.rx_bytes, seconds) + ' / TX ' + rate(net.tx_bytes, oldnet.tx_bytes, seconds)
    };
    Object.entries(values).forEach(([id,value])=>document.getElementById(id).textContent=value);
}


function cardFor(camera) {
    if (cards.has(camera.id)) return cards.get(camera.id);
    if (!cards.size) grid.replaceChildren();
    const card = document.createElement("article");
    card.className = "stream-card";
    card.innerHTML = '<div class="stream-card-header"><div class="stream-title"><span class="stream-emoji"></span><span class="stream-name"></span></div><span class="status stale">Unknown</span></div><div class="video-container"><img alt="" style="width:100%;height:100%;object-fit:contain"><span class="preview-message" style="position:absolute;inset:0;display:grid;place-items:center;color:#fff;text-align:center;padding:12px">Preview unavailable</span></div><div class="stream-details"><div class="detail-panel"><div class="panel-title">Local input</div><div class="tech-row"><span class="tech-label">MediaMTX path</span><span class="tech-value path"></span></div><div class="tech-row"><span class="tech-label">Source</span><span class="tech-value source"></span></div></div><div class="detail-panel"><div class="panel-title">Encoder / preview</div><div class="tech-row"><span class="tech-label">Worker</span><span class="tech-value worker"></span></div><div class="tech-row"><span class="tech-label">JPEG age</span><span class="tech-value age"></span></div><div class="tech-row"><span class="tech-label">VPS delivery</span><span class="tech-value">Not measured</span></div></div></div>';
    const inputPanel = card.querySelector(".detail-panel");
    const workerPanel = card.querySelectorAll(".detail-panel")[1];
    function detail(panel, label, cls) {
        const row = document.createElement("div");
        row.className = "tech-row";
        const key = document.createElement("span");
        key.className = "tech-label";
        key.textContent = label;
        const value = document.createElement("span");
        value.className = "tech-value " + cls;
        value.textContent = unknown;
        row.append(key, value);
        panel.append(row);
    }
    detail(inputPanel, "Codecs", "codecs");
    detail(inputPanel, "Resolution", "resolution");
    detail(inputPanel, "Input rate", "input-rate");
    detail(workerPanel, "Restarts", "restarts");
    const container = card.querySelector(".video-container");
    const toolbar = document.createElement("div");
    toolbar.className = "local-playback-controls";
    const mode = document.createElement("button");
    mode.type = "button";
    mode.textContent = "Live";
    mode.setAttribute("aria-pressed", "false");
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = "Reconnect";
    retry.hidden = true;
    const note = document.createElement("span");
    note.textContent = "JPEG preview";
    toolbar.append(mode, retry, note);
    container.after(toolbar);
    let frame = null;
    let retryTimer = null;
    // Only the eight known MediaMTX paths can be requested.
    const path = camera.id <= 6 ? "volleyball" + camera.id : "curling" + (camera.id - 6);
    function stopLive() {
        clearTimeout(retryTimer);
        retryTimer = null;
        if (frame) { frame.remove(); frame = null; }
    }
    function startLive() {
        stopLive();
        const player = document.createElement("iframe");
        player.className = "local-hls-player";
        player.title = camera.name + " live HLS";
        player.allow = "autoplay; fullscreen; picture-in-picture";
        player.allowFullscreen = true;
        player.setAttribute("scrolling", "no");
        frame = player;
        player.addEventListener("load", () => {
            if (frame !== player) return;
            // Retry an upstream error page, not a working MediaMTX player.
            // The built-in player handles stream reconnection itself.
            try {
                if (!player.contentDocument?.querySelector("video")) {
                    note.textContent = "Player unavailable — retrying";
                    retryTimer = setTimeout(() => { if (frame === player) startLive(); }, 5000);
                } else {
                    note.textContent = "HLS · use player controls for sound";
                }
            } catch (_) { note.textContent = "HLS · use player controls for sound"; }
        });
        player.src = "/" + path + "/?controls=true&muted=true&autoplay=true&playsInline=true";
        note.textContent = "Opening HLS…";
        container.append(player);
    }
    function setLive(live) {
        if (live === card.classList.contains("local-live")) return;
        card.classList.toggle("local-live", live);
        mode.textContent = live ? "Preview" : "Live";
        mode.setAttribute("aria-pressed", String(live));
        retry.hidden = !live;
        if (live) {
            const img = card.querySelector("img");
            img.onload = img.onerror = null;
            img.removeAttribute("src");
            startLive();
        } else {
            stopLive();
            note.textContent = "JPEG preview";
            refresh();
        }
    }
    playback.set(camera.id, setLive);
    mode.addEventListener("click", () => setLive(!card.classList.contains("local-live")));
    retry.addEventListener("click", () => {
        if (card.classList.contains("local-live")) startLive();
    });
    card.querySelector(".stream-emoji").textContent = camera.id <= 6 ? "🏐" : "🥌";
    card.querySelector(".stream-name").textContent = camera.name;
    card.querySelector(".path").textContent = camera.path;
    grid.append(card);
    cards.set(camera.id, card);
    return card;
}

function refreshCamera(camera) {
    const card = cardFor(camera);
    const status = card.querySelector(".status");
    const fresh = camera.preview_age !== null && camera.preview_age <= 10;
    const healthy = camera.source_ready === true;
    const offline = camera.source_ready === false;
    status.className = "status " + (healthy ? "online" : offline ? "offline" : "stale");
    status.textContent = healthy ? "Source ready" : offline ? "Source offline" : "Unknown";
    card.querySelector(".source").textContent = camera.source_ready === null ? "Unknown" : camera.source_ready ? "Ready" : "Not ready";
    card.querySelector(".worker").textContent = camera.worker + (camera.worker_substate ? " / " + camera.worker_substate : "");
    card.querySelector(".restarts").textContent = camera.restarts ?? unknown;
    card.querySelector(".codecs").textContent = camera.tracks?.join(" + ") || unknown;
    card.querySelector(".resolution").textContent = camera.resolution?.join(" × ") || unknown;
    const old = previous?.cameras?.find(c => c.id === camera.id);
    const seconds = sample?.sample_time - previous?.sample_time;
    card.querySelector(".input-rate").textContent = camera.source_ready && old?.source_ready && camera.ready_time === old.ready_time
        ? rate(camera.inbound_bytes, old.inbound_bytes, seconds) : unknown;
    card.querySelector(".age").textContent = camera.preview_age === null ? "Unavailable" : camera.preview_age + " s";
    if (card.classList.contains("local-live")) return;
    const img = card.querySelector("img");
    const message = card.querySelector(".preview-message");
    if (camera.preview_age !== null) {
        img.onload = () => { img.style.visibility = "visible"; message.style.display = fresh ? "none" : "grid"; message.textContent = "Stale preview"; };
        img.onerror = () => { img.style.visibility = "hidden"; message.style.display = "grid"; message.textContent = "Preview unavailable"; };
        img.src = "/preview/" + camera.id + ".jpg?t=" + Date.now();
    } else {
        img.onload = img.onerror = null;
        img.removeAttribute("src");
        img.style.visibility = "hidden";
        message.style.display = "grid";
        message.textContent = "Preview unavailable";
    }
}

async function refresh() {
    if (busy) return;
    busy = true;
    try {
        const response = await fetch("/api/status", {cache: "no-store", signal: AbortSignal.timeout(8000)});
        if (!response.ok) throw Error("Status unavailable");
        const data = await response.json();
        node.textContent = "MediaMTX: " + data.mediamtx + " · API: " + (data.api_available ? "available" : "unavailable") + " · VPS delivery not verified";
        sample = data;
        showHost(data.host, previous?.host, data.sample_time - previous?.sample_time);
        data.cameras.forEach(refreshCamera);
        previous = data;
        document.getElementById("allLive").disabled = false;
        document.getElementById("allPreview").disabled = false;
    } catch (error) {
        node.textContent = "Local status unavailable — last values are not current";
        showHost(null, null, 0);
        previous = null;
        sample = null;
        for (const card of cards.values()) {
            const status = card.querySelector(".status");
            status.className = "status stale";
            status.textContent = "Unknown";
            for (const cls of [".source",".worker",".age",".restarts",".codecs",".resolution",".input-rate"]) card.querySelector(cls).textContent = unknown;
        }
    } finally { busy = false; }
}

const toggle = document.getElementById("detailsToggle");
toggle.addEventListener("click", () => {
    const hidden = grid.classList.toggle("details-hidden");
    toggle.textContent = hidden ? "Show details" : "Hide details";
    toggle.setAttribute("aria-pressed", String(hidden));
});
document.querySelectorAll("[data-columns]").forEach(button => button.addEventListener("click", () => {
    grid.classList.remove("columns-1","columns-2","columns-3","columns-4");
    grid.classList.add("columns-" + button.dataset.columns);
    document.querySelectorAll("[data-columns]").forEach(b => b.classList.toggle("active", b === button));
}));
document.getElementById("allLive").addEventListener("click", () => playback.forEach(setLive => setLive(true)));
document.getElementById("allPreview").addEventListener("click", () => playback.forEach(setLive => setLive(false)));
refresh();
setInterval(refresh, 3000);
