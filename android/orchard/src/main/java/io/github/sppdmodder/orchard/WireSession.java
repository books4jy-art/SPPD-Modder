package io.github.sppdmodder.orchard;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.List;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * One Orchard Wire v2 connection, without the socket: lines in, lines out. See
 * canvas/host/orchard_wire.py for the frame list. The socket code (WireServer) only moves lines.
 */
public final class WireSession implements Orchard.Listener {
    public static final String WIRE = "orchard-wire/2";

    /** Where pushed and answered lines go. */
    public interface Out { void line(String line); }

    private final Orchard game;
    private final String key;
    private final String build;
    private final Out out;
    private final String nonce;
    private boolean ready, closed;

    public WireSession(Orchard game, String key, String build, Out out) {
        this.game = game;
        this.key = key;
        this.build = build;
        this.out = out;
        byte[] b = new byte[12];
        new SecureRandom().nextBytes(b);
        this.nonce = hex(b);
    }

    public void start() { out.line("WELCOME\t" + WIRE + "\t" + nonce); }

    public boolean isClosed() { return closed; }

    public static String sign(String key, String nonce) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return hex(mac.doFinal(nonce.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }

    private static boolean same(String a, String b) {
        return java.security.MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }

    String manifest() {
        try {
            JSONObject commands = new JSONObject()
                    .put("water", new JSONObject().put("adds", Orchard.WATER_ADDS)).put("harvest", new JSONObject())
                    .put("plant", new JSONObject().put("cost", Orchard.PLANT_COST)).put("rest", new JSONObject());
            return new JSONObject().put("game", Orchard.GAME_ID).put("title", Orchard.TITLE).put("build", build)
                    .put("features", new org.json.JSONArray(List.of("observe", "command", "feed")))
                    .put("fields", new org.json.JSONArray(List.of(Orchard.FIELDS))).put("commands", commands).toString();
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Handles one line from the host. */
    public void onLine(String line) {
        if (closed) return;
        String[] f = line.split("\t", -1);
        if (!ready) {
            if (f[0].equals("AUTH") && f.length > 1 && key != null && same(f[1], sign(key, nonce))) {
                ready = true;
                out.line("READY\t" + manifest());
                game.addListener(this);
            } else {
                out.line("DENY\twrong key: only the app that started this game can connect");
                close();
            }
            return;
        }
        if (f[0].equals("BYE")) { close(); return; }
        if (!f[0].equals("Q") || f.length < 3) return;
        String tag = f[1];
        try {
            JSONObject result;
            switch (f[2]) {
                case "LOOK": result = game.look((f.length > 3 ? f[3] : "*").split(",")); break;
                case "DO": result = game.command(f.length > 3 ? f[3] : ""); break;
                case "PING": out.line("A\t" + tag + "\t\"pong\""); return;
                default: throw new Orchard.GameException("no_verb", "unknown request " + f[2]);
            }
            out.line("A\t" + tag + "\t" + result);
        } catch (Orchard.GameException e) {
            out.line("X\t" + tag + "\t" + e.code + "\t" + e.getMessage());
        }
    }

    @Override public void onEvent(JSONObject event) { if (!closed) out.line("E\t" + event); }

    public void close() {
        closed = true;
        game.removeListener(this);
    }
}
