(() => {
  const { el, api, modal } = Musego;

  document.querySelectorAll("canvas[data-wave]").forEach((c, i) => {
    const dpr = window.devicePixelRatio || 1, w = c.clientWidth || 300, h = 34;
    c.width = w * dpr; c.height = h * dpr;
    const g = c.getContext("2d"); g.scale(dpr, dpr);
    g.fillStyle = getComputedStyle(c.parentElement).getPropertyValue("--c");
    let s = 7 + i * 13; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
    for (let x = 0; x < w; x += 4) {
      const env = 0.35 + 0.65 * Math.abs(Math.sin(x / (30 + i * 9) + i));
      const a = Math.max(2, rnd() * h * env);
      g.fillRect(x, (h - a) / 2, 2.4, a);
    }
  });

  // subscribed accounts don't see the pricing section: their plan lives in the account page
  Musego.me().then(({ user }) => {
    if (!Musego.isSubscribed(user)) return;
    const sec = document.getElementById("pricing"); if (sec) sec.remove();
    document.querySelectorAll('a[href="#pricing"], a[href="/#pricing"]').forEach(a => { a.href = "/account"; if (/pric|plan|upgrade/i.test(a.textContent)) a.textContent = "My account"; });
  });

  // geo-priced plans: local currency, monthly or yearly, plus Paystack (Nigeria) or PayPal (everywhere else)
  let period = "month", Q = null;
  const paintPrices = () => {
    if (!Q) return; const q = Q, yr = period === "year";
    document.querySelectorAll("[data-price]").forEach(n => {
      const k = n.dataset.price; n.textContent = Musego.money(yr ? q.yearly[k] : q.prices[k], q.currency, q.exp);
    });
    document.querySelectorAll("[data-per]").forEach(n => n.textContent = yr ? "/yr" : "/mo");
    document.querySelectorAll("[data-approx]").forEach(n => {
      const k = n.dataset.approx;
      n.textContent = q.display ? `≈ ${Musego.money((yr ? q.display.yearly : q.display.prices)[k], q.display.currency, q.display.exp)} · charged in ${q.currency}` : "";
    });
    document.querySelectorAll("[data-ynote]").forEach(n => {
      const k = n.dataset.ynote; n.hidden = !yr;
      n.textContent = yr ? `${q.yearly_off[k]}% off · just ${Musego.money(Math.round(q.yearly[k] / 12), q.currency, q.exp)}/mo` : "";
    });
    document.querySelectorAll("[data-go]").forEach(a => a.href = `/checkout?plan=${a.dataset.go}${yr ? "&period=year" : ""}`);
    document.querySelectorAll(".bill").forEach(b => { const on = b.dataset.period === period; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
  };
  document.querySelectorAll(".bill").forEach(b => b.onclick = () => { period = b.dataset.period; paintPrices(); });
  Musego.pricing().then(q => {
    Q = q; paintPrices();
    const s = document.getElementById("priceSub");
    if (s) s.textContent = q.provider === "paystack" ? `Prices in ${q.currency}. Pay securely with Paystack. Yearly plans save 15–20%.` : "Prices in your local currency where PayPal supports it. Pay securely with PayPal. Yearly plans save 15–20%.";
  });

  // Pro plan: contact sales
  document.getElementById("contactBtn").onclick = () => {
    const f = el("form", { className: "form compact" },
      el("input", { name: "name", placeholder: "Your name", required: true, autocomplete: "name" }),
      el("input", { name: "email", type: "email", placeholder: "Work email", required: true, autocomplete: "email" }),
      el("input", { name: "company", placeholder: "Company (optional)", autocomplete: "organization" }),
      el("textarea", { name: "message", rows: 3, placeholder: "How many minutes a month do you need? Anything else?" }),
      el("p", { className: "form-msg", role: "status" }),
      el("button", { className: "btn btn-primary btn-block", textContent: "Send enquiry" }));
    const m = modal({ title: "Talk to us about Pro", body: f });
    f.onsubmit = async e => {
      e.preventDefault(); const msg = f.querySelector(".form-msg");
      try { await api("/api/contact", { json: Object.fromEntries(new FormData(f)) }); f.innerHTML = "<p>Thanks! We'll get back to you by email shortly.</p>"; }
      catch (err) { msg.textContent = err.message; msg.className = "form-msg err"; }
    };
  };
})();
