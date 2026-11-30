"""TFT Remote - one-window desktop app: scan the QR with the phone app, done.

Run with `python app.py`, or build TFTRemote.exe with build.bat.
"""

import os
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox

import cv2
import numpy as np
import qrcode
from PIL import Image, ImageGrab, ImageTk

import tft_core as core

# ----------------------------------------------------------------------------
# Look and feel
# ----------------------------------------------------------------------------

BG, SIDE, CARD, LINE = "#0b0f1a", "#101626", "#151b2b", "#232c42"
TEXT, MUTED, GOLD, GREEN, RED, BLUE = "#e8ecf5", "#8a93a8", "#d9a441", "#2fbf71", "#e0525a", "#4c7dff"
FONT = "Segoe UI" if core.IS_WIN else "DejaVu Sans"
F_H1, F_H2, F_BODY, F_SMALL = (FONT, 20, "bold"), (FONT, 13, "bold"), (FONT, 11), (FONT, 9)


CAPTURE_KEY_NAME, CAPTURE_VK = "F9", 0x78


def btn(parent, text, cmd, kind="primary", **kw):
    colors = {"primary": (GOLD, "#1a1306"), "green": (GREEN, "#06170e"),
              "ghost": (CARD, TEXT), "danger": (CARD, RED)}
    bg, fg = colors[kind]
    b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=bg,
                  activeforeground=fg, relief="flat", bd=0, padx=16, pady=8,
                  font=(FONT, 11, "bold"), cursor="hand2", highlightthickness=1,
                  highlightbackground=LINE, **kw)
    return b


def label(parent, text="", font=F_BODY, fg=TEXT, bg=BG, **kw):
    return tk.Label(parent, text=text, font=font, fg=fg, bg=bg, justify="left",
                    anchor="w", **kw)


def para(parent, text, fg=MUTED, bg=BG, width=520):
    return tk.Label(parent, text=text, font=F_BODY, fg=fg, bg=bg, justify="left",
                    anchor="w", wraplength=width)


def card(parent, **kw):
    return tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE, **kw)


def draw_qr(canvas, text, size=230):
    q = qrcode.QRCode(border=2)
    q.add_data(text)
    q.make(fit=True)
    m = q.get_matrix()
    cell = max(1, size // len(m))
    full = cell * len(m)
    canvas.config(width=full, height=full)
    canvas.delete("all")
    canvas.create_rectangle(0, 0, full, full, fill="white", outline="")
    for y, row in enumerate(m):
        for x, v in enumerate(row):
            if v:
                canvas.create_rectangle(x * cell, y * cell, (x + 1) * cell, (y + 1) * cell,
                                        fill="black", outline="")


def to_photo(bgr, max_w, max_h, upscale=True):
    h, w = bgr.shape[:2]
    s = min(max_w / w, max_h / h)
    if not upscale:
        s = min(s, 1.0)
    img = cv2.resize(bgr, (max(1, int(w * s)), max(1, int(h * s))),
                     interpolation=cv2.INTER_NEAREST if s > 1 else cv2.INTER_AREA)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))

# ----------------------------------------------------------------------------
# Snipping window: drag a box around the Accept button
# ----------------------------------------------------------------------------

class Snipper(tk.Toplevel):
    def __init__(self, master, bgr, on_done):
        super().__init__(master, bg=BG)
        self.title("Drag a box around the Accept button")
        self.bgr, self.on_done = bgr, on_done
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        h, w = bgr.shape[:2]
        self.scale = min(sw * 0.92 / w, (sh * 0.80) / h, 1.0)
        self.photo = to_photo(bgr, w * self.scale, h * self.scale, upscale=False)

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=12, pady=8)
        label(top, "Drag a box tightly around the ACCEPT button, then click Use selection.",
              font=F_H2).pack(side="left")
        btn(top, "Cancel", self.destroy, "ghost").pack(side="right")
        self.use_btn = btn(top, "Use selection", self._use, "green", state="disabled")
        self.use_btn.pack(side="right", padx=8)

        self.cv = tk.Canvas(self, width=self.photo.width(), height=self.photo.height(),
                            bg="black", highlightthickness=0, cursor="crosshair")
        self.cv.pack(padx=12, pady=(0, 12))
        self.cv.create_image(0, 0, image=self.photo, anchor="nw")
        self.rect, self.start, self.sel = None, None, None
        self.cv.bind("<ButtonPress-1>", self._down)
        self.cv.bind("<B1-Motion>", self._drag)
        self.cv.bind("<ButtonRelease-1>", self._up)
        self.transient(master)
        self.grab_set()
        self.focus_force()

    def _down(self, e):
        self.start = (e.x, e.y)
        if self.rect:
            self.cv.delete(self.rect)
        self.rect = self.cv.create_rectangle(e.x, e.y, e.x, e.y, outline=GREEN, width=2)

    def _drag(self, e):
        if self.start:
            self.cv.coords(self.rect, *self.start, e.x, e.y)

    def _up(self, e):
        if not self.start:
            return
        x0, y0 = self.start
        x1, y1 = e.x, e.y
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        s = self.scale
        fx0, fy0, fx1, fy1 = int(x0 / s), int(y0 / s), int(x1 / s), int(y1 / s)
        if fx1 - fx0 >= 20 and fy1 - fy0 >= 10:
            self.sel = (fx0, fy0, fx1, fy1)
            self.use_btn.config(state="normal")
        else:
            self.sel = None
            self.use_btn.config(state="disabled")

    def _use(self):
        x0, y0, x1, y1 = self.sel
        crop = self.bgr[y0:y1, x0:x1].copy()
        self.destroy()
        self.on_done(crop)

# ----------------------------------------------------------------------------
# Button picture dialog (rarely needed: a picture is built in)
# ----------------------------------------------------------------------------

class ButtonDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app, bg=BG)
        self.app = app
        self.title("Accept button picture")
        self.resizable(False, False)
        self.transient(app)
        self._photo = None
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(padx=24, pady=20)
        self.draw()

    def draw(self):
        for w in self.body.winfo_children():
            w.destroy()
        b = self.body
        label(b, "Accept button picture", font=F_H2).pack(anchor="w")
        para(b, "TFT Remote finds the Accept button by its picture. One is built in, so you "
                "only need this if your button looks different (another language, for example).",
             width=440).pack(anchor="w", pady=(6, 12))
        src = core.template_source()
        if src:
            path = core.load_templates()[0][0]
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
            self._photo = to_photo(img, 220, 70)
            tk.Label(b, image=self._photo, bg=BG).pack(anchor="w")
            label(b, "Using: " + ("built-in picture" if src == "builtin" else "your own picture"),
                  fg=GREEN, font=F_SMALL).pack(anchor="w", pady=(4, 12))
        para(b, f"To capture your own: click Start capture, queue up in TFT, and press "
                f"{CAPTURE_KEY_NAME} when the queue pops. Then drag a box around the button.",
             fg=TEXT, width=440).pack(anchor="w")
        row = tk.Frame(b, bg=BG)
        row.pack(anchor="w", pady=12)
        self.cap_status = label(b, "", fg=GOLD, font=F_SMALL)
        btn(row, "Start capture", self.arm).pack(side="left")
        btn(row, "Open screenshot…", self.from_file, "ghost").pack(side="left", padx=6)
        btn(row, "Paste screenshot", self.from_clipboard, "ghost").pack(side="left")
        self.cap_status.pack(anchor="w")
        if src == "custom" and core.glob.glob(os.path.join(core.BUNDLE_DIR, "assets", "accept*.png")):
            btn(b, "Go back to the built-in picture", self.use_builtin, "ghost").pack(anchor="w", pady=(10, 0))

    def arm(self):
        self.app.capture_armed = True
        self.cap_status.config(text=f"Waiting… press {CAPTURE_KEY_NAME} when the queue pops")

    def use_builtin(self):
        core.remove_user_template()
        self.app.watcher.reload_templates()
        self.draw()

    def from_file(self):
        p = filedialog.askopenfilename(parent=self, title="Pick a screenshot with the Accept button",
                                       filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp")])
        if p:
            img = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return messagebox.showerror("TFT Remote", "Couldn't open that image.", parent=self)
            Snipper(self, img, self.app.got_crop)

    def from_clipboard(self):
        try:
            im = ImageGrab.grabclipboard()
        except Exception:
            im = None
        if not isinstance(im, Image.Image):
            return messagebox.showinfo(
                "TFT Remote", "No picture on the clipboard.\n\nPress Win+Shift+S during a queue pop, "
                              "snip the screen, then click Paste screenshot.", parent=self)
        Snipper(self, cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR), self.app.got_crop)

# ----------------------------------------------------------------------------
# Main window
# ----------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self, minimized=False):
        super().__init__()
        core.set_dpi_aware()
        self.title("TFT Remote")
        self.configure(bg=BG)
        self.geometry("940x620")
        self.minsize(880, 580)
        try:
            self._icon = tk.PhotoImage(file=os.path.join(core.BUNDLE_DIR, "assets", "icon.png"))
            self.iconphoto(True, self._icon)
        except tk.TclError:
            pass

        self.settings = core.load_settings()
        self.watcher = core.Watcher(self.settings)
        threading.Thread(target=self.watcher.run, daemon=True).start()
        self.token = core.load_token()
        self.server, self.port = core.start_server(self.watcher, self.token, self.settings["port"])
        core.start_discovery(self.token, self.port)
        self.link = core.pair_link(self.token, self.port)

        self.capture_armed = False
        self._captured = None
        self.button_dialog = None
        self.show_qr = not self.settings.get("paired")
        threading.Thread(target=self._hotkey_loop, daemon=True).start()

        self.build()
        if minimized:
            self.iconify()
        self.after(200, self._tick)

    # ------------------------------------------------------------ layout
    def build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=28, pady=(20, 12))
        label(top, "TFT REMOTE", font=(FONT, 16, "bold"), fg=GOLD).pack(side="left")
        btn(top, "Button picture…", self.open_button_dialog, "ghost").pack(side="right")
        if core.autostart_supported():
            self.auto_start = tk.BooleanVar(value=core.get_autostart())
            tk.Checkbutton(top, text="Start with Windows", variable=self.auto_start, font=F_BODY,
                           fg=MUTED, bg=BG, selectcolor=BG, activebackground=BG, activeforeground=TEXT,
                           highlightthickness=0, command=lambda: core.set_autostart(self.auto_start.get())
                           ).pack(side="right", padx=14)

        cols = tk.Frame(self, bg=BG)
        cols.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        self.phone_card = card(cols, width=330)
        self.phone_card.pack(side="left", fill="y")
        self.phone_card.pack_propagate(False)
        self.phone_state = None

        right = tk.Frame(cols, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))

        status = card(right)
        status.pack(fill="x")
        self.s_title = label(status, "Starting…", font=(FONT, 24, "bold"), bg=CARD)
        self.s_title.pack(anchor="w", padx=20, pady=(16, 2))
        self.s_sub = para(status, "", bg=CARD, width=480)
        self.s_sub.pack(anchor="w", padx=20, pady=(0, 14))
        self.s_accept = btn(status, "ACCEPT NOW", lambda: self.watcher.request("accept"), "green")
        self.s_accept_shown = False

        opts = card(right)
        opts.pack(fill="x", pady=12)
        self.auto_var = tk.BooleanVar(value=self.settings["auto_accept"])
        tk.Checkbutton(opts, text="Auto-accept", variable=self.auto_var, font=F_H2, fg=TEXT,
                       bg=CARD, selectcolor=BG, activebackground=CARD, activeforeground=TEXT,
                       highlightthickness=0, command=lambda: self.watcher.set_auto(self.auto_var.get())
                       ).pack(side="left", padx=14, pady=12)
        label(opts, "after", bg=CARD, fg=MUTED).pack(side="left", padx=(12, 6))
        self.delay = tk.Spinbox(opts, from_=0, to=8, increment=0.5, width=4, font=F_BODY,
                                command=self._delay_changed, bg=BG, fg=TEXT, buttonbackground=CARD,
                                relief="flat")
        self.delay.delete(0, "end")
        self.delay.insert(0, str(self.settings["auto_delay"]))
        self.delay.pack(side="left")
        label(opts, "seconds", bg=CARD, fg=MUTED).pack(side="left", padx=6)

        logc = card(right)
        logc.pack(fill="both", expand=True)
        label(logc, "Activity", font=F_H2, bg=CARD).pack(anchor="w", padx=14, pady=(10, 2))
        self.log = tk.Text(logc, bg=CARD, fg=MUTED, relief="flat", font=("Consolas", 9),
                           wrap="word", height=8, highlightthickness=0)
        self.log.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    def draw_phone_card(self, connected):
        state = ("qr" if self.show_qr else "paired", connected)
        if state == self.phone_state:
            return
        self.phone_state = state
        c = self.phone_card
        for w in c.winfo_children():
            w.destroy()
        if self.show_qr:
            label(c, "Connect your phone", font=F_H2, bg=CARD).pack(anchor="w", padx=20, pady=(18, 10))
            qr = tk.Canvas(c, bg="white", highlightthickness=0)
            qr.pack(padx=20, anchor="w")
            draw_qr(qr, self.link, 250)
            para(c, "1. Scan this with your phone's camera\n"
                    "2. Tap Download the app → Install\n"
                    "3. Tap Open TFT Remote. Done!",
                 fg=TEXT, bg=CARD, width=290).pack(anchor="w", padx=20, pady=(12, 6))
            para(c, "Already have the app? Tap Scan QR code in it.", bg=CARD, width=290).pack(
                anchor="w", padx=20)
            if connected:
                label(c, "✓ Phone connected", font=F_H2, fg=GREEN, bg=CARD).pack(anchor="w", padx=20, pady=8)
                btn(c, "Done", self._hide_qr, "green").pack(anchor="w", padx=20)
            else:
                label(c, "Waiting for your phone…", fg=GOLD, bg=CARD).pack(anchor="w", padx=20, pady=8)
        else:
            label(c, "Your phone", font=F_H2, bg=CARD).pack(anchor="w", padx=20, pady=(18, 14))
            if connected:
                label(c, "📱  Connected ✓", font=(FONT, 18, "bold"), fg=GREEN, bg=CARD).pack(anchor="w", padx=20)
                para(c, "Your phone will ring with an ACCEPT button when the queue pops, "
                        "even when it's locked.", bg=CARD, width=290).pack(anchor="w", padx=20, pady=10)
            else:
                label(c, "📱  Not connected", font=(FONT, 18, "bold"), fg=GOLD, bg=CARD).pack(anchor="w", padx=20)
                para(c, "Open TFT Remote on your phone. It finds this PC by itself, even if "
                        "the PC's IP address changed.", bg=CARD, width=290).pack(anchor="w", padx=20, pady=10)
            btn(c, "Show QR code", self._show_qr, "ghost").pack(anchor="w", padx=20, pady=(6, 0))
        btn(c, "Phone can't connect?", self.connection_help, "ghost").pack(side="bottom", anchor="w",
                                                                          padx=20, pady=18)

    def _show_qr(self):
        self.show_qr = True
        self.phone_state = None

    def _hide_qr(self):
        self.show_qr = False
        self.phone_state = None

    # ------------------------------------------------------------ actions
    def connection_help(self):
        msg = ("If your phone can't connect:\n\n"
               "1. Make sure your phone is on the same Wi-Fi as this PC (not mobile data, "
               "not a guest network).\n\n"
               "2. Windows Firewall may be blocking TFT Remote.\n\n"
               "Fix the firewall now? Windows will ask for permission.")
        if not core.IS_WIN:
            return messagebox.showinfo("TFT Remote", msg.split("\n\nFix")[0])
        if messagebox.askyesno("Phone can't connect?", msg):
            if core.fix_firewall():
                messagebox.showinfo("TFT Remote", "Done! Try your phone again.")
            else:
                messagebox.showwarning("TFT Remote", "The firewall wasn't changed (permission was declined).")

    def open_button_dialog(self):
        if self.button_dialog and self.button_dialog.winfo_exists():
            self.button_dialog.lift()
            return
        self.button_dialog = ButtonDialog(self)

    def got_crop(self, crop):
        core.save_user_template(crop)
        self.watcher.reload_templates()
        self.watcher.log("Saved your Accept button picture")
        if self.button_dialog and self.button_dialog.winfo_exists():
            self.button_dialog.draw()

    def _delay_changed(self):
        try:
            self.settings["auto_delay"] = float(self.delay.get())
            core.save_settings(self.settings)
        except ValueError:
            pass

    def _hotkey_loop(self):
        was = False
        while True:
            down = core.key_pressed(CAPTURE_VK)
            if down and not was and self.capture_armed:
                try:
                    self._captured = core.grab_screen_bgr()
                    self.capture_armed = False
                except Exception as e:
                    self.watcher.log(f"Screenshot failed: {e}")
            was = down
            time.sleep(0.05)

    # ------------------------------------------------------------ live updates
    def _tick(self):
        try:
            self._update()
        except tk.TclError:
            pass
        self.after(500, self._tick)

    def _update(self):
        if self._captured is not None:
            shot, self._captured = self._captured, None
            self.deiconify()
            self.lift()
            Snipper(self.button_dialog if self.button_dialog and self.button_dialog.winfo_exists()
                    else self, shot, self.got_crop)

        s = self.watcher.snapshot()
        connected = s["phoneConnected"]
        if connected and not self.settings.get("paired"):
            self.settings["paired"] = True
            core.save_settings(self.settings)
        self.draw_phone_card(connected)

        phase = s["phase"]
        texts = {
            "popped": ("QUEUE POPPED!", GREEN, f"Popped {int(s.get('poppedFor', 0))}s ago"
                       + ("; auto-accepting…" if s["autoAccept"] else "; accept on your phone or here")),
            "clicked": ("Accepted ✓", GREEN, "Waiting for the game to load."),
            "watching": ("Watching for queue pop", TEXT, "Queue up in TFT, then you can walk away."),
            "noTft": ("Waiting for TFT", GOLD, "Open TFT (not minimised). Only the TFT window is watched."),
            "noButton": ("No Accept button picture", RED, "Click Button picture… to capture one."),
            "starting": ("Starting…", MUTED, ""),
        }
        t, color, sub = texts.get(phase, (phase, TEXT, ""))
        if not s.get("screenOk", True):
            t, color, sub = "PC screen looks off", RED, "Keep the screen on and unlocked while queuing."
        self.s_title.config(text=t, fg=color)
        self.s_sub.config(text=sub)
        show = phase == "popped"
        if show != self.s_accept_shown:
            if show:
                self.s_accept.pack(anchor="w", padx=20, pady=(0, 16))
            else:
                self.s_accept.pack_forget()
            self.s_accept_shown = show
        if self.auto_var.get() != s["autoAccept"]:
            self.auto_var.set(s["autoAccept"])  # changed from the phone
        log = "\n".join(s["events"])
        if self.log.get("1.0", "end-1c") != log:
            self.log.delete("1.0", "end")
            self.log.insert("1.0", log)


def main():
    try:
        App(minimized="--minimized" in sys.argv).mainloop()
    except Exception:
        err = traceback.format_exc()
        try:
            with open(os.path.join(core.CONFIG_DIR, "error.log"), "w", encoding="utf-8") as f:
                f.write(err)
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("TFT Remote", "Something went wrong:\n\n" + err.splitlines()[-1]
                                 + f"\n\nDetails saved to {core.CONFIG_DIR}\\error.log")
        except Exception:
            print(err)
        sys.exit(1)


if __name__ == "__main__":
    main()
