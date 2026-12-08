package io.github.sppdmodder;

import android.content.Context;
import android.content.pm.PackageManager;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;

/**
 * A line connection to a game's abstract local socket (Orchard Wire). It moves lines only; the
 * protocol is in Python (canvas/host/orchard_wire.py).
 *
 * Any app can listen on an abstract socket name, so before sending anything the client checks
 * that the listening process belongs to the expected package and is signed with our key.
 */
public final class WireClient {
    private final LocalSocket socket;
    private final InputStream in;
    private final OutputStream out;
    private final ByteArrayOutputStream partial = new ByteArrayOutputStream();
    private volatile boolean open = true;

    private WireClient(LocalSocket socket) throws IOException {
        this.socket = socket;
        this.in = socket.getInputStream();
        this.out = socket.getOutputStream();
    }

    static boolean peerIs(Context context, int uid, String pkg) {
        PackageManager pm = context.getPackageManager();
        String[] pkgs = pm.getPackagesForUid(uid);
        if (pkgs == null) return false;
        for (String p : pkgs) {
            if (p.equals(pkg) && pm.checkSignatures(context.getPackageName(), p) == PackageManager.SIGNATURE_MATCH) return true;
        }
        return false;
    }

    /** Connects, or returns null if nobody listens or the listener is not the expected, same-signed app. */
    public static WireClient connect(Context context, String socketName, String pkg) {
        LocalSocket s = new LocalSocket();
        try {
            s.connect(new LocalSocketAddress(socketName, LocalSocketAddress.Namespace.ABSTRACT));
            if (!peerIs(context, s.getPeerCredentials().getUid(), pkg)) {
                s.close();
                return null;
            }
            return new WireClient(s);
        } catch (IOException e) {
            try { s.close(); } catch (IOException ignored) { }
            return null;
        }
    }

    public boolean send(String line) {
        if (!open) return false;
        try {
            synchronized (out) {
                out.write((line + "\n").getBytes(StandardCharsets.UTF_8));
                out.flush();
            }
            return true;
        } catch (IOException e) {
            open = false;
            return false;
        }
    }

    /** One line, or null when nothing complete arrived within timeoutMs. Throws when the game hung up. */
    public String read(int timeoutMs) throws IOException {
        if (!open) throw new IOException("closed");
        socket.setSoTimeout(Math.max(1, timeoutMs));
        while (true) {
            int b;
            try {
                b = in.read();
            } catch (SocketTimeoutException e) {
                return null;  // what arrived so far stays in `partial`
            }
            if (b < 0) {
                open = false;
                throw new IOException("the game closed the connection");
            }
            if (b == '\n') {
                String line = partial.toString(StandardCharsets.UTF_8.name());
                partial.reset();
                return line;
            }
            partial.write(b);
        }
    }

    public boolean isOpen() { return open; }

    public void close() {
        open = false;
        try { socket.close(); } catch (IOException ignored) { }
    }
}
