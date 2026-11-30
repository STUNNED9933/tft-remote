package dev.tftremote;

import android.app.NotificationManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

/** Handles the ACCEPT / Decline buttons on the "Queue popped" notification. */
public class ActionReceiver extends BroadcastReceiver {
    static final String ACCEPT = "dev.tftremote.ACCEPT";
    static final String DECLINE = "dev.tftremote.DECLINE";

    @Override
    public void onReceive(Context context, Intent intent) {
        final String which = ACCEPT.equals(intent.getAction()) ? "accept" : "decline";
        final Context app = context.getApplicationContext();
        final PendingResult pending = goAsync();
        NotificationManager nm = app.getSystemService(NotificationManager.class);
        if (nm != null) nm.cancel(WatchService.ID_POP);
        new Thread(() -> {
            String msg;
            try {
                Api.send(new Prefs(app), which);
                msg = which.equals("accept") ? "Accepting on your PC…" : "Declined";
            } catch (Exception e) {
                msg = "Couldn't reach your PC";
            }
            final String m = msg;
            new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(app, m, Toast.LENGTH_SHORT).show());
            pending.finish();
        }).start();
    }
}
