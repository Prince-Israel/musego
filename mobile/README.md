# Musego mobile apps (Android + iOS)

Native wrappers (Capacitor) that open the Musego site full-screen, with a native splash screen, icon and offline page.
The apps load your live site, so web updates reach the apps without a store release.

## Before you publish
1. **Host the site on HTTPS** and point the apps at it: `./set-url.sh https://your-domain.com`
   (during development they load `http://localhost:8000`).
2. Set the same domain in `store/LISTING.md` (support, privacy and terms URLs).
3. **Store billing rules:** Apple (guideline 3.1.1) and Google Play require their own in-app purchase systems for digital subscriptions.
   Paystack/PayPal are not allowed for that inside the apps, so the apps hide pricing and checkout (the site marks the app with `MusegoApp` in the user agent, and `common.js`/`style.css` hide those links). Users upgrade on the website.
   If you later want in-app purchases you must add Apple In-App Purchase and Google Play Billing.
4. **Apple guideline 4.2** (minimum functionality) can reject "website in an app" submissions. The Studio is a real tool, but describe it as such in review notes (`store/LISTING.md`).

## Android
- Debug build (already built): `android/app/build/outputs/apk/debug/app-debug.apk`
  Emulator: `adb reverse tcp:8000 tcp:8000 && adb install -r app-debug.apk`
- Release bundle for Play Console: `./build-android-release.sh` (creates your upload keystore on first run; keep it and its password safe).
- Open in Android Studio: `npx cap open android`.

## iOS
- Needs a Mac with Xcode and an Apple Developer account ($99/year).
- `npx cap open ios` → select the **App** target → Signing & Capabilities → choose your Team → Product → Archive → Distribute App → App Store Connect.
- Bundle ID `com.musego.app`; change it in `capacitor.config.json` and Xcode if it's taken.

## Store artwork
Everything is in `store/` (see `store/LISTING.md`). Regenerate screenshots against your live site with
`python store/make-screenshots.py https://your-domain.com`.
