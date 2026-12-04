// Storybell page (Kiroween demo build, 2026-12-04).
// The page only ever sends {"t":"auth"}, {"t":"btn","v":"on|off"} and {"t":"hangup"} on /ui, and only ever
// receives enum states. It never sees transcript or reply text. Santa's mouth follows the loudness of the call
// audio itself, so it moves with whatever Santa actually says.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const body = document.body;
  const STATUS = {
    start: "Santa is waiting by the phone",
    ringing: "Ringing the North Pole...",
    idle: "Santa is here! Tap the big button to talk",
    listening: "Santa is listening... tap again when you're done",
    thinking: "Santa is thinking...",
    speaking: "Santa is talking",
    ending: "Santa is saying goodbye",
    ended: "Call ended. Merry Christmas!",
  };

  let device = null, call = null, ui = null, talking = false, live = false;
  let audioCtx = null, analyser = null, buf = null, level = 0;

  function setState(s) {
    body.dataset.state = s;
    $("status").textContent = STATUS[s] || "";
    const talk = $("talk");
    talk.disabled = !(s === "idle" || s === "listening" || s === "speaking");
    talking = s === "listening";
    talk.setAttribute("aria-pressed", String(talking));
    talk.querySelector(".talk-label").textContent = talking ? "Tap when done" : "Tap to talk";
    if (s === "ended") finish();
  }

  function send(obj) {
    if (ui && ui.readyState === WebSocket.OPEN) ui.send(JSON.stringify(obj));
  }

  async function start() {
    const code = $("code").value.trim();
    $("error").textContent = "";
    if (!code) { $("error").textContent = "Please enter the access code."; return; }
    $("call").disabled = true;
    setState("ringing");
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      await audioCtx.resume();
      const r = await fetch("/api/kiroween/session", {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code }) });
      if (!r.ok) {
        const e = await r.json().catch(() => ({}));
        throw new Error({ code: "That code didn't work.", locked: "Too many tries. Please wait 15 minutes.",
          busy: "Santa is very busy right now. Please try again in a little while.",
          closed: "Santa's phone line is closed." }[e.error] || "Santa's line is busy. Please try again.");
      }
      const s = await r.json();
      openUi(s.ui_token);
      device = new Twilio.Device(s.voice_token, { codecPreferences: ["opus", "pcmu"], logLevel: "error" });
      call = await device.connect({ params: { s: s.ref } });
      call.on("accept", () => { live = true; attachMouth(); });
      call.on("disconnect", () => setState("ended"));
      call.on("cancel", () => setState("ended"));
      call.on("error", () => { $("error").textContent = "The call dropped."; setState("ended"); });
      $("start").hidden = true;
      $("controls").hidden = false;
    } catch (err) {
      $("error").textContent = err.message || "Something went wrong.";
      $("call").disabled = false;
      setState("start");
    }
  }

  function openUi(token) {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ui = new WebSocket(`${proto}://${location.host}/ui`);
    ui.onopen = () => ui.send(JSON.stringify({ t: "auth", v: token }));
    ui.onmessage = (ev) => {
      try { const m = JSON.parse(ev.data); if (m.t === "state") setState(m.v); } catch (_) { /* ignore */ }
    };
  }

  function toggleTalk() {
    if ($("talk").disabled) return;
    send({ t: "btn", v: talking ? "off" : "on" });
  }

  function hangup() {
    send({ t: "hangup" });
    setTimeout(() => { if (call) call.disconnect(); }, 9000);
  }

  function finish() {
    $("talk").disabled = true;
    if (call) { try { call.disconnect(); } catch (_) {} }
    if (device) { try { device.destroy(); } catch (_) {} }
    if (ui) { try { ui.close(); } catch (_) {} }
    call = device = ui = null;
    live = false;
    $("controls").hidden = true;
    $("start").hidden = false;
    $("call").disabled = false;
    $("call").textContent = "Ring Santa again";
  }

  // ---- Santa's mouth follows the loudness of the call audio ----
  function attachMouth() {
    try {
      const stream = call.getRemoteStream();
      if (!stream || !audioCtx) return;
      const src = audioCtx.createMediaStreamSource(stream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      buf = new Uint8Array(analyser.fftSize);
      src.connect(analyser);   // analysis only; Twilio plays the audio itself
    } catch (_) { analyser = null; }
  }

  function frame(t) {
    let target = 0;
    if (analyser) {
      analyser.getByteTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v; }
      target = Math.min(1, Math.sqrt(sum / buf.length) * 6);
    } else if (body.dataset.state === "speaking") {
      target = 0.35 + 0.3 * Math.abs(Math.sin(t / 90));   // fallback if the stream can't be analysed
    }
    level += (target - level) * (target > level ? 0.6 : 0.25);
    const mouth = $("mouth");
    mouth.setAttribute("ry", (3 + level * 17).toFixed(1));
    mouth.setAttribute("rx", (17 - level * 3).toFixed(1));
    requestAnimationFrame(frame);
  }

  function blink() {
    document.querySelectorAll(".eye").forEach((e) => e.classList.add("blink"));
    setTimeout(() => document.querySelectorAll(".eye").forEach((e) => e.classList.remove("blink")), 140);
    setTimeout(blink, 2500 + Math.random() * 3500);
  }

  // ---- snow ----
  function snow() {
    const c = $("snow"), ctx = c.getContext("2d");
    let flakes = [];
    const resize = () => {
      c.width = innerWidth * devicePixelRatio; c.height = innerHeight * devicePixelRatio;
      flakes = Array.from({ length: Math.round(innerWidth / 9) }, () => ({
        x: Math.random() * c.width, y: Math.random() * c.height,
        r: (0.8 + Math.random() * 2.4) * devicePixelRatio, s: 0.3 + Math.random() * 0.9, d: Math.random() * 6.28 }));
    };
    resize(); addEventListener("resize", resize);
    (function tick() {
      ctx.clearRect(0, 0, c.width, c.height);
      ctx.fillStyle = "rgba(255,255,255,.8)";
      for (const f of flakes) {
        f.y += f.s * devicePixelRatio; f.d += 0.01; f.x += Math.sin(f.d) * 0.4 * devicePixelRatio;
        if (f.y > c.height) { f.y = -4; f.x = Math.random() * c.width; }
        ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, 6.28); ctx.fill();
      }
      requestAnimationFrame(tick);
    })();
  }

  $("call").addEventListener("click", start);
  $("code").addEventListener("keydown", (e) => { if (e.key === "Enter") start(); });
  $("talk").addEventListener("click", toggleTalk);
  $("bye").addEventListener("click", hangup);
  addEventListener("keydown", (e) => {
    if (e.code === "Space" && live && document.activeElement !== $("code")) { e.preventDefault(); toggleTalk(); }
  });
  setState("start");
  snow(); blink(); requestAnimationFrame(frame);
})();
