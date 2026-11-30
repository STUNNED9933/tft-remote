# TFT Remote

**Accept your Teamfight Tactics queue from your phone.** Queue up, walk away, and your phone rings with an **ACCEPT** button when the game is found, even when it's locked. You can also let it accept automatically.

## ⬇️ Download

### 1. On your PC
**[Download TFTRemote.exe](https://github.com/STUNNED9933/tft-remote/releases/latest/download/TFTRemote.exe)** and open it.

- **"Windows protected your PC"?** Click **More info → Run anyway** (the app isn't code-signed).
- **Windows Firewall pops up?** Click **Allow**.

### 2. On your phone (Android)
Point your phone's **camera** at the QR code on your PC, then:
1. Tap **Download the app** → **Install**
2. Tap **Open TFT Remote**. Done! Your phone remembers your PC from now on.

**iPhone?** Scanning the QR code gives you a web version instead (keep the page open to get alerts).

## How to use it
- Leave TFT Remote open on your PC, queue up in TFT, and walk away.
- Your phone rings when the queue pops. Tap **ACCEPT** on the notification.
- Or turn on **Auto-accept**, on the phone or the PC, and it accepts by itself.
- **Keep your PC screen on and unlocked** while queuing. TFT Remote watches the screen for the Accept button. (Settings → System → Power → Screen timeout: Never.)

## Phone can't connect?
- The phone must be on the **same Wi-Fi** as the PC (not mobile data, not a guest network).
- On the PC, click **Phone can't connect?** → **Yes** to fix the firewall.
- If the PC's IP address changes, the phone app finds it again by itself.

---

### For developers
- `pc/`: Python + Tkinter PC app (`app.py` is the UI, `tft_core.py` does the screen matching, clicking, phone server and discovery). Run it with `pip install mss numpy opencv-python-headless qrcode pillow`, then `python pc/app.py`.
- `android/`: Java Android app (minSdk 26), with no AndroidX UI. It uses Google's code scanner for the QR code.
- Every push to `main` runs `.github/workflows/build.yml`. That builds the APK, bundles it into the EXE, and publishes both as the latest Release.
- `android/app/tftremote.keystore` signs the APK, so new versions install as updates. Its password is in `build.gradle`. That's fine for a friends-only app, but anyone with the repo could sign an APK as this app.
- The PC app only reacts to the Accept button inside the TFT client window (`TFTClient*.exe`) when TFT is actually what's showing there.
