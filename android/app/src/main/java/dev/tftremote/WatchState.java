package dev.tftremote;

import org.json.JSONObject;

/** Latest status from the PC, shared between the background service and the screen. */
public final class WatchState {
    private WatchState() {}

    /** Last status JSON from the PC, or null if we've never reached it. */
    public static volatile JSONObject status;
    /** True if the last request to the PC worked. */
    public static volatile boolean online;
    /** Human-readable problem, when offline. */
    public static volatile String problem = "";
    /** System time of the last successful contact. */
    public static volatile long lastOk;
    /** True while the background service is running. */
    public static volatile boolean serviceRunning;

    public static String phase() {
        JSONObject s = status;
        return (s == null || !online) ? "" : s.optString("phase", "");
    }
}
