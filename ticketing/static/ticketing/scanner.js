// Offline-first ticket scanner. Scans go into a queue kept in this browser and are sent when online.
// Uses the browser's own BarcodeDetector where it exists; typing the reference always works.
(function () {
  var KEY = "colab-scan-queue", busy = false, seen = {};
  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return []; } }
  function save(q) { try { localStorage.setItem(KEY, JSON.stringify(q)); } catch (e) {} }
  function show(html) { document.getElementById("last").innerHTML = html; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function paintQueue() {
    var q = load(), el = document.getElementById("queue");
    el.hidden = !q.length;
    el.textContent = (navigator.onLine ? "Syncing " : "Offline · ") + q.length + " scan" + (q.length === 1 ? "" : "s") + " waiting to sync";
  }
  function add(ref) {
    ref = ref.trim().toUpperCase();
    if (!ref || seen[ref] > Date.now() - 4000) return;
    seen[ref] = Date.now();
    var q = load(); q.push(ref); save(q);
    show('<strong class="mono">' + esc(ref) + "</strong><br><span class='meta'>Saved, sending…</span>");
    paintQueue(); sync();
  }
  function sync() {
    var q = load();
    if (busy || !q.length || !navigator.onLine) { paintQueue(); return; }
    busy = true;
    fetch(window.SCAN_URL, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": window.CSRF }, body: JSON.stringify({ refs: q }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        save(load().slice(q.length));
        var r = d.results[d.results.length - 1];
        if (r) show((r.name ? "<strong>" + esc(r.name) + "</strong><br>" : "") + "<span class='meta mono'>" + esc(r.ref) + (r.event ? " · " + esc(r.ticket) : "") +
          "</span><br><span class='tag " + (r.ok ? "good" : "done") + "'>" + esc(r.message) + "</span>");
      })
      .catch(function () {})
      .then(function () { busy = false; paintQueue(); });
  }
  document.getElementById("manual").addEventListener("submit", function (e) { e.preventDefault(); var i = document.getElementById("ref"); add(i.value); i.value = ""; });
  window.addEventListener("online", sync);
  setInterval(sync, 10000);
  paintQueue(); sync();
  if ("BarcodeDetector" in window && navigator.mediaDevices) {
    var det = new window.BarcodeDetector({ formats: ["qr_code"] }), v = document.getElementById("cam");
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(function (s) {
      v.srcObject = s; v.play();
      (function tick() { det.detect(v).then(function (codes) { if (codes[0]) add(codes[0].rawValue); }).catch(function () {}).then(function () { setTimeout(tick, 400); }); })();
    }).catch(function () { document.getElementById("hint").textContent = "Camera not available: type the reference below"; });
  } else { document.getElementById("hint").textContent = "This browser can't scan: type the reference below"; }
})();
