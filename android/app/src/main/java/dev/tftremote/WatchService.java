package dev.tftremote;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import org.json.JSONObject;

/**
 * Runs in the background (with a small ongoing notification) and checks the PC
 * every ~1.5 s. When the queue pops it shows a loud notification with
 * ACCEPT / DECLINE buttons that work from the lock screen.
 */
public class WatchService extends Service {
    static final String CH_WATCH = "watch";
    static final String CH_POP = "pop";
    static final int ID_WATCH = 1;
    static final int ID_POP = 2;
    static final String ACTION_STOP = "dev.tftremote.STOP";
    private static final long GIVE_UP_AFTER_MS = 20 * 60 * 1000; // PC offline this long: stop

    private volatile boolean running;
    private Thread worker;
    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private String lastWatchText = "";

    public static void start(Context c) {
        Intent i = new Intent(c, WatchService.class);
        try {
            c.startForegroundService(i);
        } catch (Exception ignored) {
            // e.g. not allowed from the background on new Android; the screen restarts it on open
        }
    }

    public static void stop(Context c) {
        c.stopService(new Intent(c, WatchService.class));
    }

    static void createChannels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        NotificationChannel watch = new NotificationChannel(CH_WATCH, "Watching your PC",
                NotificationManager.IMPORTANCE_LOW);
        watch.setDescription("Shown while TFT Remote is waiting for your queue to pop");
        watch.setShowBadge(false);
        nm.createNotificationChannel(watch);

        NotificationChannel pop = new NotificationChannel(CH_POP, "Queue popped",
                NotificationManager.IMPORTANCE_HIGH);
        pop.setDescription("Loud alert when your TFT queue pops");
        pop.enableVibration(true);
        pop.setVibrationPattern(new long[]{0, 400, 200, 400, 200, 400});
        pop.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        pop.setBypassDnd(false);
        pop.setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
                new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build());
        nm.createNotificationChannel(pop);
    }

    @Override
    public void onCreate() {
        super.onCreate();
        createChannels(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            new Prefs(this).setWatching(false);
            stopSelf();
            return START_NOT_STICKY;
        }
        Notification n = watchNotification("Connecting to your PC…");
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(ID_WATCH, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(ID_WATCH, n);
        }
        if (!new Prefs(this).isPaired()) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            WatchState.serviceRunning = true;
            acquireLocks();
            worker = new Thread(this::loop, "tftremote-watch");
            worker.start();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        WatchState.serviceRunning = false;
        if (worker != null) worker.interrupt();
        releaseLocks();
        cancelPop();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    // ------------------------------------------------------------------ loop

    private void loop() {
        Prefs p = new Prefs(this);
        String lastPhase = "";
        int fails = 0;
        long lastDiscover = 0;
        long offlineSince = 0;
        while (running) {
            long now = System.currentTimeMillis();
            String phase = "";
            try {
                JSONObject s = Api.status(p);
                WatchState.status = s;
                WatchState.online = true;
                WatchState.problem = "";
                WatchState.lastOk = now;
                fails = 0;
                offlineSince = 0;
                p.savePcName(s.optString("pc", ""));
                phase = s.optString("phase", "");
                if (phase.equals("popped") && !lastPhase.equals("popped")) showPop(s);
                if (!phase.equals("popped") && lastPhase.equals("popped")) cancelPop();
                updateWatch(describe(s, p));
            } catch (SecurityException e) {
                WatchState.online = false;
                WatchState.problem = "Your PC was re-paired. Scan its QR code again.";
                updateWatch(WatchState.problem);
            } catch (Exception e) {
                fails++;
                WatchState.online = false;
                WatchState.problem = "Can't reach your PC. Is TFT Remote open on it?";
                if (offlineSince == 0) offlineSince = now;
                if (lastPhase.equals("popped")) cancelPop();
                updateWatch(WatchState.problem);
                // The PC's address may have changed: look for it on the Wi-Fi
                if (fails >= 3 && now - lastDiscover > 15000) {
                    lastDiscover = now;
                    String[] found = Api.discover(this, p.getToken());
                    if (found != null) {
                        try {
                            p.saveAddress(found[0], Integer.parseInt(found[1]));
                            fails = 0;
                            continue;
                        } catch (NumberFormatException ignored) {
                        }
                    }
                }
                if (now - offlineSince > GIVE_UP_AFTER_MS) {
                    updateWatch("Stopped: your PC was offline for 20 minutes");
                    stopSelf();
                    return;
                }
            }
            lastPhase = phase;
            try {
                Thread.sleep(phase.equals("popped") ? 700 : 1500);
            } catch (InterruptedException ie) {
                return;
            }
        }
    }

    static String describe(JSONObject s, Prefs p) {
        String pc = p.getPcName().isEmpty() ? "your PC" : p.getPcName();
        switch (s.optString("phase", "")) {
            case "popped": return "QUEUE POPPED!";
            case "clicked": return "Accepted ✓";
            case "noTft": return "Connected to " + pc + " · TFT isn't open";
            case "noButton": return "Connected to " + pc + " · button picture missing";
            default:
                return "Watching for queue pop on " + pc
                        + (s.optBoolean("autoAccept") ? " · auto-accept on" : "");
        }
    }

    // ------------------------------------------------------------------ notifications

    private PendingIntent openApp() {
        Intent i = new Intent(this, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(this, 0, i,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private Notification watchNotification(String text) {
        PendingIntent stop = PendingIntent.getService(this, 3,
                new Intent(this, WatchService.class).setAction(ACTION_STOP),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, CH_WATCH)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle("TFT Remote")
                .setContentText(text)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setContentIntent(openApp())
                .addAction(new Notification.Action.Builder(null, "Stop", stop).build())
                .build();
    }

    private void updateWatch(String text) {
        if (text.equals(lastWatchText)) return;
        lastWatchText = text;
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.notify(ID_WATCH, watchNotification(text));
    }

    private PendingIntent action(String which, int code) {
        Intent i = new Intent(this, ActionReceiver.class).setAction(which);
        return PendingIntent.getBroadcast(this, code, i,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private void showPop(JSONObject s) {
        boolean auto = s.optBoolean("autoAccept");
        Notification.Builder b = new Notification.Builder(this, CH_POP)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle("Queue popped!")
                .setContentText(auto ? "Auto-accepting on your PC…" : "Tap ACCEPT to join the game")
                .setCategory(Notification.CATEGORY_ALARM)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setAutoCancel(true)
                .setTimeoutAfter(20000)
                .setContentIntent(openApp())
                .addAction(new Notification.Action.Builder(null, "ACCEPT",
                        action(ActionReceiver.ACCEPT, 1)).build());
        if (s.optBoolean("hasDecline")) {
            b.addAction(new Notification.Action.Builder(null, "Decline",
                    action(ActionReceiver.DECLINE, 2)).build());
        }
        Notification n = b.build();
        if (!auto) n.flags |= Notification.FLAG_INSISTENT; // keep ringing until you act
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.notify(ID_POP, n);
    }

    private void cancelPop() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(ID_POP);
    }

    // ------------------------------------------------------------------ keep awake

    @SuppressWarnings("deprecation")
    private void acquireLocks() {
        try {
            PowerManager pm = getSystemService(PowerManager.class);
            if (pm != null) {
                wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "tftremote:watch");
                wakeLock.setReferenceCounted(false);
                wakeLock.acquire();
            }
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                wifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "tftremote:wifi");
                wifiLock.setReferenceCounted(false);
                wifiLock.acquire();
            }
        } catch (Exception ignored) {
        }
    }

    private void releaseLocks() {
        try {
            if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
            if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
        } catch (Exception ignored) {
        }
    }
}
