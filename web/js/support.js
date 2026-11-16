(() => {
  const { $, el, api, me } = Musego;
  const ftime = t => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  const msg = (t, ok) => { const m = $("#tMsg"); m.textContent = t; m.className = "form-msg " + (ok ? "ok" : "err"); };
  let user = null;

  async function list() {
    const box = $("#tList");
    if (!user) { box.innerHTML = '<p class="hint-sm">Guests can send a ticket; we will answer by email. <a href="/login?next=/support">Log in</a> to follow replies here.</p>'; return; }
    const rows = await api("/api/tickets");
    box.replaceChildren(...(rows.length ? rows.map(t => el("button", { className: "tk", onclick: () => open(t.id) },
      el("b", { textContent: t.subject }), el("span", { className: "tag " + t.status, textContent: t.status }),
      t.user_unread ? el("span", { className: "dot", textContent: "new reply" }) : "", el("small", { textContent: ftime(t.updated) }))) : [el("p", { className: "hint-sm", textContent: "No tickets yet." })]));
  }

  async function open(id) {
    const t = await api("/api/tickets/" + id), box = $("#thread"); box.hidden = false;
    box.replaceChildren(el("h3", { textContent: `#${t.id} · ${t.subject}` }),
      ...t.messages.map(m => el("div", { className: "bubble " + m.author }, el("small", { textContent: `${m.author === "admin" ? "Musego support" : "You"} · ${ftime(m.created)}` }), el("p", { textContent: m.body }))));
    if (t.status !== "closed") {
      const ta = el("textarea", { rows: 3, placeholder: "Write a reply…" });
      box.append(ta, el("div", { className: "acts" },
        el("button", { className: "btn btn-primary btn-sm", textContent: "Send reply", onclick: async () => { if (!ta.value.trim()) return; await api(`/api/tickets/${id}/reply`, { json: { body: ta.value } }); open(id); list(); } }),
        el("button", { className: "btn btn-ghost btn-sm", textContent: "Close ticket", onclick: async () => { await api(`/api/tickets/${id}/close`, { method: "POST" }); open(id); list(); } })));
    } else box.append(el("p", { className: "hint-sm", textContent: "This ticket is closed. Start a new one if you need more help." }));
    box.scrollIntoView({ behavior: "smooth" });
    Musego.me(true).then(() => Musego.renderNav());
  }

  $("#tForm").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)), b = e.target.querySelector("button"); b.disabled = true;
    try {
      const r = await api("/api/tickets", { json: f }); msg(`Ticket #${r.id} sent. ${r.guest ? "We'll reply by email." : "You'll see our reply below."}`, true);
      e.target.reset(); list(); if (!r.guest) open(r.id);
    } catch (err) { msg(err.message); } b.disabled = false;
  };

  (async () => {
    user = (await me()).user;
    $("#guestFields").hidden = !!user;
    if (!user) document.querySelectorAll("#guestFields input").forEach(i => i.required = true);
    list();
    const id = new URLSearchParams(location.search).get("t"); if (id && user) open(id);
  })();
})();
