"use strict";
window.arenaSession = fetch("/api/session",{cache:"no-store"}).then(async r=>{
    if(r.status===401){location.replace("/login");throw Error("Требуется вход")}
    if(!r.ok)throw Error("Сессия недоступна");
    const data=await r.json();
    if(!data.authenticated||!data.csrf_token)throw Error("Недействительная сессия");
    if(window.arenaThemeSetAccount)window.arenaThemeSetAccount(data.scope||data.username);
    const identity=document.getElementById("accountName");
    if(identity)identity.textContent=data.scope==="viewer"?"Наблюдатель":data.username;
    const nav=document.querySelector(".nav-menu");
    if(data.scope==="admin"&&nav&&!nav.querySelector('a[href="/users"]')){
        const link=document.createElement("a");link.href="/users";link.textContent="Пользователи";nav.append(link);
    }
    if(data.scope==="admin"&&nav&&!nav.querySelector('a[href="/configuration"]')){
        const link=document.createElement("a");link.href="/configuration";link.textContent="Настройки";nav.append(link);
    }
    if(data.scope==="admin"&&nav&&!nav.querySelector('a[href="/audit"]')){
        const link=document.createElement("a");link.href="/audit";link.textContent="Журнал";nav.append(link);
    }
    const slot=document.querySelector(".account-slot");
    if(slot){
        const form=document.createElement("form");form.method="post";form.action="/logout";form.className="portal-logout";
        const input=document.createElement("input");input.type="hidden";input.name="csrf_token";input.value=data.csrf_token;
        const button=document.createElement("button");button.type="submit";button.className="account-action";button.textContent="Выйти";
        form.append(input,button);slot.append(form);
    }
    return data;
});
window.arenaSession.catch(()=>{});
window.arenaApi = async function(url, options={}){
    const current=await window.arenaSession;
    const headers={...options.headers};
    if(options.method==="POST")headers["X-CSRF-Token"]=current.csrf_token;
    const r=await fetch(url,{...options,headers});
    if(r.status===401){location.replace("/login");throw Error("Сессия истекла")}
    return r;
};
window.addEventListener("pageshow",event=>{if(event.persisted)location.reload()});
