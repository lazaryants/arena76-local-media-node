"use strict";
const grid = document.getElementById("streamsGrid");
const node = document.getElementById("nodeState");
const cards = new Map();
let busy = false;

function cardFor(camera) {
    if (cards.has(camera.id)) return cards.get(camera.id);
    if (!cards.size) grid.replaceChildren();
    const card = document.createElement("article");
    card.className = "stream-card";
    card.innerHTML = '<div class="stream-card-header"><div class="stream-title"><span class="stream-emoji"></span><span class="stream-name"></span></div><span class="status stale">Unknown</span></div><div class="video-container"><img alt="" style="width:100%;height:100%;object-fit:contain"><span class="preview-message" style="position:absolute;inset:0;display:grid;place-items:center;color:#fff;text-align:center;padding:12px">Preview unavailable</span></div><div class="stream-details"><div class="detail-panel"><div class="panel-title">Local input</div><div class="tech-row"><span class="tech-label">MediaMTX path</span><span class="tech-value path"></span></div><div class="tech-row"><span class="tech-label">Source</span><span class="tech-value source"></span></div></div><div class="detail-panel"><div class="panel-title">Encoder / preview</div><div class="tech-row"><span class="tech-label">Worker</span><span class="tech-value worker"></span></div><div class="tech-row"><span class="tech-label">JPEG age</span><span class="tech-value age"></span></div><div class="tech-row"><span class="tech-label">VPS delivery</span><span class="tech-value">Not measured</span></div></div></div>';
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
    mode.addEventListener("click", () => {
        const live = !card.classList.contains("local-live");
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
    });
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
    const healthy = camera.source_ready === true && camera.worker === "active" && fresh;
    const offline = camera.source_ready === false || ["inactive","failed"].includes(camera.worker);
    status.className = "status " + (healthy ? "online" : offline ? "offline" : "stale");
    status.textContent = healthy ? "Local online" : offline ? "Offline" : "Check";
    card.querySelector(".source").textContent = camera.source_ready === null ? "Unknown" : camera.source_ready ? "Ready" : "Not ready";
    card.querySelector(".worker").textContent = camera.worker;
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
        data.cameras.forEach(refreshCamera);
    } catch (error) {
        node.textContent = "Local status unavailable — last values are not current";
        for (const card of cards.values()) {
            const status = card.querySelector(".status");
            status.className = "status stale";
            status.textContent = "Unknown";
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
refresh();
setInterval(refresh, 3000);
