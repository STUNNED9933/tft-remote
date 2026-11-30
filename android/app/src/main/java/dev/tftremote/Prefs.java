package dev.tftremote;

import android.content.Context;
import android.content.SharedPreferences;

/** Remembers which PC this phone is paired with (saved on the phone). */
public final class Prefs {
    private final SharedPreferences sp;

    public Prefs(Context c) {
        sp = c.getApplicationContext().getSharedPreferences("tftremote", Context.MODE_PRIVATE);
    }

    public boolean isPaired() {
        return !getToken().isEmpty() && !getHost().isEmpty();
    }

    public String getHost() { return sp.getString("host", ""); }
    public int getPort() { return sp.getInt("port", 8765); }
    public String getToken() { return sp.getString("token", ""); }
    public String getPcName() { return sp.getString("pc", ""); }

    /** Whether background alerts are on (the user can pause them). */
    public boolean isWatching() { return sp.getBoolean("watching", true); }

    public void setWatching(boolean on) { sp.edit().putBoolean("watching", on).apply(); }

    public void savePairing(String host, int port, String token) {
        sp.edit().putString("host", host).putInt("port", port).putString("token", token)
                .putBoolean("watching", true).apply();
    }

    /** The PC's address changed (found again on the network). */
    public void saveAddress(String host, int port) {
        sp.edit().putString("host", host).putInt("port", port).apply();
    }

    public void savePcName(String name) {
        if (name != null && !name.isEmpty() && !name.equals(getPcName())) {
            sp.edit().putString("pc", name).apply();
        }
    }

    public void forget() {
        sp.edit().clear().apply();
    }
}
