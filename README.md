# Musego

AI stem splitter, voice cleaner, echo/reverb remover, mix & master, and voice cloner.

    ./run.sh          # then open http://localhost:8000

## Layout
- `web/` – static site (HTML/CSS/vanilla JS, multitrack mute/solo player) and brand assets in `web/assets/` (logo, mark, favicon, OG image)
- `server/` – FastAPI app (`app.py`), DSP (`dsp.py`), stem separation (`separate.py`), voice cloning (`clone.py`)

## Engines: what works out of the box vs. what needs models
| Feature | Out of the box | Studio quality |
|---|---|---|
| Voice cleaning (noise, hum, rumble, plosives, de-ess, clicks) | Full DSP, no models | – |
| Echo / reverb removal | Spectral DSP | – |
| Mix & master | Full DSP | – |
| Stem splitting | **Lite** mode (harmonic/percussive + stereo field; rough) | `pip install demucs` → 6 stems (vocals, drums, bass, guitar, piano, other) |
| Lead / backing vocal | Mid/side heuristic | `pip install "audio-separator[cpu]"` (karaoke model) |
| Background-music removal | Lite mode | Demucs |
| Voice cloner | Tone matching only | Set `MUSEGO_CLONE_CMD` to an RVC / Seed-VC / OpenVoice command using `{src} {ref} {out}` |
| MP3 export, odd formats | WAV only | `brew install ffmpeg` |

The Studio shows an **AI ENGINE / LITE MODE** badge so users know which is active.

## Config (env vars)
`PORT`, `MUSEGO_MAX_MB` (default 200), `MUSEGO_WORKERS` (default 2), `MUSEGO_DATA`, `MUSEGO_CLONE_CMD`.
Jobs and files are deleted after 1 hour.

## Before going public
- Add auth, rate limits and real billing (pricing section is placeholder).
- Run Demucs on a GPU worker/queue instead of in-process.
- Keep the voice-clone consent gate; consider logging consent.

## Accounts, plans and admin
- Pages: `/` landing, `/studio`, `/signup`, `/login`, `/account`, `/checkout`, `/admin`.
- Plans: Free $0 (10 min, MP3) · Creator $5 (300 min, WAV, cloner) · Studio $12 (1,500 min, best quality) · Pro custom (contact form → Admin → Pro enquiries).
- Guests use the Free plan (tracked by browser cookie); the Studio prompts them to create an account to upgrade.
- First run creates an admin and prints the credentials in the terminal. Set `MUSEGO_ADMIN_EMAIL` / `MUSEGO_ADMIN_PASSWORD` to choose your own.
- Data lives in `server/data/musego.db` (SQLite).
- **Checkout is in test mode**: it records a paid transaction and activates the plan but charges no card. Replace `checkout()` in `server/accounts.py` with Stripe/Paystack before taking real payments.
- Signup phone extension is pre-selected from the visitor's location (IP lookup via ipwho.is in the browser, falling back to browser language/timezone).

## Payments, support, alerts, SEO (v3)
- **Pricing is geo-based** (`server/pricing.py`). Nigeria pays NGN via **Paystack**; everyone else pays via **PayPal** in their currency where PayPal can charge it (otherwise USD, with the local price shown for reference). Without keys, checkout runs in test mode (no money taken). Set the keys in `.env` (see `.env.example`); the test endpoint turns itself off once a provider has keys. Paystack webhook: `/api/webhooks/paystack`.
- **Support tickets**: `/support` for users, **Admin → Support tickets** to reply (replies are also emailed). **Admin → Notifications** lists sign-ups, payments, tickets, enquiries and downtime.
- **Downtime alerts**: `server/watchdog.py` (started by `run.sh`) emails `ALERT_EMAIL` when `/api/health` fails for 5+ minutes. It needs the `SMTP_*` settings. It can't detect the whole machine being offline: also add an external monitor (UptimeRobot / Better Stack) on `/api/health`.
- **Files**: originals are kept; generated files are deleted 3 days after the last download (`STEM_TTL_DAYS`). Regenerating is free.
- **SEO**: keyword pages, guides, `/sitemap.xml`, `/robots.txt`, JSON-LD. Set `MUSEGO_SITE_URL` to your real domain.

## Release files (`release/`)
- `playstore/`: signed `.aab`, 512 icon, feature graphic, phone + 7" + 10" tablet screenshots (portrait and landscape), `LISTING.md`.
- `musego-directadmin.zip`: site package with `.env`, `passenger_wsgi.py`, `DEPLOY.md` (Musego is Python/FastAPI, so there is no `.next` folder).
- `KEEP-PRIVATE/`: the Android upload keystore and its password file. Back these up; never share them.
