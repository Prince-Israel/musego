(() => {
  "use strict";
  const { $, el, api, me, modal, COUNTRIES, flag, byIso } = Musego;
  const view = $("#view"), side = $("#side");
  const money = n => "$" + Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const cents = c => money((c || 0) / 100);
  const minor = (c, cur) => Musego.money(c || 0, cur || "USD", cur === "XOF" ? 2 : undefined);
  const fdate = t => t ? new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "—";
  const ftime = t => t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";
  const ymd = t => t ? new Date(t * 1000).toISOString().slice(0, 10) : "";
  const tag = v => el("span", { className: "tag " + v, textContent: v.replace("_", " ") });
  let me_ = null;

  function toast(msg, err) { const t = el("div", { className: "toast" + (err ? " err" : ""), textContent: msg }); document.body.append(t); setTimeout(() => t.remove(), 3200); }
  const guard = async fn => { try { return await fn(); } catch (e) { toast(e.message, true); } };

  const SECTIONS = [["overview", "Overview"], ["notifs", "Notifications"], ["tickets", "Support tickets"], ["users", "Users"], ["admins", "Admins"], ["subs", "Subscriptions"], ["txns", "Transactions"], ["leads", "Pro enquiries"]];
  let current = (location.hash || "#overview").slice(1).split("/")[0], openTicket = (location.hash.split("/")[1] || null);
  let unread = { n: 0, t: 0 };
  function nav() {
    side.innerHTML = "";
    SECTIONS.forEach(([k, l]) => {
      const b = el("button", { textContent: l, "aria-current": k === current, onclick: () => { current = k; openTicket = null; location.hash = k; nav(); render(); } });
      const n = k === "notifs" ? unread.n : k === "tickets" ? unread.t : 0;
      if (n) b.append(el("span", { className: "badge-n", textContent: n }));
      side.append(b);
    });
  }
  const render = () => ({ overview, notifs, tickets, users: () => usersView("user"), admins: () => usersView("admin"), subs, txns, leads }[current] || overview)();

  const head = (t, s) => [el("h1", { textContent: t }), el("p", { className: "sub", textContent: s })];
  const table = (cols, rows) => {
    const t = el("table"); t.append(el("thead", {}, el("tr", {}, cols.map(c => el("th", { textContent: c })))));
    const tb = el("tbody"); rows.forEach(r => tb.append(r)); t.append(tb);
    return el("div", { className: "tbl" }, rows.length ? t : el("div", { className: "empty", textContent: "Nothing here yet." }));
  };
  const td = (c, cls) => el("td", cls ? { className: cls } : {}, c);
  function pager(state, total, per, reload) {
    const pages = Math.max(1, Math.ceil(total / per));
    return el("div", { className: "pager" }, `${total} total · page ${state.page} of ${pages}`,
      el("button", { className: "btn btn-ghost btn-sm", textContent: "‹ Prev", disabled: state.page <= 1, onclick: () => { state.page--; reload(); } }),
      el("button", { className: "btn btn-ghost btn-sm", textContent: "Next ›", disabled: state.page >= pages, onclick: () => { state.page++; reload(); } }));
  }
  const debounce = (f, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; };

  /* ================= Overview / analytics ================= */
  let days = 30;
  async function overview() {
    view.replaceChildren(...head("Overview", "Visitors, sign-ups and revenue."));
    const s = await guard(() => api("/api/admin/stats?days=" + days)); if (!s) return;
    const t = s.totals;
    const kpi = (l, v, sub) => el("div", { className: "kpi" }, el("span", { textContent: l }), el("b", { textContent: v }), el("small", { textContent: sub || "" }));
    const range = el("select", {}, [7, 30, 90].map(d => el("option", { value: d, textContent: `Last ${d} days`, selected: d === days })));
    range.onchange = () => { days = +range.value; overview(); };
    view.append(el("div", { className: "tools" }, range));
    view.append(el("div", { className: "kpis" },
      kpi("Visitors today", t.visitors_today, `${t.views_today} page views`),
      kpi("Visitors (7d)", t.visitors_7d, `${t.views_7d} page views`),
      kpi(`Visitors (${days}d)`, t.visitors_period, `${t.guest_visitors_period} never signed in`),
      kpi("Users", t.users, `${t.admins} admin${t.admins === 1 ? "" : "s"}`),
      kpi("Paying users", t.paid_users, `MRR ${money(t.mrr)}`),
      kpi("Revenue (all time)", money(t.revenue), `${money(t.refunded)} refunded`),
      kpi("Pro enquiries", t.leads)));

    const chart = (title, series, mode) => {
      const c = el("canvas"); const p = el("div", { className: "pnl full" }, el("h3", { textContent: title }),
        el("div", { className: "legend" }, series.map(x => el("span", {}, el("i", { style: `background:${x.color}` }), x.label))), c);
      view.append(p); requestAnimationFrame(() => draw(c, s.daily, series, mode)); return p;
    };
    const wrap = el("div", { className: "panels" }); view.append(wrap);
    const addChart = (title, series, mode) => { const p = chart(title, series, mode); wrap.append(p); };
    wrap.replaceChildren(); view.querySelectorAll(".pnl").forEach(n => n.remove());
    addChart("Traffic", [{ key: "views", label: "Page views", color: "#7C5CFF" }, { key: "uniques", label: "Unique visitors", color: "#FF5C8A" }], "line");
    addChart("Sign-ups per day", [{ key: "signups", label: "New users", color: "#4CD7C0" }], "bar");
    addChart("Revenue per day (USD)", [{ key: "revenue", label: "Paid", color: "#FFC857" }], "bar");
    const rank = (title, rows, label, val) => {
      const max = Math.max(1, ...rows.map(r => r[val]));
      return el("div", { className: "pnl" }, el("h3", { textContent: title }), rows.length ? el("ul", { className: "rank" }, rows.map(r =>
        el("li", {}, el("span", { textContent: label(r) }), el("b", { textContent: r[val] }), el("div", { className: "meter" }, el("div", { style: `width:${r[val] / max * 100}%` }))))) : el("p", { className: "hint", textContent: "No data yet." }));
    };
    const grid = el("div", { className: "panels" },
      rank("Top pages", s.top_pages, r => r.path, "views"),
      rank("Visitor countries", s.top_countries, r => (r.country === "??" ? "🌐 Unknown" : `${flag(r.country)} ${byIso[r.country] ? byIso[r.country].name : r.country}`), "visitors"),
      rank("Referrers", s.top_referrers, r => r.ref, "n"),
      rank("Users by plan", s.plans, r => r.plan, "n"));
    view.append(grid);
    view.append(el("div", { className: "pnl" }, el("h3", { textContent: "Recent sign-ups" }), table(["Name", "Email", "Plan", "Joined"], s.recent_signups.map(u =>
      el("tr", {}, td(`${u.first_name} ${u.last_name}`), td(u.email), td(tag(u.plan)), td(fdate(u.created)))))));
  }

  function draw(c, daily, series, mode) {
    const dpr = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; c.width = w * dpr; c.height = h * dpr;
    const g = c.getContext("2d"); g.scale(dpr, dpr);
    const pad = { l: 38, r: 8, t: 8, b: 22 }, iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;
    const max = Math.max(1, ...series.flatMap(s => daily.map(d => d[s.key])));
    const nice = (() => { const p = 10 ** Math.floor(Math.log10(max)); return Math.ceil(max / p) * p; })();
    g.font = "11px Inter"; g.fillStyle = "#A9A4C8"; g.strokeStyle = "#2A2644"; g.lineWidth = 1; g.textAlign = "right";
    for (let i = 0; i <= 4; i++) { const y = pad.t + ih - ih * i / 4; g.beginPath(); g.moveTo(pad.l, y); g.lineTo(w - pad.r, y); g.stroke(); g.fillText(Math.round(nice * i / 4 * 100) / 100, pad.l - 6, y + 4); }
    g.textAlign = "center";
    const step = Math.ceil(daily.length / 7);
    daily.forEach((d, i) => { if (i % step === 0) g.fillText(d.date.slice(5), pad.l + (i + .5) * iw / daily.length, h - 6); });
    series.forEach(s => {
      g.fillStyle = g.strokeStyle = s.color;
      if (mode === "bar") {
        const bw = Math.max(2, iw / daily.length * .7);
        daily.forEach((d, i) => { const v = d[s.key] / nice * ih; g.fillRect(pad.l + (i + .5) * iw / daily.length - bw / 2, pad.t + ih - v, bw, v); });
      } else {
        g.lineWidth = 2.2; g.beginPath();
        daily.forEach((d, i) => { const x = pad.l + (i + .5) * iw / daily.length, y = pad.t + ih - d[s.key] / nice * ih; i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke();
      }
    });
  }

  /* ================= Users / Admins ================= */
  const planSel = (v, id) => { const s = el("select", { id }); Object.entries({ free: "Free", creator: "Creator ($5)", studio: "Studio ($12)", pro: "Pro (custom)" }).forEach(([k, l]) => s.append(el("option", { value: k, textContent: l, selected: k === v }))); return s; };
  const sel = (opts, v, id) => { const s = el("select", { id }); opts.forEach(o => s.append(el("option", { value: o, textContent: o.replace("_", " "), selected: o === v }))); return s; };
  const field = (label, input) => el("div", {}, el("label", { textContent: label, htmlFor: input.id }), input);
  const inp = (id, v = "", type = "text") => el("input", { id, value: v ?? "", type, autocomplete: "off" });

  function userForm(u, { create = false, forceRole } = {}) {
    const f = {
      first_name: inp("f_fn", u.first_name), last_name: inp("f_ln", u.last_name), email: inp("f_em", u.email, "email"),
      ext: el("select", { id: "f_ext" }), phone: inp("f_ph", u.phone, "tel"),
      role: sel(["user", "admin"], forceRole || u.role || "user", "f_role"), status: sel(["active", "suspended"], u.status || "active", "f_st"),
      plan: planSel(u.plan || "free", "f_plan"), pstatus: sel(["active", "canceled", "past_due"], u.plan_status || "active", "f_ps"),
      renews: inp("f_rn", ymd(u.plan_renews), "date"), minutes: inp("f_min", u.custom_minutes || "", "number"), pw: inp("f_pw", "", "text"),
    };
    COUNTRIES.slice().sort((a, b) => a.name.localeCompare(b.name)).forEach(c => { const o = el("option", { value: c.dial, textContent: `${flag(c.iso)} ${c.name} (${c.dial})` }); o.dataset.iso = c.iso; f.ext.append(o); });
    const pre = [...f.ext.options].find(o => u.country && o.dataset.iso === u.country && o.value === u.phone_ext) || [...f.ext.options].find(o => o.value === (u.phone_ext || "+1"));
    if (pre) pre.selected = true;
    f.pw.placeholder = create ? "Required, 8+ characters" : "Leave blank to keep current";
    const phoneRow = el("div", { className: "grid2" }, field("Country code", f.ext), field("Phone", f.phone));
    const form = el("div", {}, el("div", { className: "grid2" }, field("First name", f.first_name), field("Last name", f.last_name)),
      field("Email", f.email), phoneRow,
      el("div", { className: "grid2" }, field("Role", f.role), field("Account status", f.status)));
    if (!create) form.append(el("div", { className: "grid2" }, field("Plan", f.plan), field("Plan status", f.pstatus)),
      el("div", { className: "grid2" }, field("Plan renews / expires", f.renews), field("Custom minutes / month", f.minutes)));
    form.append(field(create ? "Password" : "Reset password", f.pw));
    const read = () => {
      const o = { first_name: f.first_name.value, last_name: f.last_name.value, email: f.email.value, phone_ext: f.ext.value, phone: f.phone.value,
        role: f.role.value, status: f.status.value, country: f.ext.selectedOptions[0].dataset.iso };
      if (!create) Object.assign(o, { plan: f.plan.value, plan_status: f.pstatus.value, plan_renews: f.renews.value ? Math.floor(new Date(f.renews.value + "T23:59:59Z") / 1000) : 0, custom_minutes: +f.minutes.value || 0 });
      if (f.pw.value) o.password = f.pw.value;
      return o;
    };
    return { form, read };
  }

  function editUser(u, reload) {
    const { form, read } = userForm(u);
    const m = modal({ title: `Edit ${u.first_name} ${u.last_name}`, body: form, actions: [] });
    m.box.classList.add("wide");
    m.box.querySelector(".modal-actions").append(el("button", { className: "btn btn-ghost", textContent: "Cancel", onclick: m.close }),
      el("button", { className: "btn btn-primary", textContent: "Save changes", onclick: () => guard(async () => { await api(`/api/admin/users/${u.id}`, { method: "PATCH", json: read() }); m.close(); toast("User updated"); reload(); }) }));
  }
  function addUser(role, reload) {
    const { form, read } = userForm({ phone_ext: "+1" }, { create: true, forceRole: role });
    const m = modal({ title: role === "admin" ? "Add admin" : "Add user", body: form, actions: [] }); m.box.classList.add("wide");
    m.box.querySelector(".modal-actions").append(el("button", { className: "btn btn-ghost", textContent: "Cancel", onclick: m.close }),
      el("button", { className: "btn btn-primary", textContent: "Create", onclick: () => guard(async () => { await api("/api/admin/users", { json: read() }); m.close(); toast("Created"); reload(); }) }));
  }
  function delUser(u, reload) {
    modal({ title: "Delete this user?", body: `${u.first_name} ${u.last_name} (${u.email}) will be removed permanently. Their transaction history is kept.`,
      actions: [{ label: "Cancel" }, { label: "Delete user", primary: true, onClick: () => guard(async () => { await api(`/api/admin/users/${u.id}`, { method: "DELETE" }); toast("User deleted"); reload(); }) }] });
  }

  async function usersView(role) {
    const st = { page: 1, q: "", plan: "", status: "" };
    const title = role === "admin" ? "Admins" : "Users";
    const box = el("div"); view.replaceChildren(...head(title, role === "admin" ? "People who can access this dashboard." : "Everyone with a Musego account. Edit, suspend or delete."), box);
    async function load() {
      const qs = new URLSearchParams({ role, q: st.q, plan: st.plan, status: st.status, page: st.page, per: 25 });
      const d = await guard(() => api("/api/admin/users?" + qs)); if (!d) return;
      const search = el("input", { type: "search", placeholder: "Search name, email or phone", value: st.q, "aria-label": "Search" });
      search.oninput = debounce(() => { st.q = search.value; st.page = 1; load(); });
      const mk = (key, opts, label) => { const s = el("select", { "aria-label": label }, el("option", { value: "", textContent: label })); opts.forEach(o => s.append(el("option", { value: o, textContent: o, selected: st[key] === o }))); s.onchange = () => { st[key] = s.value; st.page = 1; load(); }; return s; };
      const bar = el("div", { className: "tools" }, search);
      if (role !== "admin") bar.append(mk("plan", ["free", "creator", "studio", "pro"], "All plans"));
      bar.append(mk("status", ["active", "suspended"], "Any status"), el("span", { className: "grow" }), el("button", { className: "btn btn-primary btn-sm", textContent: role === "admin" ? "+ Add admin" : "+ Add user", onclick: () => addUser(role, load) }));
      const rows = d.rows.map(u => el("tr", {},
        td(el("div", { className: "who" }, el("b", { textContent: `${u.first_name} ${u.last_name}` }), el("small", { textContent: u.email }))),
        td(`${u.phone_ext} ${u.phone}`), td(el("span", { className: "tag " + (u.role === "admin" ? "admin" : ""), textContent: u.role })),
        td(tag(u.plan)), td(tag(u.status)), td(`${u.used_min} min`, "muted"), td(fdate(u.created), "muted"), td(ftime(u.last_login), "muted"),
        td(el("div", { className: "rowact" }, el("button", { className: "btn btn-ghost", textContent: "Edit", onclick: () => editUser(u, load) }),
          el("button", { className: "btn btn-danger", textContent: "Delete", onclick: () => delUser(u, load) })))));
      box.replaceChildren(bar, table(["User", "Phone", "Role", "Plan", "Status", "Used", "Joined", "Last login", ""], rows), pager(st, d.total, d.per, load));
      const s2 = box.querySelector("input[type=search]"); if (document.activeElement === document.body) { s2.focus(); s2.setSelectionRange(s2.value.length, s2.value.length); }
    }
    load();
  }

  /* ================= Subscriptions ================= */
  async function subs() {
    const st = { page: 1, q: "", plan: "", status: "" };
    const box = el("div"); view.replaceChildren(...head("Subscriptions", "Change plans, renew, or cancel. Pro and custom limits are set here."), box);
    async function load() {
      const qs = new URLSearchParams({ role: "", q: st.q, plan: st.plan, status: st.status, page: st.page, per: 25 });
      const [d, s] = await Promise.all([guard(() => api("/api/admin/users?" + qs)), guard(() => api("/api/admin/stats?days=7"))]); if (!d || !s) return;
      const search = el("input", { type: "search", placeholder: "Search user", value: st.q });
      search.oninput = debounce(() => { st.q = search.value; st.page = 1; load(); });
      const ps = el("select", {}, el("option", { value: "", textContent: "All plans" }), ["free", "creator", "studio", "pro"].map(p => el("option", { value: p, textContent: p, selected: st.plan === p })));
      ps.onchange = () => { st.plan = ps.value; st.page = 1; load(); };
      const kp = (l, v) => el("div", { className: "kpi" }, el("span", { textContent: l }), el("b", { textContent: v }));
      const counts = Object.fromEntries(s.plans.map(p => [p.plan, p.n]));
      const rows = d.rows.map(u => el("tr", {},
        td(el("div", { className: "who" }, el("b", { textContent: `${u.first_name} ${u.last_name}` }), el("small", { textContent: u.email }))),
        td(tag(u.plan)), td(tag(u.plan_status)), td(u.plan === "free" ? "—" : fdate(u.plan_renews), "muted"),
        td(u.custom_minutes ? `${u.custom_minutes} (custom)` : "default", "muted"), td(`${u.used_min} min`, "muted"),
        td(el("div", { className: "rowact" }, el("button", { className: "btn btn-ghost", textContent: "Change plan", onclick: () => subModal(u, "set", load) }),
          u.plan !== "free" ? el("button", { className: "btn btn-ghost", textContent: "Renew", onclick: () => subModal(u, "renew", load) }) : "",
          u.plan !== "free" ? el("button", { className: "btn btn-danger", textContent: "Cancel", onclick: () => subModal(u, "cancel", load) }) : ""))));
      box.replaceChildren(el("div", { className: "kpis" }, kp("MRR", money(s.totals.mrr)), kp("Paying users", s.totals.paid_users), kp("Free", counts.free || 0), kp("Creator", counts.creator || 0), kp("Studio", counts.studio || 0), kp("Pro", counts.pro || 0)),
        el("div", { className: "tools" }, search, ps), table(["User", "Plan", "Plan status", "Renews / expires", "Minutes limit", "Used", ""], rows), pager(st, d.total, d.per, load));
    }
    load();
  }
  function subModal(u, action, reload) {
    const plan = planSel(u.plan, "s_plan"), days = inp("s_days", 30, "number"), charge = el("input", { type: "checkbox", id: "s_charge", checked: action === "set" });
    const body = el("div");
    if (action === "cancel") body.append(el("p", { textContent: `${u.first_name} moves to the Free plan immediately. A cancellation is logged in transactions.` }));
    else {
      if (action === "set") body.append(field("Plan", plan));
      body.append(field("Days to add", days), el("label", { className: "chk" }, charge, "Record a paid transaction for this plan"));
    }
    const title = { set: "Change plan", renew: "Renew subscription", cancel: "Cancel subscription" }[action];
    const m = modal({ title: `${title} — ${u.first_name} ${u.last_name}`, body, actions: [] });
    m.box.querySelector(".modal-actions").append(el("button", { className: "btn btn-ghost", textContent: "Close", onclick: m.close }),
      el("button", { className: "btn btn-primary", textContent: "Apply", onclick: () => guard(async () => { await api(`/api/admin/users/${u.id}/subscription`, { json: { action, plan: plan.value, days: +days.value || 30, charge: charge.checked } }); m.close(); toast("Subscription updated"); reload(); }) }));
  }

  /* ================= Transactions ================= */
  async function txns() {
    const st = { page: 1, q: "", status: "" };
    const box = el("div"); view.replaceChildren(...head("Transactions", "Every payment, refund and cancellation, with totals converted to USD. Paystack handles NGN; PayPal handles everyone else."), box);
    async function load() {
      const d = await guard(() => api("/api/admin/transactions?" + new URLSearchParams({ q: st.q, status: st.status, page: st.page, per: 25 }))); if (!d) return;
      const search = el("input", { type: "search", placeholder: "Search email, reference or note", value: st.q });
      search.oninput = debounce(() => { st.q = search.value; st.page = 1; load(); });
      const ss = el("select", {}, el("option", { value: "", textContent: "Any status" }), ["paid", "pending", "failed", "refunded", "canceled"].map(p => el("option", { value: p, textContent: p, selected: st.status === p })));
      ss.onchange = () => { st.status = ss.value; st.page = 1; load(); };
      const kp = (l, v) => el("div", { className: "kpi" }, el("span", { textContent: l }), el("b", { textContent: v }));
      const rows = d.rows.map(t => el("tr", {},
        td(ftime(t.created), "muted"), td(t.reference, "muted"),
        td(el("div", { className: "who" }, el("b", { textContent: t.first_name ? `${t.first_name} ${t.last_name}` : "Deleted user" }), el("small", { textContent: t.user_email || "" }))),
        td(t.plan || "—"), td(minor(t.amount_cents, t.currency)), td(tag(t.status)), td(t.provider || "—", "muted"), td(t.note || "", "muted"),
        td(el("div", { className: "rowact" }, el("button", { className: "btn btn-ghost", textContent: "Edit", onclick: () => editTxn(t, load) }),
          el("button", { className: "btn btn-danger", textContent: "Delete", onclick: () => modal({ title: "Delete transaction?", body: `${t.reference} will be removed from the ledger.`, actions: [{ label: "Cancel" }, { label: "Delete", primary: true, onClick: () => guard(async () => { await api(`/api/admin/transactions/${t.id}`, { method: "DELETE" }); toast("Deleted"); load(); }) }] }) })))));
      box.replaceChildren(el("div", { className: "kpis" }, kp("Paid (filtered)", cents(d.paid_cents)), kp("Refunded (filtered)", cents(d.refunded_cents)), kp("Matching rows", d.total)),
        el("div", { className: "tools" }, search, ss, el("span", { className: "grow" }), el("button", { className: "btn btn-primary btn-sm", textContent: "+ Add transaction", onclick: () => addTxn(load) })),
        table(["Date", "Reference", "User", "Plan", "Amount", "Status", "Provider", "Note", ""], rows), pager(st, d.total, 25, load));
    }
    load();
  }
  function editTxn(t, reload) {
    const status = sel(["paid", "pending", "failed", "refunded", "canceled"], t.status, "t_s"), amt = inp("t_a", (t.amount_cents / 10 ** (Intl.NumberFormat(undefined, { style: "currency", currency: t.currency || "USD" }).resolvedOptions().maximumFractionDigits)).toFixed(2), "number"), note = inp("t_n", t.note || "");
    amt.step = "0.01";
    const m = modal({ title: `Edit ${t.reference}`, body: el("div", {}, field("Status", status), field("Amount (" + (t.currency || "USD") + ")", amt), field("Note", note)), actions: [] });
    m.box.querySelector(".modal-actions").append(el("button", { className: "btn btn-ghost", textContent: "Cancel", onclick: m.close }),
      el("button", { className: "btn btn-primary", textContent: "Save", onclick: () => guard(async () => { await api(`/api/admin/transactions/${t.id}`, { method: "PATCH", json: { status: status.value, amount: +amt.value, note: note.value } }); m.close(); toast("Saved"); reload(); }) }));
  }
  async function addTxn(reload) {
    const uid = inp("n_u", "", "number"), plan = planSel("creator", "n_p"), amt = inp("n_a", "5.00", "number"), status = sel(["paid", "pending", "failed", "refunded"], "paid", "n_s"), note = inp("n_n", "");
    uid.placeholder = "User ID (see Users tab)"; amt.step = "0.01";
    const m = modal({ title: "Add transaction", body: el("div", {}, field("User ID", uid), field("Plan", plan), field("Amount (USD)", amt), field("Status", status), field("Note", note)), actions: [] });
    m.box.querySelector(".modal-actions").append(el("button", { className: "btn btn-ghost", textContent: "Cancel", onclick: m.close }),
      el("button", { className: "btn btn-primary", textContent: "Add", onclick: () => guard(async () => { await api("/api/admin/transactions", { json: { user_id: +uid.value, plan: plan.value, amount: +amt.value, status: status.value, note: note.value } }); m.close(); toast("Added"); reload(); }) }));
  }

  /* ================= Leads ================= */
  async function leads() {
    view.replaceChildren(...head("Pro enquiries", "Messages from the Contact sales form."));
    const d = await guard(() => api("/api/admin/leads")); if (!d) return;
    view.append(table(["Date", "Name", "Email", "Company", "Message"], d.map(l => el("tr", {}, td(ftime(l.created), "muted"), td(l.name), td(el("a", { href: "mailto:" + l.email, textContent: l.email })), td(l.company || "—", "muted"), el("td", { style: "white-space:normal;min-width:260px", textContent: l.message || "" })))));
  }


  /* ================= Notifications ================= */
  async function pollUnread(first) {
    try {
      const d = await api("/api/admin/notifications?unread=1&limit=5");
      const changed = d.unread !== unread.n || d.tickets_waiting !== unread.t;
      if (!first && d.unread > unread.n) toast(`${d.unread - unread.n} new notification${d.unread - unread.n > 1 ? "s" : ""}: ${d.rows[0] ? d.rows[0].title : ""}`);
      unread = { n: d.unread, t: d.tickets_waiting };
      document.title = (d.unread ? `(${d.unread}) ` : "") + "Admin — Musego";
      if (changed) nav();
    } catch {}
  }
  async function notifs() {
    const box = el("div"); view.replaceChildren(...head("Notifications", "Sign-ups, payments, tickets, enquiries and site-down alerts."), box);
    const d = await guard(() => api("/api/admin/notifications")); if (!d) return;
    const bar = el("div", { className: "tools" },
      el("button", { className: "btn btn-ghost btn-sm", textContent: "Mark all read", onclick: () => guard(async () => { await api("/api/admin/notifications/read", { json: {} }); await pollUnread(true); notifs(); }) }),
      el("button", { className: "btn btn-ghost btn-sm", textContent: "Clear read", onclick: () => guard(async () => { await api("/api/admin/notifications", { method: "DELETE" }); notifs(); }) }));
    const list = d.rows.length ? d.rows.map(n => {
      const row = el("div", { className: "note-row" + (n.is_read ? "" : " unread") }, el("i", { className: "lv " + (n.level || "") }),
        el("div", { className: "nb" }, el("b", { textContent: n.title }), el("small", { textContent: n.body || "" }), el("small", { textContent: ftime(n.created) })));
      row.style.cursor = n.link ? "pointer" : "default";
      row.onclick = async () => {
        if (!n.is_read) { await api("/api/admin/notifications/read", { json: { ids: [n.id] } }); pollUnread(true); }
        if (n.link && n.link.startsWith("/admin#")) { const [k, id] = n.link.slice(7).split("/"); current = k; openTicket = id || null; location.hash = k; nav(); render(); } else notifs();
      };
      return row;
    }) : [el("p", { className: "hint", textContent: "Nothing yet." })];
    box.replaceChildren(bar, ...list);
  }

  /* ================= Support tickets ================= */
  async function tickets() {
    if (openTicket) return ticketView(openTicket);
    const st = { page: 1, q: "", status: "" };
    const box = el("div"); view.replaceChildren(...head("Support tickets", "Answer customers here. They're also emailed your reply."), box);
    async function load() {
      const d = await guard(() => api("/api/admin/tickets?" + new URLSearchParams({ q: st.q, status: st.status, page: st.page, per: 25 }))); if (!d) return;
      const search = el("input", { type: "search", placeholder: "Search subject, name or email", value: st.q });
      search.oninput = debounce(() => { st.q = search.value; st.page = 1; load(); });
      const ss = el("select", {}, el("option", { value: "", textContent: `All (${Object.values(d.counts).reduce((a, b) => a + b, 0)})` }), ["open", "answered", "closed"].map(p => el("option", { value: p, textContent: `${p} (${d.counts[p] || 0})`, selected: st.status === p })));
      ss.onchange = () => { st.status = ss.value; st.page = 1; load(); };
      const rows = d.rows.map(t => el("tr", { style: "cursor:pointer", onclick: () => { openTicket = String(t.id); location.hash = "tickets/" + t.id; tickets(); } },
        td(t.admin_unread ? el("b", { textContent: "● #" + t.id }) : "#" + t.id), td(el("div", { className: "who" }, el("b", { textContent: t.subject }), el("small", { textContent: `${t.name} · ${t.email}` }))),
        td(t.category, "muted"), td(tag(t.status)), td(ftime(t.updated), "muted")));
      box.replaceChildren(el("div", { className: "tools" }, search, ss), table(["#", "Ticket", "Category", "Status", "Updated"], rows), pager(st, d.total, d.per, load));
    }
    load();
  }
  async function ticketView(id) {
    const d = await guard(() => api("/api/admin/tickets/" + id)); if (!d) return;
    pollUnread(true);
    const ta = el("textarea", { rows: 5, placeholder: "Write your reply. It's emailed to the customer and shown in their account." });
    const status = sel(["answered", "open", "closed"], "answered", "r_status");
    const send = el("button", { className: "btn btn-primary", textContent: "Send reply", onclick: () => guard(async () => { if (!ta.value.trim()) return toast("Write a reply first", true); await api(`/api/admin/tickets/${id}/reply`, { json: { body: ta.value, status: status.value } }); toast("Reply sent"); ticketView(id); }) });
    view.replaceChildren(el("button", { className: "btn btn-ghost btn-sm", textContent: "‹ All tickets", onclick: () => { openTicket = null; location.hash = "tickets"; tickets(); } }),
      ...head(`#${d.id} · ${d.subject}`, `${d.name} · ${d.email} · ${d.category} · ${d.status}`),
      el("div", { className: "tkthread" }, d.messages.map(m => el("div", { className: "bub " + m.author }, el("small", { textContent: `${m.author_name || m.author} · ${ftime(m.created)}` }), el("p", { textContent: m.body })))),
      el("div", { className: "pnl" }, el("h3", { textContent: "Reply" }), ta, el("div", { className: "tools" }, field("Set status", status), send,
        el("button", { className: "btn btn-danger btn-sm", textContent: "Delete ticket", onclick: () => modal({ title: "Delete this ticket?", body: "The whole conversation is removed.", actions: [{ label: "Cancel" }, { label: "Delete", primary: true, onClick: () => guard(async () => { await api("/api/admin/tickets/" + id, { method: "DELETE" }); openTicket = null; location.hash = "tickets"; tickets(); }) }] }) }))));
  }

  /* ================= boot ================= */
  (async () => {
    const m = await me(true); me_ = m.user;
    if (!m.user) return location.replace("/login?next=/admin");
    if (m.user.role !== "admin") { view.replaceChildren(...head("Admins only", "Your account doesn't have access to this page.")); return; }
    await pollUnread(true); nav(); render(); setInterval(() => pollUnread(false), 30000);
  })();
})();
