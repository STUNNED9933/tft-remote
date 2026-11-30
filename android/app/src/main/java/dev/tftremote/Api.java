package dev.tftremote;

import android.content.Context;
import android.net.Uri;
import android.net.wifi.WifiManager;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Talks to the TFT Remote app running on the PC. All calls block: use a background thread. */
public final class Api {
    public static final int DISCOVERY_PORT = 8766;

    private Api() {}

    /** A pairing read from the QR code (or the pairing link). */
    public static final class Pairing {
        public final String host;
        public final int port;
        public final String token;

        Pairing(String host, int port, String token) {
            this.host = host;
            this.port = port;
            this.token = token;
        }
    }

    /**
     * Accepts either the QR content  http://192.168.1.5:8765/pair?t=TOKEN
     * or the app link              tftremote://pair?host=192.168.1.5&port=8765&t=TOKEN
     */
    public static Pairing parsePairing(String raw) {
        if (raw == null) return null;
        try {
            Uri u = Uri.parse(raw.trim());
            String scheme = u.getScheme() == null ? "" : u.getScheme().toLowerCase();
            String token = u.getQueryParameter("t");
            if (token == null || token.isEmpty()) return null;
            if (scheme.equals("tftremote")) {
                String host = u.getQueryParameter("host");
                String port = u.getQueryParameter("port");
                if (host == null || host.isEmpty()) return null;
                return new Pairing(host, port == null ? 8765 : Integer.parseInt(port), token);
            }
            if (scheme.equals("http") || scheme.equals("https")) {
                if (u.getHost() == null) return null;
                return new Pairing(u.getHost(), u.getPort() > 0 ? u.getPort() : 8765, token);
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private static String base(String host, int port) {
        return "http://" + host + ":" + port;
    }

    private static String q(String token) {
        try {
            return "?t=" + URLEncoder.encode(token, "UTF-8");
        } catch (Exception e) {
            return "?t=" + token;
        }
    }

    private static String readAll(InputStream in) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        return out.toString("UTF-8");
    }

    private static String request(String method, String url, String body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setConnectTimeout(2500);
            c.setReadTimeout(3000);
            c.setRequestMethod(method);
            c.setRequestProperty("X-Client", "android");
            if (body != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                byte[] b = body.getBytes(StandardCharsets.UTF_8);
                c.setFixedLengthStreamingMode(b.length);
                try (OutputStream os = c.getOutputStream()) {
                    os.write(b);
                }
            }
            int code = c.getResponseCode();
            if (code == 403) throw new SecurityException("This phone isn't paired with that PC anymore");
            if (code >= 400) throw new Exception("PC answered " + code);
            try (InputStream in = c.getInputStream()) {
                return readAll(in);
            }
        } finally {
            c.disconnect();
        }
    }

    public static JSONObject status(String host, int port, String token) throws Exception {
        return new JSONObject(request("GET", base(host, port) + "/api/status" + q(token), null));
    }

    public static JSONObject status(Prefs p) throws Exception {
        return status(p.getHost(), p.getPort(), p.getToken());
    }

    public static void send(Prefs p, String action) throws Exception {
        request("POST", base(p.getHost(), p.getPort()) + "/api/" + action + q(p.getToken()), "{}");
    }

    public static void setAuto(Prefs p, boolean on) throws Exception {
        request("POST", base(p.getHost(), p.getPort()) + "/api/auto" + q(p.getToken()),
                "{\"on\":" + on + "}");
    }

    /** Short public id of a token, so the PC can answer "that's me" without revealing it. */
    public static String tokenId(String token) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < 8; i++) sb.append(String.format("%02x", d[i]));
            return sb.toString();
        } catch (Exception e) {
            return "";
        }
    }

    /**
     * The PC's IP address changed (new router lease, etc.): shout on the Wi-Fi
     * "where is the PC with this pairing?" and wait for it to answer.
     * Returns {host, port} or null.
     */
    public static String[] discover(Context ctx, String token) {
        String msg = "TFTREMOTE? " + tokenId(token);
        byte[] out = msg.getBytes(StandardCharsets.UTF_8);
        WifiManager wifi = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        WifiManager.MulticastLock lock = null;
        try {
            if (wifi != null) {
                lock = wifi.createMulticastLock("tftremote");
                lock.acquire();
            }
            try (DatagramSocket s = new DatagramSocket()) {
                s.setBroadcast(true);
                s.setSoTimeout(1200);
                for (int attempt = 0; attempt < 3; attempt++) {
                    for (InetAddress target : broadcastTargets(wifi)) {
                        try {
                            s.send(new DatagramPacket(out, out.length, target, DISCOVERY_PORT));
                        } catch (Exception ignored) {
                        }
                    }
                    long until = System.currentTimeMillis() + 1200;
                    while (System.currentTimeMillis() < until) {
                        byte[] buf = new byte[256];
                        DatagramPacket p = new DatagramPacket(buf, buf.length);
                        try {
                            s.receive(p);
                        } catch (SocketTimeoutException e) {
                            break;
                        }
                        String reply = new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8).trim();
                        // "TFTREMOTE! <port>"
                        if (reply.startsWith("TFTREMOTE! ")) {
                            String port = reply.substring(11).trim();
                            return new String[]{p.getAddress().getHostAddress(), port};
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (lock != null && lock.isHeld()) lock.release();
        }
        return null;
    }

    @SuppressWarnings("deprecation")
    private static InetAddress[] broadcastTargets(WifiManager wifi) {
        InetAddress subnet = null;
        try {
            if (wifi != null && wifi.getDhcpInfo() != null) {
                int ip = wifi.getDhcpInfo().ipAddress;
                int mask = wifi.getDhcpInfo().netmask;
                if (mask == 0) mask = 0x00FFFFFF; // assume /24 (little-endian int)
                int bc = (ip & mask) | ~mask;
                byte[] b = new byte[]{(byte) bc, (byte) (bc >> 8), (byte) (bc >> 16), (byte) (bc >> 24)};
                subnet = InetAddress.getByAddress(b);
            }
        } catch (Exception ignored) {
        }
        try {
            InetAddress all = InetAddress.getByName("255.255.255.255");
            return subnet == null ? new InetAddress[]{all} : new InetAddress[]{subnet, all};
        } catch (Exception e) {
            return new InetAddress[0];
        }
    }
}
