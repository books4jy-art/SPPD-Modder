package io.github.sppdmodder.orchard;

import android.content.Context;
import android.content.pm.PackageManager;
import android.net.LocalServerSocket;
import android.net.LocalSocket;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/**
 * Listens on the abstract local socket "io.github.sppdmodder.orchard.wire" while the game runs.
 * Two checks per connection: the connecting app must be SPPD Modder signed with this game's own
 * key (peer credentials + PackageManager), and it must prove it holds the key given at launch
 * (WireSession's HMAC login).
 */
public final class WireServer {
    public static final String SOCKET = "io.github.sppdmodder.orchard.wire";
    public static final String HOST_PACKAGE = "io.github.sppdmodder";

    private final Context context;
    private final String key;
    private final String build;
    private LocalServerSocket server;
    private volatile boolean running;

    public WireServer(Context context, String key, String build) {
        this.context = context.getApplicationContext();
        this.key = key;
        this.build = build;
    }

    public synchronized void start() throws IOException {
        if (running) return;
        server = new LocalServerSocket(SOCKET);
        running = true;
        Thread t = new Thread(this::acceptLoop, "orchard-wire");
        t.setDaemon(true);
        t.start();
    }

    public synchronized void stop() {
        running = false;
        try { if (server != null) server.close(); } catch (IOException ignored) { }
    }

    /** Is the peer uid the SPPD Modder host, signed with our key? */
    static boolean trustedPeer(Context context, int uid) {
        PackageManager pm = context.getPackageManager();
        String[] pkgs = pm.getPackagesForUid(uid);
        if (pkgs == null) return false;
        for (String p : pkgs) {
            if (HOST_PACKAGE.equals(p) && pm.checkSignatures(context.getPackageName(), p) == PackageManager.SIGNATURE_MATCH) {
                return true;
            }
        }
        return false;
    }

    private void acceptLoop() {
        while (running) {
            try {
                LocalSocket s = server.accept();
                Thread t = new Thread(() -> serve(s), "orchard-wire-conn");
                t.setDaemon(true);
                t.start();
            } catch (IOException e) {
                if (!running) return;
            }
        }
    }

    private void serve(LocalSocket socket) {
        try (LocalSocket s = socket) {
            if (!trustedPeer(context, s.getPeerCredentials().getUid())) return;
            OutputStream os = s.getOutputStream();
            Object lock = new Object();
            WireSession session = new WireSession(Orchard.INSTANCE, key, build, line -> {
                synchronized (lock) {
                    try {
                        os.write((line + "\n").getBytes(StandardCharsets.UTF_8));
                        os.flush();
                    } catch (IOException ignored) { }
                }
            });
            session.start();
            BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
            String line;
            while (!session.isClosed() && (line = in.readLine()) != null) session.onLine(line);
            session.close();
        } catch (IOException ignored) {
        }
    }
}
