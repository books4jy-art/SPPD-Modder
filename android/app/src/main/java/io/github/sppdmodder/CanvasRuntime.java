package io.github.sppdmodder;

import android.content.Context;
import android.content.pm.PackageInfo;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.SecureRandom;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Starts the SPPD Modder core (Canvas, in Python) once per app process and tells front ends
 * where its pages are. Front ends (the app screen, the game overlay, any future host) only load
 * pages from here; none of them contains game logic.
 */
public final class CanvasRuntime {
    private static String accessKey;
    private static int port = -1;

    private CanvasRuntime() {}

    /** Starts the core if needed (slow the first time: call it off the main thread). */
    public static synchronized void ensureStarted(Context context) throws Exception {
        if (port > 0) return;
        Context app = context.getApplicationContext();
        File appDir = unpack(app);
        File dataDir = new File(app.getFilesDir(), "data");
        if (!dataDir.isDirectory() && !dataDir.mkdirs()) throw new IOException("cannot create " + dataDir);
        if (!Python.isStarted()) Python.start(new AndroidPlatform(app));
        accessKey = newKey();
        PyObject boot = Python.getInstance().getModule("sppd_modder_boot");
        port = boot.callAttr("start", appDir.getAbsolutePath(), dataDir.getAbsolutePath(), accessKey,
                new GameHostBridge(app)).toInt();
    }

    public static synchronized boolean isStarted() {
        return port > 0;
    }

    public static synchronized int port() {
        return port;
    }

    /**
     * Address of a page. path is "/" (plugins) or "/sandbox"; fragment is e.g. "plugin=card_lab"
     * or "tab=battle" (see /api/host). The key is exchanged for a cookie on first load.
     */
    public static synchronized String url(String path, String fragment) {
        String base = "http://127.0.0.1:" + port + path + "?key=" + accessKey;
        return fragment == null || fragment.isEmpty() ? base : base + "#" + fragment;
    }

    /** Unpacks assets/canvas-app.zip into files/canvas-app, again after every app update. */
    private static File unpack(Context app) throws Exception {
        PackageInfo info = app.getPackageManager().getPackageInfo(app.getPackageName(), 0);
        String stamp = info.versionCode + "-" + info.lastUpdateTime;
        File root = new File(app.getFilesDir(), "canvas-app");
        File marker = new File(root, ".installed");
        if (marker.isFile() && stamp.equals(readText(marker))) return root;
        deleteTree(root);
        String rootPath = root.getCanonicalPath() + File.separator;
        try (InputStream in = app.getAssets().open("canvas-app.zip");
             ZipInputStream zip = new ZipInputStream(in)) {
            byte[] buf = new byte[64 * 1024];
            ZipEntry e;
            while ((e = zip.getNextEntry()) != null) {
                File out = new File(root, e.getName());
                if (!out.getCanonicalPath().startsWith(rootPath)) throw new IOException("bad entry " + e.getName());
                if (e.isDirectory()) {
                    out.mkdirs();
                    continue;
                }
                out.getParentFile().mkdirs();
                try (OutputStream os = new FileOutputStream(out)) {
                    int n;
                    while ((n = zip.read(buf)) > 0) os.write(buf, 0, n);
                }
            }
        }
        try (OutputStream os = new FileOutputStream(marker)) {
            os.write(stamp.getBytes("UTF-8"));
        }
        return root;
    }

    private static String readText(File f) throws IOException {
        try (InputStream in = new FileInputStream(f)) {
            byte[] b = new byte[(int) f.length()];
            int off = 0, n;
            while (off < b.length && (n = in.read(b, off, b.length - off)) > 0) off += n;
            return new String(b, 0, off, "UTF-8");
        }
    }

    private static void deleteTree(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }

    private static String newKey() {
        byte[] b = new byte[24];
        new SecureRandom().nextBytes(b);
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format("%02x", x));
        return sb.toString();
    }
}
