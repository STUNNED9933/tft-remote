package dev.tftremote;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import com.google.mlkit.vision.barcode.common.Barcode;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanner;
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning;

import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final int BG = 0xFF0B0F1A, CARD = 0xFF151B2B, LINE = 0xFF232C42, TEXT = 0xFFE8ECF5,
            MUTED = 0xFF8A93A8, GOLD = 0xFFD9A441, GREEN = 0xFF2FBF71, RED = 0xFFE0525A;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService bg = Executors.newSingleThreadExecutor();
    private Prefs prefs;
    private boolean visible;
    private boolean updatingSwitches;
    private long lastOwnPoll;

    // paired screen widgets
    private TextView statusText, subText, footer;
    private View dot;
    private Button acceptBtn, declineBtn;
    private Switch autoSwitch, alertsSwitch;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        prefs = new Prefs(this);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        WatchService.createChannels(this);
        render();
        handleLink(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleLink(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        visible = true;
        if (prefs.isPaired() && prefs.isWatching()) WatchService.start(this);
        ui.post(tick);
    }

    @Override
    protected void onPause() {
        super.onPause();
        visible = false;
    }

    // ------------------------------------------------------------------ pairing

    private void handleLink(Intent intent) {
        if (intent == null || intent.getData() == null) return;
        Uri data = intent.getData();
        intent.setData(null);
        pairWith(data.toString());
    }

    private void scan() {
        try {
            GmsBarcodeScannerOptions opts = new GmsBarcodeScannerOptions.Builder()
                    .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                    .build();
            GmsBarcodeScanner scanner = GmsBarcodeScanning.getClient(this, opts);
            scanner.startScan()
                    .addOnSuccessListener(code -> pairWith(code.getRawValue()))
                    .addOnFailureListener(e -> showScannerHelp());
        } catch (Exception e) {
            showScannerHelp();
        }
    }

    private void showScannerHelp() {
        new AlertDialog.Builder(this)
                .setTitle("Scanner didn't open")
                .setMessage("No problem: open your phone's normal Camera app and point it at the QR code "
                        + "on your PC. Tap the link that appears, then tap \"Open TFT Remote\".")
                .setPositiveButton("OK", null)
                .show();
    }

    private void pairWith(String raw) {
        final Api.Pairing pairing = Api.parsePairing(raw);
        if (pairing == null) {
            Toast.makeText(this, "That's not a TFT Remote QR code", Toast.LENGTH_LONG).show();
            return;
        }
        Toast.makeText(this, "Connecting to your PC…", Toast.LENGTH_SHORT).show();
        bg.execute(() -> {
            String host = pairing.host;
            int port = pairing.port;
            boolean ok = false;
            String pcName = "";
            try {
                pcName = Api.status(host, port, pairing.token).optString("pc", "");
                ok = true;
            } catch (Exception e) {
                String[] found = Api.discover(this, pairing.token);
                if (found != null) {
                    try {
                        host = found[0];
                        port = Integer.parseInt(found[1]);
                        pcName = Api.status(host, port, pairing.token).optString("pc", "");
                        ok = true;
                    } catch (Exception ignored) {
                    }
                }
            }
            // Save either way: the code is valid, the PC may just be unreachable right now.
            prefs.savePairing(host, port, pairing.token);
            prefs.savePcName(pcName);
            final boolean success = ok;
            ui.post(() -> {
                askNotificationPermission();
                WatchService.start(this);
                render();
                if (success) {
                    Toast.makeText(this, "Paired! You can close this app now.", Toast.LENGTH_LONG).show();
                } else {
                    new AlertDialog.Builder(this)
                            .setTitle("Saved, but can't reach your PC yet")
                            .setMessage("Check that:\n\n• Your phone is on the same Wi-Fi as your PC (not mobile data)\n"
                                    + "• TFT Remote is open on your PC\n"
                                    + "• On the PC, click \"Phone can't connect?\" to fix the firewall\n\n"
                                    + "It will keep trying by itself.")
                            .setPositiveButton("OK", null)
                            .show();
                }
            });
        });
    }

    private void askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    // ------------------------------------------------------------------ live updates

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            if (!visible) return;
            if (prefs.isPaired()) {
                // When background alerts are off, this screen checks the PC itself.
                if (!WatchState.serviceRunning && System.currentTimeMillis() - lastOwnPoll > 1500) {
                    lastOwnPoll = System.currentTimeMillis();
                    bg.execute(() -> {
                        try {
                            JSONObject s = Api.status(prefs);
                            WatchState.status = s;
                            WatchState.online = true;
                            WatchState.problem = "";
                            prefs.savePcName(s.optString("pc", ""));
                        } catch (Exception e) {
                            WatchState.online = false;
                            WatchState.problem = "Can't reach your PC. Is TFT Remote open on it?";
                        }
                    });
                }
                refresh();
            }
            ui.postDelayed(this, 600);
        }
    };

    private void refresh() {
        if (statusText == null) return;
        JSONObject s = WatchState.status;
        boolean online = WatchState.online && s != null;
        String phase = online ? s.optString("phase", "") : "";
        String pc = prefs.getPcName().isEmpty() ? "your PC" : prefs.getPcName();

        ((GradientDrawable) dot.getBackground()).setColor(online ? GREEN : RED);
        boolean popped = phase.equals("popped");
        acceptBtn.setVisibility(popped ? View.VISIBLE : View.GONE);
        declineBtn.setVisibility(popped && s.optBoolean("hasDecline") ? View.VISIBLE : View.GONE);

        if (!online) {
            statusText.setText("PC offline");
            statusText.setTextColor(RED);
            subText.setText(WatchState.problem.isEmpty() ? "Connecting…" : WatchState.problem
                    + "\nSame Wi-Fi? It will reconnect by itself, even if the PC's address changed.");
        } else if (popped) {
            statusText.setText("QUEUE POPPED!");
            statusText.setTextColor(GREEN);
            subText.setText(s.optBoolean("autoAccept") ? "Auto-accepting…" : "Tap ACCEPT");
        } else if (phase.equals("clicked")) {
            statusText.setText("Accepted ✓");
            statusText.setTextColor(GREEN);
            subText.setText("Waiting for the game to load.");
        } else if (phase.equals("noTft")) {
            statusText.setText("TFT isn't open");
            statusText.setTextColor(GOLD);
            subText.setText("Open TFT on " + pc + ". It must not be minimised.");
        } else {
            statusText.setText("Watching for queue pop");
            statusText.setTextColor(TEXT);
            subText.setText("Queue up on " + pc + ", then put your phone away. "
                    + (prefs.isWatching() ? "It will ring when the game is found."
                    : "Turn on alerts below to get notified."));
        }

        updatingSwitches = true;
        autoSwitch.setEnabled(online);
        if (online) autoSwitch.setChecked(s.optBoolean("autoAccept"));
        alertsSwitch.setChecked(prefs.isWatching());
        updatingSwitches = false;
        footer.setText("Paired with " + pc + " (" + prefs.getHost() + ")");
    }

    // ------------------------------------------------------------------ UI

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private GradientDrawable box(int fill, int stroke, float radius) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(radius));
        if (stroke != 0) g.setStroke(dp(1), stroke);
        return g;
    }

    private TextView text(String s, float size, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setLineSpacing(0, 1.15f);
        return t;
    }

    private Button button(String s, int fill, int textColor, float size, int heightDp) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(size);
        b.setTextColor(textColor);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setBackground(box(fill, fill == BG ? LINE : 0, 16));
        b.setStateListAnimator(null);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(heightDp));
        lp.topMargin = dp(12);
        b.setLayoutParams(lp);
        return b;
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setPadding(dp(18), dp(18), dp(18), dp(18));
        c.setBackground(box(CARD, LINE, 18));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(14);
        parent.addView(c, lp);
        return c;
    }

    private Switch switchRow(LinearLayout parent, String title, String desc) {
        LinearLayout c = card(parent);
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        texts.addView(text(title, 17, TEXT, true));
        TextView d = text(desc, 13, MUTED, false);
        d.setPadding(0, dp(4), dp(10), 0);
        texts.addView(d);
        row.addView(texts, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Switch sw = new Switch(this);
        row.addView(sw);
        c.addView(row);
        return sw;
    }

    private void render() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(20), dp(28), dp(20), dp(28));
        scroll.addView(root);
        root.addView(text("TFT REMOTE", 20, GOLD, true));

        statusText = null;
        if (!prefs.isPaired()) {
            LinearLayout c = card(root);
            c.addView(text("Connect to your PC", 24, TEXT, true));
            TextView steps = text("1. Open TFT Remote on your PC.\n"
                    + "2. Tap the button below and point your phone at the QR code on the PC screen.\n\n"
                    + "You only do this once.", 15, MUTED, false);
            steps.setPadding(0, dp(10), 0, 0);
            c.addView(steps);
            Button scan = button("Scan QR code", GOLD, 0xFF1A1306, 20, 72);
            scan.setOnClickListener(v -> scan());
            c.addView(scan);
            TextView alt = text("Scanner not working? Point your normal Camera app at the QR code instead.",
                    13, MUTED, false);
            alt.setPadding(0, dp(14), 0, 0);
            c.addView(alt);
            setContentView(scroll);
            return;
        }

        LinearLayout status = card(root);
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        dot = new View(this);
        GradientDrawable dotBg = new GradientDrawable();
        dotBg.setShape(GradientDrawable.OVAL);
        dotBg.setColor(MUTED);
        dot.setBackground(dotBg);
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(dp(12), dp(12));
        dlp.rightMargin = dp(10);
        row.addView(dot, dlp);
        statusText = text("Connecting…", 26, TEXT, true);
        row.addView(statusText);
        status.addView(row);
        subText = text("", 15, MUTED, false);
        subText.setPadding(0, dp(6), 0, 0);
        status.addView(subText);
        acceptBtn = button("ACCEPT", GREEN, Color.WHITE, 30, 110);
        acceptBtn.setOnClickListener(v -> act("accept"));
        acceptBtn.setVisibility(View.GONE);
        status.addView(acceptBtn);
        declineBtn = button("Decline", BG, RED, 17, 54);
        declineBtn.setOnClickListener(v -> act("decline"));
        declineBtn.setVisibility(View.GONE);
        status.addView(declineBtn);

        autoSwitch = switchRow(root, "Auto-accept", "Your PC clicks Accept by itself when the queue pops.");
        autoSwitch.setOnCheckedChangeListener((v, on) -> {
            if (updatingSwitches) return;
            bg.execute(() -> {
                try {
                    Api.setAuto(prefs, on);
                } catch (Exception e) {
                    ui.post(() -> Toast.makeText(this, "Couldn't reach your PC", Toast.LENGTH_SHORT).show());
                }
            });
        });

        alertsSwitch = switchRow(root, "Alerts on this phone",
                "Rings with an ACCEPT button when the queue pops, even with your phone locked.");
        alertsSwitch.setOnCheckedChangeListener((v, on) -> {
            if (updatingSwitches) return;
            prefs.setWatching(on);
            if (on) {
                askNotificationPermission();
                WatchService.start(this);
            } else {
                WatchService.stop(this);
            }
        });

        footer = text("", 12, MUTED, false);
        footer.setPadding(0, dp(22), 0, 0);
        root.addView(footer);
        Button forget = button("Forget this PC", BG, MUTED, 14, 46);
        forget.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setTitle("Forget this PC?")
                .setMessage("You'll need to scan the QR code again to reconnect.")
                .setPositiveButton("Forget", (d, w) -> {
                    WatchService.stop(this);
                    prefs.forget();
                    WatchState.status = null;
                    WatchState.online = false;
                    render();
                })
                .setNegativeButton("Cancel", null)
                .show());
        root.addView(forget);
        setContentView(scroll);
        refresh();
    }

    private void act(String which) {
        bg.execute(() -> {
            String msg;
            try {
                Api.send(prefs, which);
                msg = which.equals("accept") ? "Accepting…" : "Declined";
            } catch (Exception e) {
                msg = "Couldn't reach your PC";
            }
            final String m = msg;
            ui.post(() -> Toast.makeText(this, m, Toast.LENGTH_SHORT).show());
        });
    }
}
