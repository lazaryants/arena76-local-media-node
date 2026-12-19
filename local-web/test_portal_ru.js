"use strict";
// Run with node local-web/test_portal_ru.js. No network or running services.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const read = file => fs.readFileSync(__dirname + "/" + file, "utf8");
for (const file of ["static/operator-monitoring.html", "static/operator.html",
    "static/audit.html", "static/configuration.html", "templates/users.html"]) {
    const html = read(file);
    assert.match(html, /lang="ru"/);
    for (const label of ["Мониторинг", "Трансляции", "Передача на VPS"])
        assert.ok(html.includes(">" + label + "</a>"), file + ": " + label);
    assert.doesNotMatch(html, /HTTP: multiple|Local media and broadcasting server/);
}
const monitor = read("static/local.js");
assert.ok(!monitor.includes("VPS delivery not verified"));
const label = vm.runInNewContext(monitor.slice(monitor.indexOf("function displayCameraName"),
    monitor.indexOf("function cardFor")) + "\ndisplayCameraName");
assert.equal(label("Volleyball 6"), "Волейбол 6");
assert.equal(label("Curling 1"), "Керлинг 1");
assert.equal(label("Court A"), "Court A");
const operator = read("static/operator.js");
const audio = vm.runInNewContext(operator.slice(operator.indexOf("const audioLabels="),
    operator.indexOf("const names=")) + "\naudioLabels");
assert.deepEqual(Object.keys(audio), ["auto", "source", "silent", "none"]);
assert.match(audio.none, /Без аудиодорожки/);
assert.match(audio.silent, /Тишина/);
const audit = read("static/audit.js");
const detail = vm.runInNewContext(audit.slice(0, audit.indexOf("function render")) + "\ndetails");
assert.equal(detail({target:"relay",command:"stop",slots:[7]}),"Керлинг 1 · Видео RTMP / остановка");
console.log("Russian portal labels: OK");
