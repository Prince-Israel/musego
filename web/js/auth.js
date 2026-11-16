(() => {
  const { $, el, api, me, COUNTRIES, byIso, flag, detectCountry } = Musego;
  const page = document.body.dataset.page;
  const params = new URLSearchParams(location.search);
  const safeNext = () => { const n = params.get("next") || "/studio"; return n.startsWith("/") && !n.startsWith("//") ? n : "/studio"; };
  const money = (c, cur) => Musego.money(c, cur || "USD");
  const fdate = t => t ? new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "—";
  const setMsg = (m, t, ok) => { m.textContent = t; m.className = "form-msg " + (ok ? "ok" : "err"); };

  function wirePw() { const b = $("#togglePw"), i = $("#password"); if (b) b.onclick = () => { const s = i.type === "password"; i.type = s ? "text" : "password"; b.textContent = s ? "Hide" : "Show"; }; }

  /* ---------------- signup ---------------- */
  if (page === "signup") {
    const sel = $("#phone_ext");
    // one option per country; dial codes shared by several countries are disambiguated by flag + name
    COUNTRIES.slice().sort((a, b) => a.name.localeCompare(b.name)).forEach(c => {
      const o = el("option", { value: c.dial, textContent: `${flag(c.iso)} ${c.name} (${c.dial})` }); o.dataset.iso = c.iso; sel.append(o);
    });
    let country = null;
    const pick = iso => { const o = [...sel.options].find(o => o.dataset.iso === iso); if (o) { sel.value = o.value; o.selected = true; country = iso; } };
    me().then(({ user }) => { if (user) location.replace("/account"); });
    detectCountry().then(iso => {
      if (iso && !sel.dataset.touched) { pick(iso); $("#geoNote").textContent = `Based on your location: ${byIso[iso].name} (${byIso[iso].dial}). Change it if that's not right.`; }
      else if (!iso) { pick("US"); $("#geoNote").textContent = "We couldn't detect your location, so please choose your country code."; }
    });
    sel.onchange = () => { sel.dataset.touched = "1"; country = sel.selectedOptions[0].dataset.iso; };
    wirePw();
    $("#loginLink").href = "/login?next=" + encodeURIComponent(safeNext());
    $("#form").onsubmit = async e => {
      e.preventDefault(); const msg = $("#msg"), btn = $("#submit"); const f = Object.fromEntries(new FormData(e.target));
      if (!f.first_name.trim() || !f.last_name.trim()) return setMsg(msg, "Please enter your first and last name.");
      if (!/^[\d\s\-()]{4,20}$/.test(f.phone)) return setMsg(msg, "Enter your phone number using digits only.");
      if (f.password.length < 8) return setMsg(msg, "Password must be at least 8 characters.");
      btn.disabled = true; btn.textContent = "Creating…";
      try {
        await api("/api/auth/signup", { json: { ...f, country } });
        const up = params.get("upgrade"); location.href = up ? "/#pricing" : safeNext();
      } catch (err) { setMsg(msg, err.message); btn.disabled = false; btn.textContent = "Create account"; }
    };
  }

  /* ---------------- login ---------------- */
  if (page === "login") {
    me().then(({ user }) => { if (user) location.replace(safeNext()); });
    wirePw();
    $("#signupLink").href = "/signup?next=" + encodeURIComponent(safeNext());
    $("#form").onsubmit = async e => {
      e.preventDefault(); const msg = $("#msg"), btn = $("#submit"); btn.disabled = true;
      try {
        const r = await api("/api/auth/login", { json: Object.fromEntries(new FormData(e.target)) });
        location.href = params.get("next") ? safeNext() : (r.role === "admin" ? "/admin" : "/studio");
      } catch (err) { setMsg(msg, err.message); btn.disabled = false; }
    };
  }

  /* ---------------- account ---------------- */
  if (page === "account") {
    (async () => {
      let { user, quota } = await me(true);
      if (!user) return location.replace("/login?next=/account");
      const planNames = { free: "Free", creator: "Creator", studio: "Studio", pro: "Pro" };
      const mbText = mb => mb >= 1024 ? `${+(mb / 1024).toFixed(1)} GB` : `${mb} MB`;
      const retention = { free: "Stem files deleted right after download or logout", creator: "Results kept 3 days after download · originals 1 month", studio: "Results kept 3 days after download · originals 1 month", pro: "Custom" };

      const paintAvatar = () => {
        const av = $("#avatar"); av.innerHTML = "";
        if (user.avatar) av.append(el("img", { src: `/api/me/avatar?v=${user.avatar}`, alt: "", width: 96, height: 96 }));
        else av.textContent = ((user.first_name || "")[0] || "") + ((user.last_name || "")[0] || "");
        $("#photoRemove").hidden = !user.avatar;
      };
      const paintHead = () => {
        $("#hello").textContent = `${user.first_name} ${user.last_name}`; $("#phEmail").textContent = user.email;
        $("#phBadges").innerHTML = `<span class="badge ok">${planNames[user.effective_plan] || quota.plan_name} plan</span>${user.role === "admin" ? ' <span class="badge ok">ADMIN</span>' : ""}`;
        paintAvatar();
      };
      paintHead();
      $("#photoInput").onchange = async e => {
        const f = e.target.files[0]; if (!f) return; const m = $("#photoMsg"); setMsg(m, "Uploading…", true);
        const fd = new FormData(); fd.append("file", f);
        try { const r = await api("/api/me/avatar", { method: "POST", body: fd }); user.avatar = r.avatar; paintAvatar(); setMsg(m, "Photo updated.", true); await me(true); }
        catch (err) { setMsg(m, err.message); } e.target.value = "";
      };
      $("#photoRemove").onclick = async () => { await api("/api/me/avatar", { method: "DELETE" }); user.avatar = null; paintAvatar(); me(true); };

      // ---- profile form
      const sel = $("#pf_country");
      Musego.COUNTRIES.slice().sort((x, y) => x.name.localeCompare(y.name)).forEach(c => sel.append(el("option", { value: c.iso, textContent: `${Musego.flag(c.iso)} ${c.name}` })));
      const fill = () => { $("#pf_first").value = user.first_name; $("#pf_last").value = user.last_name; $("#pf_email").value = user.email; $("#pf_ext").value = user.phone_ext; $("#pf_phone").value = user.phone; if (user.country) sel.value = user.country; };
      fill();
      $("#pf_email").oninput = () => { $("#pwNeed").hidden = $("#pf_email").value.trim().toLowerCase() === user.email; };
      $("#profForm").onsubmit = async e => {
        e.preventDefault(); const m = $("#profMsg"); const d = Object.fromEntries(new FormData(e.target));
        if ($("#pwNeed").hidden) delete d.current_password;
        try { const r = await api("/api/me/profile", { method: "PUT", json: d }); if (r.user) user = { ...user, ...r.user }; await me(true); paintHead(); paintInfo(); fill(); $("#pwNeed").hidden = true; $("#pf_cur").value = ""; setMsg(m, "Profile saved.", true); }
        catch (err) { setMsg(m, err.message); }
      };

      // ---- account information
      const paintInfo = () => {
        const rows = [["Account ID", "#" + user.id], ["Member since", fdate(user.created)], ["Last sign-in", user.last_login ? fdate(user.last_login) : "—"],
          ["Country", user.country ? `${Musego.flag(user.country)} ${(Musego.byIso[user.country] || {}).name || user.country}` : "—"],
          ["Plan", planNames[user.effective_plan] || quota.plan_name], ["Renews / expires", user.plan_renews && quota.plan !== "free" ? fdate(user.plan_renews) : "—"]];
        $("#info").innerHTML = rows.map(() => "<dt></dt><dd></dd>").join("");
        [...$("#info").children].forEach((n, i) => n.textContent = rows[Math.floor(i / 2)][i % 2]);
      };
      paintInfo();

      // ---- plan & usage
      const pc = $("#planCard"); const lim = quota.limit_min;
      pc.innerHTML = `<h3>Plan &amp; usage</h3><div class="planline"><b>${quota.plan_name}</b></div>
        <div class="bar"><div id="uf" style="width:${lim == null ? 4 : Math.min(100, quota.used_min / lim * 100)}%"></div></div>
        <p class="hint-sm">${quota.used_min.toFixed(1)}${lim == null ? " min used · unlimited" : ` / ${lim} min used this month`}</p>`;
      const acts = el("div", { className: "acts" });
      const pr = await Musego.pricing();
      if (quota.plan !== "creator" && quota.plan !== "studio" && quota.plan !== "pro") acts.append(el("a", { className: "btn btn-primary btn-sm", href: "/checkout?plan=creator", textContent: "Go Creator — " + Musego.money(pr.prices.creator, pr.currency, pr.exp) }));
      if (quota.plan === "free" || quota.plan === "creator") acts.append(el("a", { className: "btn btn-primary btn-sm", href: "/checkout?plan=studio", textContent: "Go Studio — " + Musego.money(pr.prices.studio, pr.currency, pr.exp) }));
      if (quota.plan === "creator" || quota.plan === "studio") acts.append(el("a", { className: "btn btn-ghost btn-sm", href: `/checkout?plan=${quota.plan}`, textContent: "Renew / switch to yearly" }), el("button", { className: "btn btn-ghost btn-sm", textContent: "Cancel plan", onclick: () => Musego.modal({ title: "Cancel your plan?", body: "You'll move to the Free plan immediately.", actions: [{ label: "Keep plan" }, { label: "Cancel plan", primary: true, onClick: async () => { await api("/api/subscription/cancel", { method: "POST" }); location.reload(); } }] }) }));
      pc.append(acts);

      const tx = await api("/api/me/transactions");
      const tb = $("#txns"); tb.innerHTML = "";
      if (!tx.length) tb.append(el("tr", {}, el("td", { colSpan: 5, textContent: "No transactions yet." })));
      tx.forEach(t => tb.append(el("tr", {}, el("td", { textContent: fdate(t.created) }), el("td", { textContent: t.plan || "—" }), el("td", { textContent: money(t.amount_cents, t.currency) }), el("td", {}, el("span", { className: "tag " + t.status, textContent: t.status })), el("td", { textContent: t.reference }))));
      $("#delForm").onsubmit = async e => {
        e.preventDefault(); const m = $("#delMsg");
        if (!confirm("Delete your account and all your files permanently?")) return;
        try { await api("/api/me/delete", { json: Object.fromEntries(new FormData(e.target)) }); location.href = "/"; } catch (err) { setMsg(m, err.message); }
      };
      $("#pwForm").onsubmit = async e => {
        e.preventDefault(); const m = $("#pwMsg");
        try { await api("/api/me/password", { json: Object.fromEntries(new FormData(e.target)) }); setMsg(m, "Password updated.", true); e.target.reset(); } catch (err) { setMsg(m, err.message); }
      };
    })();
  }

  /* ---------------- checkout ---------------- */
  if (page === "checkout") {
    (async () => {
      let period = params.get("period") === "year" ? "year" : "month";
      const plan = params.get("plan"), provider = params.get("provider"), ref = params.get("ref");
      const { user } = await me(true);
      if (!user) return location.replace(`/login?next=${encodeURIComponent(location.pathname + location.search)}`);
      const card = $(".auth-card"), msg = $("#msg");

      // ---- returning from Paystack / PayPal: confirm the payment on the server ----
      if (provider && ref) {
        card.innerHTML = '<h1>Confirming your payment…</h1><p class="hint-sm">Please don\'t close this page.</p>';
        try {
          const r = await api(provider === "paystack" ? `/api/payments/paystack/verify?ref=${encodeURIComponent(ref)}` : `/api/payments/paypal/capture?ref=${encodeURIComponent(ref)}`);
          await me(true);
          card.innerHTML = `<h1>You're all set 🎉</h1><p>Your <b>${r.plan}</b> plan is active for ${r.period === "year" ? "1 year" : "30 days"}.</p><a class="btn btn-primary btn-block" href="/studio">Open the Studio</a><p class="alt"><a href="/account">View account</a></p>`;
        } catch (e) {
          card.innerHTML = `<h1>Payment not completed</h1><p class="form-msg err"></p><a class="btn btn-primary btn-block" href="/#pricing">Back to plans</a><p class="alt"><a href="/support">Contact support</a></p>`;
          card.querySelector(".form-msg").textContent = e.message;
        }
        return;
      }
      if (params.get("canceled")) setMsg(msg, "Payment canceled. You haven't been charged.");

      const plans = await api("/api/plans"); const p = plans[plan];
      if (!p || !p.price) { $("#order").textContent = "Choose Creator or Studio from the pricing section."; $("#confirm").hidden = true; return; }
      const sel = $("#region");
      Musego.COUNTRIES.slice().sort((x, y) => x.name.localeCompare(y.name)).forEach(c => sel.append(el("option", { value: c.iso, textContent: `${Musego.flag(c.iso)} ${c.name}` })));
      let q = await Musego.pricing();
      const iso0 = q.country || await Musego.detectCountry() || "US"; sel.value = iso0;
      const paint = () => {
        const yr = period === "year";
        const amt = Musego.money(yr ? q.yearly[plan] : q.prices[plan], q.currency, q.exp);
        const approx = q.display ? ` <small>(≈ ${Musego.money((yr ? q.display.yearly : q.display.prices)[plan], q.display.currency, q.display.exp)})</small>` : "";
        const up = p.upload_mb >= 1024 ? `${p.upload_mb / 1024} GB` : `${p.upload_mb} MB`;
        $("#order").innerHTML = `<div class="billing in-order" role="group" aria-label="Billing period"><button type="button" class="bill${yr ? "" : " on"}" data-period="month">Monthly</button><button type="button" class="bill${yr ? " on" : ""}" data-period="year">Yearly <span class="save">Save ${p.yearly_off}%</span></button></div>
          <div class="order-row"><span>${p.name} plan · ${yr ? "1 year" : "30 days"}</span><b>${amt}${approx}</b></div><ul class="ticks"><li>${p.minutes.toLocaleString()} minutes / month</li><li>Upload files up to ${up}</li><li>Result downloads</li><li>WAV 24-bit export</li><li>Voice cloner</li>${p.best ? "<li>Best-quality separation</li>" : ""}</ul>`;
        $("#order").querySelectorAll(".bill").forEach(b => b.onclick = () => { period = b.dataset.period; paint(); });
        const via = q.provider === "paystack" ? "Paystack (cards, bank transfer, USSD)" : "PayPal (PayPal balance or card)";
        $("#modeNote").textContent = q.live ? `You'll pay ${amt} securely with ${via}.` +
          (q.display ? ` PayPal can't charge ${q.display.currency}, so you pay in ${q.currency} and your bank converts it.` : "")
          : `Test mode: ${q.provider === "paystack" ? "Paystack" : "PayPal"} isn't connected yet, so no money is taken. Confirming activates the plan for ${yr ? "1 year" : "30 days"}.`;
        $("#confirm").textContent = q.live ? `Pay ${amt}` : "Activate (test mode)";
      };
      paint();
      sel.onchange = async () => { q = await api("/api/pricing?country=" + sel.value); paint(); };
      $("#confirm").onclick = async () => {
        const b = $("#confirm"); b.disabled = true; const label = b.textContent; b.textContent = "Please wait…";
        try {
          const r = await api("/api/checkout/start", { json: { plan, country: sel.value, period } });
          if (r.url) return location.href = r.url;
          await api("/api/checkout/test", { json: { plan, country: sel.value, period } });
          await me(true); location.href = "/account";
        } catch (err) { setMsg(msg, err.message); b.disabled = false; b.textContent = label; }
      };
    })();
  }
})();
