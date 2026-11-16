/* Musego shared: nav, auth state, tracking, modal, country/dial codes + geolocation */
window.Musego = (() => {
  "use strict";
  if (/MusegoApp/.test(navigator.userAgent)) document.documentElement.classList.add("native");
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); kids.flat().forEach(k => n.append(k)); return n; };

  /* ---- ISO country → name + dial code ---- */
  const RAW = "AF:Afghanistan:93|AL:Albania:355|DZ:Algeria:213|AD:Andorra:376|AO:Angola:244|AG:Antigua & Barbuda:1|AR:Argentina:54|AM:Armenia:374|AU:Australia:61|AT:Austria:43|AZ:Azerbaijan:994|BS:Bahamas:1|BH:Bahrain:973|BD:Bangladesh:880|BB:Barbados:1|BY:Belarus:375|BE:Belgium:32|BZ:Belize:501|BJ:Benin:229|BT:Bhutan:975|BO:Bolivia:591|BA:Bosnia & Herzegovina:387|BW:Botswana:267|BR:Brazil:55|BN:Brunei:673|BG:Bulgaria:359|BF:Burkina Faso:226|BI:Burundi:257|KH:Cambodia:855|CM:Cameroon:237|CA:Canada:1|CV:Cape Verde:238|CF:Central African Republic:236|TD:Chad:235|CL:Chile:56|CN:China:86|CO:Colombia:57|KM:Comoros:269|CG:Congo:242|CD:Congo (DRC):243|CR:Costa Rica:506|CI:Côte d'Ivoire:225|HR:Croatia:385|CU:Cuba:53|CY:Cyprus:357|CZ:Czechia:420|DK:Denmark:45|DJ:Djibouti:253|DM:Dominica:1|DO:Dominican Republic:1|EC:Ecuador:593|EG:Egypt:20|SV:El Salvador:503|GQ:Equatorial Guinea:240|ER:Eritrea:291|EE:Estonia:372|SZ:Eswatini:268|ET:Ethiopia:251|FJ:Fiji:679|FI:Finland:358|FR:France:33|GA:Gabon:241|GM:Gambia:220|GE:Georgia:995|DE:Germany:49|GH:Ghana:233|GR:Greece:30|GD:Grenada:1|GT:Guatemala:502|GN:Guinea:224|GW:Guinea-Bissau:245|GY:Guyana:592|HT:Haiti:509|HN:Honduras:504|HK:Hong Kong:852|HU:Hungary:36|IS:Iceland:354|IN:India:91|ID:Indonesia:62|IR:Iran:98|IQ:Iraq:964|IE:Ireland:353|IL:Israel:972|IT:Italy:39|JM:Jamaica:1|JP:Japan:81|JO:Jordan:962|KZ:Kazakhstan:7|KE:Kenya:254|KI:Kiribati:686|XK:Kosovo:383|KW:Kuwait:965|KG:Kyrgyzstan:996|LA:Laos:856|LV:Latvia:371|LB:Lebanon:961|LS:Lesotho:266|LR:Liberia:231|LY:Libya:218|LI:Liechtenstein:423|LT:Lithuania:370|LU:Luxembourg:352|MO:Macau:853|MG:Madagascar:261|MW:Malawi:265|MY:Malaysia:60|MV:Maldives:960|ML:Mali:223|MT:Malta:356|MH:Marshall Islands:692|MR:Mauritania:222|MU:Mauritius:230|MX:Mexico:52|FM:Micronesia:691|MD:Moldova:373|MC:Monaco:377|MN:Mongolia:976|ME:Montenegro:382|MA:Morocco:212|MZ:Mozambique:258|MM:Myanmar:95|NA:Namibia:264|NR:Nauru:674|NP:Nepal:977|NL:Netherlands:31|NZ:New Zealand:64|NI:Nicaragua:505|NE:Niger:227|NG:Nigeria:234|KP:North Korea:850|MK:North Macedonia:389|NO:Norway:47|OM:Oman:968|PK:Pakistan:92|PW:Palau:680|PS:Palestine:970|PA:Panama:507|PG:Papua New Guinea:675|PY:Paraguay:595|PE:Peru:51|PH:Philippines:63|PL:Poland:48|PT:Portugal:351|PR:Puerto Rico:1|QA:Qatar:974|RO:Romania:40|RU:Russia:7|RW:Rwanda:250|KN:St Kitts & Nevis:1|LC:St Lucia:1|VC:St Vincent:1|WS:Samoa:685|SM:San Marino:378|ST:São Tomé & Príncipe:239|SA:Saudi Arabia:966|SN:Senegal:221|RS:Serbia:381|SC:Seychelles:248|SL:Sierra Leone:232|SG:Singapore:65|SK:Slovakia:421|SI:Slovenia:386|SB:Solomon Islands:677|SO:Somalia:252|ZA:South Africa:27|KR:South Korea:82|SS:South Sudan:211|ES:Spain:34|LK:Sri Lanka:94|SD:Sudan:249|SR:Suriname:597|SE:Sweden:46|CH:Switzerland:41|SY:Syria:963|TW:Taiwan:886|TJ:Tajikistan:992|TZ:Tanzania:255|TH:Thailand:66|TL:Timor-Leste:670|TG:Togo:228|TO:Tonga:676|TT:Trinidad & Tobago:1|TN:Tunisia:216|TR:Türkiye:90|TM:Turkmenistan:993|TV:Tuvalu:688|UG:Uganda:256|UA:Ukraine:380|AE:United Arab Emirates:971|GB:United Kingdom:44|US:United States:1|UY:Uruguay:598|UZ:Uzbekistan:998|VU:Vanuatu:678|VA:Vatican City:379|VE:Venezuela:58|VN:Vietnam:84|YE:Yemen:967|ZM:Zambia:260|ZW:Zimbabwe:263";
  const COUNTRIES = RAW.split("|").map(s => { const [iso, name, dial] = s.split(":"); return { iso, name, dial: "+" + dial }; });
  const byIso = Object.fromEntries(COUNTRIES.map(c => [c.iso, c]));
  const flag = iso => iso && iso.length === 2 ? String.fromCodePoint(...[...iso.toUpperCase()].map(c => 127397 + c.charCodeAt())) : "🌐";

  /* ---- geolocation: IP lookup → browser locale → timezone ---- */
  const TZ = { "Africa/Lagos": "NG", "Africa/Accra": "GH", "Africa/Nairobi": "KE", "Africa/Johannesburg": "ZA", "Africa/Cairo": "EG", "Europe/London": "GB", "Europe/Paris": "FR", "Europe/Berlin": "DE", "America/New_York": "US", "America/Chicago": "US", "America/Denver": "US", "America/Los_Angeles": "US", "America/Toronto": "CA", "America/Sao_Paulo": "BR", "Asia/Kolkata": "IN", "Asia/Dubai": "AE", "Asia/Tokyo": "JP", "Asia/Shanghai": "CN", "Asia/Singapore": "SG", "Australia/Sydney": "AU" };
  async function detectCountry() {
    try { const c = JSON.parse(localStorage.getItem("mgeo") || "null"); if (c && Date.now() - c.t < 864e5 && byIso[c.iso]) return c.iso; } catch {}
    let iso = null;
    try {
      const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 2500);
      const r = await fetch("https://ipwho.is/?fields=success,country_code", { signal: ctl.signal }); clearTimeout(t);
      const j = await r.json(); if (j.success && byIso[j.country_code]) iso = j.country_code;
    } catch {}
    if (!iso) { const m = (navigator.languages || [navigator.language || ""]).map(l => (l.split("-")[1] || "").toUpperCase()).find(r => byIso[r]); iso = m || null; }
    if (!iso) { try { iso = TZ[Intl.DateTimeFormat().resolvedOptions().timeZone] || null; } catch {} }
    if (iso) try { localStorage.setItem("mgeo", JSON.stringify({ iso, t: Date.now() })); } catch {}
    return iso;
  }

  /* ---- api ---- */
  async function api(url, opts = {}) {
    const o = { credentials: "same-origin", ...opts };
    if (o.json !== undefined) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
    const r = await fetch(url, o);
    let data = null; try { data = await r.json(); } catch {}
    if (!r.ok) { const d = data && data.detail; const err = new Error(typeof d === "string" ? d : (d && d.message) || "Something went wrong"); err.status = r.status; err.detail = d; throw err; }
    return data;
  }

  let meCache = null;
  const me = async (force) => (meCache && !force) ? meCache : (meCache = await api("/api/me").catch(() => ({ user: null, quota: null })));

  /* ---- money + geo pricing ---- */
  const money = (minor, cur = "USD", exp) => {
    try {
      const f = new Intl.NumberFormat(undefined, { style: "currency", currency: cur, currencyDisplay: "narrowSymbol", ...(exp !== undefined ? { minimumFractionDigits: exp, maximumFractionDigits: exp } : {}) });
      const d = f.resolvedOptions().maximumFractionDigits;
      return f.format(minor / 10 ** d);
    } catch { return (minor / 100).toFixed(2) + " " + cur; }
  };
  let priceCache = null;
  async function pricing(force) {
    if (priceCache && !force) return priceCache;
    let iso = null; try { iso = (JSON.parse(localStorage.getItem("mgeo") || "null") || {}).iso; } catch {}
    if (!iso) iso = await detectCountry();
    try { priceCache = await api("/api/pricing" + (iso ? "?country=" + iso : "")); } catch { priceCache = { currency: "USD", provider: "paypal", prices: { creator: 500, studio: 1200 }, yearly: { creator: 5100, studio: 11520 }, yearly_off: { creator: 15, studio: 20 } }; }
    return priceCache;
  }

  /* ---- modal ---- */
  function modal({ title, body, actions = [] }) {
    const back = el("div", { className: "modal-back" });
    const box = el("div", { className: "modal", role: "dialog", "aria-modal": "true", "aria-label": title });
    const close = () => { back.remove(); document.removeEventListener("keydown", esc); };
    const esc = e => e.key === "Escape" && close();
    box.append(el("button", { className: "modal-x", textContent: "×", "aria-label": "Close", onclick: close }), el("h3", { textContent: title }));
    typeof body === "string" ? box.append(el("p", { textContent: body })) : box.append(body);
    const row = el("div", { className: "modal-actions" });
    actions.forEach(a => row.append(el(a.href ? "a" : "button", { className: "btn " + (a.primary ? "btn-primary" : "btn-ghost"), textContent: a.label, href: a.href || undefined, onclick: a.onClick ? () => { a.onClick(); close(); } : undefined })));
    box.append(row); back.append(box); back.onclick = e => e.target === back && close();
    document.addEventListener("keydown", esc); document.body.append(back);
    return { close, box };
  }

  const currentUser = () => (meCache && meCache.user) || null;
  const isSubscribed = u => !!u && ["creator", "studio", "pro"].includes(u.effective_plan);

  /* ---- upgrade / signup prompt (used by Studio) ---- */
  function promptUpgrade(detail) {
    const d = typeof detail === "object" && detail ? detail : { message: String(detail), guest: false, need: "creator" };
    const next = encodeURIComponent(location.pathname);
    if (d.guest) {
      modal({ title: "Create an account to continue", body: d.message + " Creating a free account takes under a minute — then you can upgrade any time.",
        actions: [{ label: "Not now" }, { label: "Create free account", primary: true, href: `/signup?next=${next}&upgrade=1` }] });
    } else {
      modal({ title: "Upgrade your plan", body: d.message,
        actions: [{ label: "Not now" }, { label: "See plans", primary: true, href: isSubscribed(currentUser()) ? "/account" : "/#pricing" }, ...(d.need === "pro" ? [{ label: "Talk to us about Pro", primary: true, href: "/#pricing" }] : d.need ? [{ label: `Go ${d.need[0].toUpperCase() + d.need.slice(1)}`, primary: true, href: `/checkout?plan=${d.need}` }] : [])] });
    }
  }

  /* ---- nav ---- */
  async function renderNav() {
    const nav = $("#nav"); if (!nav) return;
    const { user } = await me();
    const subscribed = isSubscribed(user);
    nav.className = "nav";
    nav.innerHTML = `<a class="brand" href="/" aria-label="Musego home"><img src="/assets/logo-mark.svg" alt="" width="34" height="34"><span>MUSE<b>GO</b></span></a>
      <nav class="nav-links" aria-label="Primary"><a href="/">Home</a><a href="/studio">Studio</a>
        <span class="dd"><button class="dd-btn" aria-haspopup="true">Free tools ▾</button><span class="dd-menu">
          <a href="/free-stem-splitter">Stem Splitter</a><a href="/free-vocal-remover">Vocal Remover</a><a href="/free-voice-isolator">Voice Isolator</a><a href="/free-vocal-noise-remover">Vocal Noise Remover</a>
          <a href="/free-echo-and-reverb-remover">Echo &amp; Reverb Remover</a><a href="/free-song-mixing-and-mastering-tool">Mixing &amp; Mastering</a><a href="/free-mp3-to-wav-converter">MP3 to WAV</a><a href="/free-video-to-mp3-converter">Video to MP3</a><a href="/free-image-compressor">Image Compressor</a><a href="/free-video-compressor">Video Compressor</a></span></span>
        ${subscribed ? "" : '<a href="/#pricing">Pricing</a>'}<a href="/support">Support</a></nav>
      <div class="nav-auth"></div>`;
    const links = $(".nav-links", nav);
    const burger = el("button", { className: "nav-burger", "aria-label": "Menu", "aria-expanded": "false", innerHTML: "<span></span><span></span><span></span>" });
    burger.onclick = () => { const o = nav.classList.toggle("open"); burger.setAttribute("aria-expanded", o); };
    nav.append(burger);
    links.addEventListener("click", e => { if (e.target.closest("a")) nav.classList.remove("open"); });
    const mAcct = user ? [["/account", "My account"], ...(user.role === "admin" ? [["/admin", "Admin"]] : [])] : [["/login?next=" + encodeURIComponent(location.pathname), "Log in"], ["/signup?next=" + encodeURIComponent(location.pathname), "Sign up"]];
    mAcct.forEach(([h, t]) => links.append(el("a", { className: "m-only", href: h, textContent: t })));
    const dd = $(".dd", nav); if (dd) $(".dd-btn", dd).onclick = () => dd.classList.toggle("open");
    const box = $(".nav-auth", nav);
    if (user) {
      if (user.role === "admin") box.append(el("a", { className: "btn btn-ghost btn-sm", href: "/admin", textContent: "Admin" }));
      const un = (await me()).support_unread || 0;
      const av = el("a", { className: "nav-avatar", href: "/account", title: "My account", "aria-label": "My account" });
      if (user.avatar) av.append(el("img", { src: `/api/me/avatar?v=${user.avatar}`, alt: "", width: 34, height: 34 }));
      else av.textContent = ((user.first_name || "")[0] || "") + ((user.last_name || "")[0] || "");
      box.append(av, el("a", { className: "btn btn-ghost btn-sm nav-name", href: "/account", textContent: user.first_name + (un ? ` • ${un}` : "") }),
        el("button", { className: "btn btn-primary btn-sm", textContent: "Log out", onclick: async () => { await api("/api/auth/logout", { method: "POST" }); meCache = null; location.href = "/"; } }));
    } else {
      box.append(el("a", { className: "btn btn-ghost btn-sm", href: "/login?next=" + encodeURIComponent(location.pathname), textContent: "Log in" }),
        el("a", { className: "btn btn-primary btn-sm", href: "/signup?next=" + encodeURIComponent(location.pathname), textContent: "Sign up" }));
    }
    const here = location.pathname.replace(/\/$/, "") || "/";
    nav.querySelectorAll(".nav-links a").forEach(a => { if (a.getAttribute("href") === here) a.classList.add("active"); });
  }

  /* ---- visitor analytics ---- */
  async function track() {
    if (location.pathname.startsWith("/admin")) return;
    let iso = null; try { iso = (JSON.parse(localStorage.getItem("mgeo") || "null") || {}).iso; } catch {}
    const ref = document.referrer && new URL(document.referrer).host !== location.host ? new URL(document.referrer).host : "";
    api("/api/track", { json: { path: location.pathname, country: iso, ref } }).catch(() => {});
    if (!iso) detectCountry();     // fills cache for next page view
  }

  const TOOL_LINKS = [["free-stem-splitter", "Free Stem Splitter"], ["free-vocal-remover", "Free Vocal Remover"], ["free-voice-isolator", "Free Voice Isolator"], ["free-vocal-noise-remover", "Free Vocal Noise Remover"], ["free-echo-and-reverb-remover", "Free Echo & Reverb Remover"], ["free-song-mixing-and-mastering-tool", "Free Mixing & Mastering Tool"], ["free-mp3-to-wav-converter", "Free MP3 to WAV Converter"], ["free-video-to-mp3-converter", "Free Video to MP3 Converter"], ["free-audio-converter", "Free Audio Converter"], ["free-image-compressor", "Free Image Compressor"], ["free-video-compressor", "Free Video Compressor"]];
  async function renderFooter() {
    const f = $("#footer"); if (!f) return;
    const sub = isSubscribed((await me()).user);
    f.innerHTML = `<footer class="footer big"><div class="foot-cols">
      <div><a class="brand" href="/"><img src="/assets/logo-mark.svg" alt="Musego logo" width="28" height="28"><span>MUSE<b>GO</b></span></a><p class="foot-note">Free AI stem splitter, vocal remover, noise remover, mastering tool and audio converter.</p></div>
      <nav aria-label="Free tools"><h4>Free tools</h4>${TOOL_LINKS.map(([s, n]) => `<a href="/${s}">${n}</a>`).join("")}</nav>
      <nav aria-label="Guides"><h4>Guides</h4><a href="/guides/how-to-remove-vocals-from-a-song">Remove vocals from a song</a><a href="/guides/how-to-remove-background-noise-from-audio">Remove background noise</a><a href="/guides/mp3-vs-wav-which-format-should-you-use">MP3 vs WAV</a><a href="/guides/what-are-stems-in-music-production">What are stems?</a><a href="/guides">All guides</a></nav>
      <nav aria-label="Company"><h4>Musego</h4><a href="/studio">Studio</a>${sub ? "" : '<a href="/#pricing">Pricing</a>'}<a href="/support">Support</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a><a href="/login">Log in</a><a href="/signup">Sign up</a></nav></div>
      <p class="foot-copy">© ${new Date().getFullYear()} Musego. Only process audio you have the rights to use.</p></footer>`;
  }

  document.addEventListener("DOMContentLoaded", () => {
    renderNav(); renderFooter(); track();
    const y = $("#yr"); if (y) y.textContent = new Date().getFullYear();
  });

  return { isSubscribed, $, el, api, me, money, pricing, modal, promptUpgrade, COUNTRIES, byIso, flag, detectCountry, renderNav };
})();
