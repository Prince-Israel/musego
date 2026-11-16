(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, props = {}, ...kids) => {
    const n = Object.assign(document.createElement(tag), props);
    kids.flat().forEach(k => n.append(k));
    return n;
  };
  /* ---------- tool definitions ---------- */
  const STEMS = [
    ["lead_vocal", "Lead vocal", true], ["backing_vocal", "Backing vocal", true], ["drums", "Drums", true],
    ["bass", "Bass", true], ["keys", "Keyboard / piano", true], ["guitar", "Guitar", true],
    ["other", "Other instruments", true], ["instrumental", "Instrumental (everything but vocals)", false],
  ];
  const formatOpt = () => ({ type: "select", key: "format", label: "Output format", options: [["wav", quota && !quota.wav ? "WAV 24-bit (Creator+)" : "WAV (24-bit)"], ["mp3", "MP3 320 kbps"]], value: quota && !quota.wav ? "mp3" : "wav" });

  function convertOpts() {
    return [
      { type: "select", key: "target", label: "Convert to", options: [["mp3", "MP3"], ["wav", "WAV"], ["flac", "FLAC (lossless)"], ["m4a", "M4A (AAC)"], ["ogg", "OGG Vorbis"], ["opus", "Opus"], ["aiff", "AIFF"], ["aac", "AAC (ADTS)"], ["wma", "WMA"], ["alac", "Apple Lossless (M4A)"]], value: "mp3" },
      { type: "select", key: "bitrate", label: "Bitrate (lossy formats)", options: [["320", "320 kbps"], ["256", "256 kbps"], ["192", "192 kbps"], ["128", "128 kbps"], ["96", "96 kbps"]], value: "320" },
      { type: "select", key: "bit_depth", label: "WAV bit depth", options: [["16", "16-bit"], ["24", "24-bit"]], value: "16" },
      { type: "select", key: "sample_rate", label: "Sample rate", options: [["", "Keep original"], ["44100", "44.1 kHz"], ["48000", "48 kHz"], ["22050", "22.05 kHz"]], value: "" },
      { type: "check", key: "mono", label: "Make mono", value: false },
    ];
  }

  const mkTools = () => ({
    stems: {
      name: "Stem Splitter", title: "Split a song into stems",
      desc: "Separate vocals, drums, bass, keyboard and other instruments from any track.",
      opts: [
        { type: "group", label: "Stems to extract" },
        ...STEMS.map(([k, l, v]) => ({ type: "stem", key: k, label: l, value: v })),
        { type: "check", key: "preview", label: "Preview first 30 seconds", hint: "Much faster. Try it before a full run", value: false },
        { type: "select", key: "quality", label: "Quality", options: [["fast", "Fast"], ["balanced", "Balanced"], ["best", quota && !quota.best ? "Best (Studio plan)" : "Best (neural vocal split, very slow on CPU)"]], value: "balanced" },
        formatOpt(),
      ],
    },
    clean: {
      name: "Voice Cleaner", title: "Clean a voice recording",
      desc: "Remove noise, hum, rumble, plosives, clicks, sibilance and background music from a vocal.",
      opts: [
        { type: "check", key: "isolate_voice", label: "Remove background music", hint: "Isolates the voice first", value: false },
        { type: "check", key: "denoise", label: "Noise &amp; hiss removal", hint: "Spectral artifacts, room tone", value: true },
        { type: "range", key: "denoise_strength", label: "Noise reduction strength", value: 0.6 },
        { type: "check", key: "hum", label: "Hum removal (50/60 Hz)", hint: "Auto-detects and notches harmonics", value: true },
        { type: "check", key: "rumble", label: "Mic rumble filter", hint: "High-pass below ~85 Hz", value: true },
        { type: "check", key: "plosives", label: "Plosive reduction", hint: "Tames P and B pops", value: true },
        { type: "check", key: "deess", label: "De-esser", hint: "Reduces harsh S sounds", value: true },
        { type: "check", key: "clicks", label: "Click &amp; pop repair", hint: "Mouth clicks and digital ticks", value: true },
        { type: "check", key: "dereverb", label: "Also reduce reverb", value: false },
        formatOpt(),
      ],
    },
    dereverb: {
      name: "Echo & Reverb Remover", title: "Remove echo and reverb",
      desc: "Make a roomy or echoey recording sound dry and close.",
      opts: [
        { type: "check", key: "reverb", label: "Reverb removal", value: true },
        { type: "range", key: "reverb_amount", label: "Reverb amount", value: 0.6 },
        { type: "range", key: "room", label: "Room size", hint: "Larger = longer tails", value: 0.6 },
        { type: "check", key: "echo", label: "Echo removal", hint: "Detects delay and subtracts it", value: true },
        { type: "range", key: "echo_amount", label: "Echo amount", value: 0.6 },
        { type: "check", key: "denoise_after", label: "Light noise cleanup afterwards", value: false },
        formatOpt(),
      ],
    },
    master: {
      name: "Mix & Master", title: "Mix and master your song",
      desc: "Upload one finished mix to master it, or several stems to balance, mix and master together.",
      multi: true,
      opts: [
        { type: "select", key: "preset", label: "Style", options: [["balanced", "Balanced"], ["pop", "Pop"], ["hiphop", "Hip-hop / Trap"], ["rock", "Rock"], ["acoustic", "Acoustic"], ["vocal", "Vocal-forward"], ["edm", "EDM"]], value: "balanced" },
        { type: "select", key: "lufs", label: "Loudness target", options: [["-16", "-16 LUFS · Podcast / quiet"], ["-14", "-14 LUFS · Streaming"], ["-11", "-11 LUFS · Loud"], ["-9", "-9 LUFS · Club / very loud"]], value: "-14" },
        { type: "range", key: "width", label: "Stereo width", value: 0.5, min: 0, max: 1, map: v => 0.5 + v },
        { type: "check", key: "auto_balance", label: "Auto-balance stems", hint: "Level-match multiple files before mixing", value: true },
        formatOpt(),
      ],
    },
    convert: {
      name: "Audio Converter", api: "convert", title: "Convert audio to any format",
      desc: "MP3 to WAV, WAV to MP3, FLAC, M4A, OGG, Opus, AIFF and more. Free and doesn't use your minutes.", free: true,
      opts: convertOpts(),
    },
    video: {
      name: "Video to MP3", api: "convert", title: "Extract audio from a video", video: true,
      desc: "Upload MP4, MOV, MKV, AVI, WEBM and more, and download the audio as MP3 or another format. Free.", free: true,
      opts: convertOpts(),
    },
    imgc: {
      name: "Image Compressor", api: "compress", title: "Compress images", kind: "image", free: true, compress: true,
      desc: "Make JPG, PNG, WebP and GIF files smaller. Same dimensions, free, and nothing is stored.",
      opts: [{ type: "select", key: "level", label: "How much to compress", options: [
        ["light", "Light · about 30–60% smaller · looks identical"],
        ["balanced", "Balanced · about 45–75% smaller · looks the same (recommended)"],
        ["strong", "Strong · about 60–85% smaller · tiny loss when zoomed in"],
        ["max", "Maximum · about 70–90% smaller · some visible softening"]], value: "balanced" },
        { type: "note", text: "Typical savings. Photos that were already compressed (for example from WhatsApp) shrink less, and a file that can't get smaller is returned unchanged. PNG stays lossless on Light and Balanced." }],
    },
    vidc: {
      name: "Video Compressor", api: "compress", title: "Compress videos", kind: "video", free: true, compress: true,
      desc: "Make MP4, MOV, MKV and WEBM videos smaller. Same resolution and frame rate, free, and nothing is stored.",
      opts: [{ type: "select", key: "level", label: "How much to compress", options: [
        ["light", "Light · about 25–45% smaller · looks identical"],
        ["balanced", "Balanced · about 50–70% smaller · looks the same (recommended)"],
        ["strong", "Strong · about 70–85% smaller · slight softness in fast motion"],
        ["max", "Maximum · about 80–92% smaller · visible quality loss"]], value: "balanced" },
        { type: "note", text: "Typical savings, measured on real clips. Output is an MP4 with the same resolution. Longer videos take longer to process." }],
    },
    clone: {
      name: "Voice Cloner", title: "Convert to another voice",
      desc: "Upload a vocal, add a reference voice sample, and convert the performance.",
      ref: true,
      opts: [
        { type: "range", key: "similarity", label: "Similarity", value: 0.8 },
        { type: "check", key: "consent", label: "I own this voice or have the speaker's permission", hint: "Required. Do not impersonate people without consent.", value: false },
        formatOpt(),
      ],
    },
  });

  /* ---------- state ---------- */
  const BODY = document.body.dataset;
  let PRESET = {}; try { PRESET = JSON.parse(BODY.preset || "{}"); } catch {}
  let tool = BODY.tool || "stems", files = [], refFile = null, player = null, health = null, quota = null, user = null;
  const apiTool = () => TOOLS[tool].api || tool;
  let TOOLS = mkTools();

  /* ---------- tabs ---------- */
  const tabs = $("#tabs");
  if (BODY.single) tabs.hidden = true;
  Object.entries(TOOLS).forEach(([k, t]) => {
    const b = el("button", { className: "tab", role: "tab", textContent: t.name });
    b.dataset.tool = k; b.onclick = () => selectTool(k); tabs.append(b);
  });

  const limitText = () => { const mb = quota && quota.upload_mb ? quota.upload_mb : 300; return mb >= 1024 ? `${+(mb / 1024).toFixed(1)} GB` : `${mb} MB`; };
  function overLimit() {
    const mb = quota && quota.upload_mb ? quota.upload_mb : 300;
    const big = [...files.map(f => f.file), refFile].filter(Boolean).find(f => f.size > mb * 1048576);
    if (!big) return false;
    const nxt = !quota || quota.plan === "free" ? "creator" : quota.plan === "creator" ? "studio" : "pro";
    const who = { creator: "Creator (2 GB)", studio: "Studio (4 GB)", pro: "a custom Pro plan" }[nxt];
    $("#progress").hidden = true;
    Musego.promptUpgrade({ message: `“${big.name}” is ${(big.size / 1048576).toFixed(0)} MB. The ${quota ? quota.plan_name : "Free"} plan allows uploads up to ${limitText()}. Upgrade to ${who} to upload larger files.`, guest: !user, need: nxt });
    return true;
  }

  function selectTool(k) {
    tool = k; files = []; refFile = null; stopPlayer();
    const t = TOOLS[k];
    tabs.querySelectorAll(".tab").forEach(b => b.setAttribute("aria-selected", b.dataset.tool === k));
    $("#toolTitle").textContent = t.title; $("#toolDesc").textContent = t.desc;
    $("#fileInput").multiple = !!t.multi;
    $("#fileInput").accept = t.kind === "image" ? "image/*,.jpg,.jpeg,.png,.webp,.gif,.bmp,.tif,.tiff" : t.kind === "video" ? "video/*,.mp4,.mov,.mkv,.avi,.webm" : "audio/*,video/*,.wav,.mp3,.flac,.m4a,.aac,.ogg,.aif,.aiff,.wma,.opus,.mkv,.avi";
    $("#dropTitle").textContent = t.kind === "image" ? "Drop an image here or click to browse" : t.kind === "video" ? "Drop a video here or click to browse" : t.multi ? "Drop one mix or several stems" : (t.video ? "Drop a video here or click to browse" : "Drop audio here or click to browse");
    $("#dropSub").textContent = (t.kind === "image" ? "JPG, PNG, WebP, GIF, BMP, TIFF" : t.kind === "video" ? "MP4, MOV, MKV, AVI, WEBM and more" : t.free ? "Any audio or video file" : "WAV, MP3, FLAC, M4A, OGG and more") + ` up to ${limitText()}`;
    $("#runBtn").textContent = t.compress ? "Compress" : t.free ? "Convert" : "Process audio";
    $("#refBox").hidden = !t.ref; $("#refInput").value = "";
    ["#results", "#progress", "#alert"].forEach(s => $(s).hidden = true);
    renderOptions(); renderFiles(); renderEngine();
  }

  function renderOptions() {
    const box = $("#options"); box.innerHTML = "";
    TOOLS[tool].opts.forEach(o => {
      if (BODY.single && o.key && PRESET[o.key] !== undefined) o = { ...o, value: PRESET[o.key] };
      const id = `o_${o.key || o.label}`;
      if (o.type === "group") return box.append(el("div", { className: "group-title", textContent: o.label }));
      if (o.type === "note") return box.append(el("p", { className: "hint-sm opt-note", textContent: o.text }));
      const wrap = el("div", { className: "opt" });
      if (o.type === "check" || o.type === "stem") {
        const cb = el("input", { type: "checkbox", id, checked: o.value });
        cb.dataset.key = o.key; cb.dataset.kind = o.type;
        wrap.append(el("label", { className: "row", htmlFor: id }, cb,
          el("span", { innerHTML: o.label + (o.hint ? `<small>${o.hint}</small>` : "") })));
      } else if (o.type === "range") {
        const r = el("input", { type: "range", id, min: o.min ?? 0, max: o.max ?? 1, step: 0.05, value: o.value });
        r.dataset.key = o.key; if (o.map) r.dataset.map = "w";
        const out = el("output", { textContent: Math.round(r.value * 100) + "%" });
        r.oninput = () => out.textContent = Math.round(r.value * 100) + "%";
        wrap.append(el("div", { className: "sl" }, el("label", { htmlFor: id, innerHTML: o.label }), out), r);
      } else if (o.type === "select") {
        const s = el("select", { id }); s.dataset.key = o.key;
        o.options.forEach(([v, l]) => s.append(el("option", { value: v, textContent: l, selected: v === o.value })));
        wrap.append(el("label", { className: "field-label", htmlFor: id, textContent: o.label }), s);
      }
      box.append(wrap);
    });
    $("#options").querySelectorAll('input[data-key="consent"]').forEach(c => c.addEventListener("change", updateRun));
  }

  function collectOptions() {
    const o = {}; const stems = [];
    $("#options").querySelectorAll("[data-key]").forEach(n => {
      const k = n.dataset.key;
      if (n.dataset.kind === "stem") { if (n.checked) stems.push(k); }
      else if (n.type === "checkbox") o[k] = n.checked;
      else if (n.type === "range") o[k] = n.dataset.map ? 0.5 + parseFloat(n.value) : parseFloat(n.value);
      else o[k] = n.value;
    });
    if (tool === "stems") o.stems = stems;
    if (tool === "master" && files.length > 1) {
      o.levels = files.map(f => f.gain); o.pans = files.map(f => f.pan);
    }
    // map UI "strength" sliders to DSP params
    if (tool === "clean") {
      o.deess_amount = 0.6; o.plosive_amount = 0.7; o.reverb_amount = 0.5;
    }
    return o;
  }

  /* ---------- files ---------- */
  const drop = $("#drop"), input = $("#fileInput");
  drop.onclick = () => input.click();
  drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } };
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => addFiles(e.dataTransfer.files));
  input.onchange = () => { addFiles(input.files); input.value = ""; };
  $("#refInput").onchange = e => { refFile = e.target.files[0] || null; updateRun(); };

  function addFiles(list) {
    const t = TOOLS[tool];
    const IMG = /\.(jpe?g|png|webp|gif|bmp|tiff?)$/i, VID = /\.(mp4|mov|mkv|avi|webm|flv|wmv|3gp|m4v|mpe?g|ts)$/i;
    const incoming = t.kind === "image" ? [...list].filter(f => /^image\//.test(f.type) || IMG.test(f.name))
      : t.kind === "video" ? [...list].filter(f => /^video\//.test(f.type) || VID.test(f.name))
      : [...list].filter(f => /^(audio|video)\//.test(f.type) || /\.(wav|mp3|flac|m4a|aac|ogg|oga|aiff?|wma|opus|amr|mp4|mov|mkv|avi|webm|flv|wmv|3gp|m4v|mpe?g|ts|caf|ac3)$/i.test(f.name));
    if (!incoming.length) return showError(t.kind === "image" ? "Please choose an image (JPG, PNG, WebP, GIF)." : t.kind === "video" ? "Please choose a video (MP4, MOV, MKV, WEBM…)." : "Please choose an audio or video file (WAV, MP3, FLAC, M4A, OGG, MP4, MOV…).");
    $("#alert").hidden = true;
    incoming.forEach(f => files.push({ file: f, gain: 0, pan: 0 }));
    if (!t.multi) files = files.slice(-1);
    renderFiles();
  }

  const mb = n => (n / 1048576).toFixed(1) + " MB";
  function renderFiles() {
    const ul = $("#fileList"); ul.innerHTML = "";
    files.forEach((f, i) => {
      const li = el("li", { className: "file" },
        el("div", {}, f.file.name, el("small", { textContent: mb(f.file.size) })),
        el("button", { className: "x", title: "Remove", textContent: "×", onclick: () => { files.splice(i, 1); renderFiles(); } }));
      if (tool === "master" && files.length > 1) {
        const g = el("input", { type: "range", min: -12, max: 6, step: 0.5, value: f.gain, oninput: e => f.gain = +e.target.value });
        const p = el("input", { type: "range", min: -1, max: 1, step: 0.1, value: f.pan, oninput: e => f.pan = +e.target.value });
        li.append(el("div", { className: "mixctl" }, "Level", g, "Pan", p));
      }
      ul.append(li);
    });
    updateRun();
  }

  function updateRun() {
    let ok = files.length > 0;
    if (TOOLS[tool].ref && !refFile) ok = false;
    const c = $('#options input[data-key="consent"]'); if (c && !c.checked) ok = false;
    $("#runBtn").disabled = !ok;
  }

  /* ---------- engine badge ---------- */
  async function loadHealth() {
    try { health = await (await fetch("/api/health")).json(); } catch { health = null; }
    renderEngine();
  }
  function renderEngine() {
    const n = $("#engineNote"); n.innerHTML = "";
    if (!health) { n.textContent = "Server unreachable — start the Musego API (see README)."; return; }
    if (tool === "stems" || (tool === "clean")) {
      n.append(el("span", { className: "badge " + (health.engines.demucs ? "ok" : "lite"), textContent: health.engines.demucs ? "AI ENGINE" : "LITE MODE" }),
        health.engines.demucs ? "Demucs neural separation" : "Install Demucs for studio quality");
    } else if (tool === "clone") {
      const ext = health.clone === "external";
      n.append(el("span", { className: "badge " + (ext ? "ok" : "lite"), textContent: ext ? "NEURAL" : "LITE" }), ext ? "External voice engine" : "Tone-matching engine");
    }
  }

  /* ---------- run job ---------- */
  function showError(msg) { const a = $("#alert"); a.textContent = msg; a.hidden = false; }
  const setProgress = (p, m) => { $("#barFill").style.width = Math.round(p * 100) + "%"; $("#progPct").textContent = Math.round(p * 100) + "%"; if (m) $("#progMsg").textContent = m; };

  /* free tools are never stored: results are discarded on refresh, leaving the page, or starting something new */
  const EPH = new Set(["clean", "dereverb", "master", "convert", "compress"]);
  const ephIds = new Set();
  const discard = id => { ephIds.delete(id); try { fetch(`/api/jobs/${id}/discard`, { method: "POST", keepalive: true }); } catch {} };
  const discardAll = () => [...ephIds].forEach(id => { try { navigator.sendBeacon(`/api/jobs/${id}/discard`); } catch {} });
  addEventListener("pagehide", discardAll);
  document.addEventListener("visibilitychange", () => {});

  $("#runBtn").onclick = async () => {
    [...ephIds].forEach(discard);
    stopPlayer(); $("#alert").hidden = true; $("#results").hidden = true;
    const fd = new FormData();
    fd.append("tool", apiTool()); fd.append("options", JSON.stringify(collectOptions()));
    files.forEach(f => fd.append("files", f.file));
    if (refFile) fd.append("reference", refFile);
    $("#runBtn").disabled = true; $("#progress").hidden = false; setProgress(0.02, "Uploading…");
    try {
      if (overLimit()) return updateRun();
      if (tool === "clone" && quota && !quota.clone) { $("#progress").hidden = true; Musego.promptUpgrade({ message: "The voice cloner is available on Creator and above.", guest: !user, need: "creator" }); return updateRun(); }
      const { id, same_file } = await Musego.api("/api/jobs", { method: "POST", body: fd });
      if (EPH.has(apiTool())) ephIds.add(id);
      if (same_file) setProgress(0.03, "Same file as before: no minutes charged");
      refreshQuota();                       // minutes are charged the moment the upload is accepted, so show it right away
      loadLibrary();
      await poll(id);
    } catch (e) {
      $("#progress").hidden = true; showError(e.message || String(e));
      if (e.detail && e.detail.code) Musego.promptUpgrade(e.detail);
      refreshQuota();
    }
    updateRun();
  };

  async function poll(id) {
    for (;;) {
      const resp = await fetch(`/api/jobs/${id}`);
      if (!resp.ok) throw new Error("This job was lost (the server restarted or it expired). Please run it again.");
      const j = await resp.json();
      if (j.status === "error") { refreshQuota(); throw new Error(j.message); }
      setProgress(j.progress, j.message);
      if (j.status === "done") { $("#progress").hidden = true; refreshQuota(); loadLibrary(); return showResults(id, j); }
      await new Promise(r => setTimeout(r, 1000));
    }
  }

  /* ---------- multitrack player ---------- */
  const COLORS = ["#FF5C8A", "#B89BFF", "#4CD7C0", "#FFC857", "#6EA8FF", "#FF9F6B", "#9AA0B5", "#7BE495"];
  const KEYCOL = { lead_vocal: COLORS[0], backing_vocal: COLORS[1], drums: COLORS[2], bass: COLORS[3], keys: COLORS[4], guitar: COLORS[5], other: COLORS[6], instrumental: COLORS[7], original: "#9AA0B5" };

  function stopPlayer() {
    if (!player) return;
    player.stop(); player.ctx.close().catch(() => {}); player = null;
    $("#playBtn").textContent = "▶ Play";
  }

  async function showResults(id, job) {
    const box = $("#results"), list = $("#tracks"); list.innerHTML = ""; $("#notes").innerHTML = "";
    box.hidden = false; $("#resTitle").textContent = TOOLS[tool].name + " — results";
    const gp = $("#guestPrompt"); gp.innerHTML = "";
    if (!user) gp.append(el("div", { className: "note promo" }, "You're using Musego as a guest. ", el("a", { href: "/signup?next=/studio", textContent: "Create a free account" }), " to keep your plan in one place, and upgrade whenever you need more minutes."));
    (job.notes || []).forEach(n => $("#notes").append(el("div", { className: "note", textContent: n })));
    const m = job.meta || {};
    const metaBits = [];
    if (m.engine) metaBits.push("Engine: " + m.engine);
    if (m.input_lufs !== undefined) metaBits.push(`Loudness ${m.input_lufs} → ${m.output_lufs} LUFS`, `Peak ${m.peak_db} dBFS`);
    if (m.echo_delay_ms) metaBits.push(`Echo found at ${m.echo_delay_ms} ms`);
    if (metaBits.length) $("#notes").append(el("div", { className: "meta" }, metaBits.map(t => el("span", { textContent: t }))));
    $("#zipBtn").hidden = job.results.length < 2; $("#zipBtn").href = `/api/jobs/${id}/zip`; $("#zipBtn").onclick = () => setTimeout(loadLibrary, 1500);
    const isEph = EPH.has(apiTool());
    $("#playBtn").hidden = $("#stopBtn").hidden = !!TOOLS[tool].compress;
    if (isEph) $("#notes").append(el("div", { className: "note", textContent: "Free tool: your file and result are never stored. They are deleted as soon as you download them, refresh this page or log out." }));
    if (m.saved_pct !== undefined) metaBits.push(`${m.original_mb} MB → ${m.output_mb} MB`, `Saved ${m.saved_pct}%`);
    if (!isEph) $("#notes").append(el("div", { className: "note", textContent: quota && quota.plan === "free"
      ? "Free plan: each file is deleted as soon as you download it, and everything is removed when you log out. Upgrade to keep results for 3 days and originals for 1 month."
      : "Results are deleted 3 days after you download them. Your original upload stays in “Your uploads” for 1 month, and regenerating or re-uploading the same song is free." }));
    $("#resHint").textContent = (tool === "convert" || tool === "video") ? "Press Play to preview the converted file, then download it." : tool === "stems" ? "Use M to mute and S to solo. Click a waveform to seek." : "Solo “Original” vs the processed result to hear the difference.";
    box.scrollIntoView({ behavior: "smooth", block: "start" });
    if (TOOLS[tool].compress) {          // images and videos can't be played in the audio mixer: show a simple result card
      job.results.forEach(r => {
        const dl = el("a", { className: "btn btn-primary", href: r.url + "?dl=1", download: r.name, textContent: `Download ${r.name}`, onclick: () => setTimeout(() => { dl.textContent = "Downloaded and deleted"; dl.classList.add("disabled"); dl.removeAttribute("href"); }, 800) });
        list.append(el("div", { className: "compress-card" }, el("b", { textContent: m.saved_pct > 0 ? `${m.saved_pct}% smaller` : "Already optimised" }), el("span", { textContent: `${m.original_mb} MB → ${m.output_mb} MB` }), dl));
      });
      return;
    }

    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const tracks = [];
    for (const r of job.results) {
      const color = KEYCOL[r.key] || COLORS[tracks.length % COLORS.length];
      const row = el("div", { className: "track" }); row.style.setProperty("--c", color);
      const canvas = el("canvas");
      const mBtn = el("button", { className: "chip", textContent: "M", title: "Mute" });
      const sBtn = el("button", { className: "chip", textContent: "S", title: "Solo" });
      const dl = el("a", { className: "dl", href: r.url + "?dl=1", download: r.name, textContent: "Download", onclick: () => { setTimeout(loadLibrary, 1500); if (isEph) setTimeout(() => { dl.textContent = "Deleted"; dl.removeAttribute("href"); }, 800); } });
      row.append(el("div", { className: "name", textContent: r.label }), canvas, el("div", { className: "ctl" }, mBtn, sBtn, dl));
      list.append(row);
      const t = { r, row, canvas, mBtn, sBtn, muted: false, solo: false, buffer: null, gain: ctx.createGain() };
      t.gain.connect(ctx.destination); tracks.push(t);
      mBtn.onclick = () => { t.muted = !t.muted; refresh(); };
      sBtn.onclick = () => { t.solo = !t.solo; refresh(); };
      fetch(r.url).then(x => x.arrayBuffer()).then(b => ctx.decodeAudioData(b)).then(buf => { t.buffer = buf; drawWave(canvas, buf, color); }).catch(() => {});
    }
    // For A/B tools, start with the processed result soloed.
    if (tool !== "stems" && tracks.length > 1) tracks[0].muted = true;

    function refresh() {
      const anySolo = tracks.some(t => t.solo);
      tracks.forEach(t => {
        const audible = anySolo ? t.solo : !t.muted;
        t.gain.gain.value = audible ? 1 : 0;
        t.mBtn.classList.toggle("on", t.muted); t.sBtn.classList.toggle("on", t.solo);
        t.row.classList.toggle("muted", !audible); t.row.classList.toggle("solo", t.solo);
      });
    }
    refresh();

    let sources = [], startedAt = 0, offset = 0, raf = 0, playing = false;
    const dur = () => Math.max(0, ...tracks.map(t => t.buffer ? t.buffer.duration : 0));
    const start = (from = offset) => {
      stopSources();
      sources = tracks.filter(t => t.buffer).map(t => { const s = ctx.createBufferSource(); s.buffer = t.buffer; s.connect(t.gain); s.start(0, from); return s; });
      startedAt = ctx.currentTime - from; playing = true; $("#playBtn").textContent = "❚❚ Pause"; tick();
    };
    const stopSources = () => { sources.forEach(s => { try { s.stop(); } catch {} }); sources = []; };
    const tick = () => {
      const pos = ctx.currentTime - startedAt;
      tracks.forEach(t => drawCursor(t, pos));
      if (pos >= dur()) { offset = 0; playing = false; stopSources(); $("#playBtn").textContent = "▶ Play"; tracks.forEach(t => drawCursor(t, 0)); return; }
      raf = requestAnimationFrame(tick);
    };
    const api = {
      ctx, stop() { cancelAnimationFrame(raf); stopSources(); playing = false; },
    };
    player = api;
    $("#playBtn").onclick = async () => {
      await ctx.resume();
      if (playing) { offset = ctx.currentTime - startedAt; cancelAnimationFrame(raf); stopSources(); playing = false; $("#playBtn").textContent = "▶ Play"; }
      else start();
    };
    $("#stopBtn").onclick = () => { cancelAnimationFrame(raf); stopSources(); playing = false; offset = 0; $("#playBtn").textContent = "▶ Play"; tracks.forEach(t => drawCursor(t, 0)); };
    tracks.forEach(t => t.canvas.onclick = e => {
      if (!t.buffer) return;
      const rect = t.canvas.getBoundingClientRect(); offset = ((e.clientX - rect.left) / rect.width) * dur();
      ctx.resume().then(() => start(offset));
    });
  }

  function drawWave(canvas, buf, color) {
    const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const g = canvas.getContext("2d"); g.scale(dpr, dpr);
    const data = buf.getChannelData(0), step = Math.max(1, Math.floor(data.length / w));
    const peaks = [];
    for (let x = 0; x < w; x++) { let m = 0; for (let i = x * step; i < Math.min(data.length, (x + 1) * step); i += 8) m = Math.max(m, Math.abs(data[i])); peaks.push(m); }
    const mx = Math.max(...peaks, 0.001);
    canvas._peaks = peaks.map(p => p / mx); canvas._color = color; paint(canvas, 0);
  }
  function paint(canvas, frac) {
    const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight, g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    canvas._peaks.forEach((p, x) => {
      const a = Math.max(1.5, p * h * 0.95);
      g.globalAlpha = x / w < frac ? 1 : 0.4; g.fillStyle = canvas._color; g.fillRect(x, (h - a) / 2, 1, a);
    });
    g.globalAlpha = 1;
  }
  function drawCursor(t, pos) { if (t.buffer && t.canvas._peaks) paint(t.canvas, pos / t.buffer.duration); }

  /* ---------- library: originals stay, outputs expire, regenerate is free ---------- */
  const TOOL_NAMES = { stems: "Stem Splitter", clean: "Voice Cleaner", dereverb: "Echo & Reverb", master: "Mix & Master", clone: "Voice Cloner", convert: "Converter", imgc: "Image Compressor", vidc: "Video Compressor" };
  async function loadLibrary() {
    const box = $("#library"); if (!box) return;
    let rows = []; try { rows = await Musego.api("/api/library"); } catch { return; }
    box.hidden = !rows.length; const ul = $("#libList"); ul.innerHTML = "";
    rows.forEach(r => {
      const when = new Date(r.created * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
      const days = r.delete_at ? Math.max(0, Math.ceil((r.delete_at - Date.now() / 1000) / 86400)) : null;
      const status = r.status === "running" ? "Processing…" : r.status === "error" ? "Failed" : r.stems_deleted ? "Files removed" : days !== null ? `Deleted in ${days} day${days === 1 ? "" : "s"}` : "Ready";
      const li = el("li", { className: "lib" }, el("div", { className: "lib-main" }, el("b", { textContent: r.original_name || "Upload" }), el("small", { textContent: `${TOOL_NAMES[r.tool] || r.tool} · ${when} · ${(r.seconds / 60).toFixed(1)} min` })),
        el("span", { className: "tag " + (r.status === "error" ? "failed" : r.stems_deleted ? "pending" : "active"), textContent: status }));
      const acts = el("div", { className: "rowact" });
      if (r.status !== "running" && r.has_original) {
        if (r.status === "done" && !r.stems_deleted) acts.append(el("button", { className: "btn btn-ghost btn-sm", textContent: "Open", onclick: () => openJob(r) }));
        const label = r.stems_deleted || r.status === "error" ? "Regenerate (free)" : "Run again (free)";
        acts.append(el("button", { className: "btn btn-primary btn-sm", textContent: label, onclick: () => regenerate(r) }));
      }
      if (r.status !== "running") acts.append(el("button", { className: "btn btn-ghost btn-sm", textContent: "Delete", onclick: async () => { if (confirm("Delete this upload and its files?")) { await Musego.api("/api/library/" + r.id, { method: "DELETE" }); loadLibrary(); } } }));
      li.append(acts); ul.append(li);
    });
  }
  async function openJob(r) {
    tool = r.tool === "convert" && BODY.tool === "video" ? "video" : (TOOLS[r.tool] ? r.tool : "stems");
    selectTool(tool); const j = await Musego.api("/api/jobs/" + r.id); await showResults(r.id, j);
  }
  async function regenerate(r) {
    if (!confirm("Regenerate this file? It's free: your minutes were already counted when you uploaded it.")) return;
    tool = TOOLS[r.tool] ? r.tool : "stems"; if (r.tool === "convert" && BODY.tool === "video") tool = "video";
    selectTool(tool); stopPlayer(); $("#progress").hidden = false; setProgress(0.02, "Regenerating from your saved upload…");
    try { await Musego.api(`/api/jobs/${r.id}/regenerate`, { method: "POST" }); loadLibrary(); await poll(r.id); }
    catch (e) { $("#progress").hidden = true; showError(e.message); if (e.detail && e.detail.code) Musego.promptUpgrade(e.detail); }
    loadLibrary();
  }

  /* ---------- init ---------- */
  function renderUsage() {
    const box = $("#usage"); if (!quota) { box.hidden = true; return; }
    box.hidden = false;
    $("#planLabel").textContent = (user ? "" : "Guest · ") + quota.plan_name + " plan";
    const lim = quota.limit_min;
    $("#usageText").textContent = lim == null ? `${quota.used_min.toFixed(1)} min used · unlimited` : `${quota.used_min.toFixed(1)} / ${lim} min this month`;
    $("#usageFill").style.width = lim == null ? "4%" : Math.min(100, quota.used_min / lim * 100) + "%";
    const cta = $("#usageCta"); cta.innerHTML = "";
    if (!user) cta.append(el("a", { href: "/signup?next=/studio", textContent: "Create a free account" }), " to upgrade any time.");
    else if (quota.plan === "free") cta.append(el("a", { href: "/#pricing", textContent: "Upgrade" }), " for 300+ minutes, WAV export and the voice cloner.");
  }
  async function refreshQuota() { const m = await Musego.me(true); user = m.user; quota = m.quota; renderUsage(); }

  (async () => {
    await refreshQuota(); TOOLS = mkTools();
    const want = new URLSearchParams(location.search).get("tool");
    selectTool(TOOLS[want] ? want : (TOOLS[BODY.tool] ? BODY.tool : "stems")); loadHealth(); loadLibrary();
  })();
})();
