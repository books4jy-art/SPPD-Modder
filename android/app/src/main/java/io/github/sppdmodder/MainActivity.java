package io.github.sppdmodder;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.SecureRandom;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Starts the Canvas plugin manager (Python, inside this app) on 127.0.0.1 and shows its page.
 * The page needs a random key created for each app process, so other apps cannot use it.
 */
public class MainActivity extends Activity {

    private static String accessKey;
    private static int port = -1;

    private WebView webView;
    private TextView status;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        status = new TextView(this);
        status.setText("Starting SPPD Modder…");
        status.setTextColor(Color.parseColor("#F0E8D0"));
        status.setTextSize(18);
        status.setGravity(Gravity.CENTER);
        setContentView(status);
        new Thread(this::startCanvas, "canvas-start").start();
    }

    private void startCanvas() {
        try {
            synchronized (MainActivity.class) {
                if (port < 0) {
                    File appDir = unpackCanvas();
                    File dataDir = new File(getFilesDir(), "data");
                    if (!dataDir.isDirectory() && !dataDir.mkdirs()) {
                        throw new IOException("cannot create " + dataDir);
                    }
                    if (!Python.isStarted()) {
                        Python.start(new AndroidPlatform(this));
                    }
                    accessKey = newKey();
                    PyObject boot = Python.getInstance().getModule("sppd_modder_boot");
                    port = boot.callAttr("start", appDir.getAbsolutePath(),
                            dataDir.getAbsolutePath(), accessKey).toInt();
                }
            }
            runOnUiThread(this::showPage);
        } catch (Throwable t) {
            runOnUiThread(() -> status.setText("SPPD Modder could not start:\n\n" + t));
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void showPage() {
        webView = new WebView(this);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("127.0.0.1".equals(uri.getHost()) && uri.getPort() == port) {
                    return false;
                }
                // Other links (e.g. documentation) open in the normal browser.
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
                return true;
            }
        });
        setContentView(webView);
        webView.loadUrl("http://127.0.0.1:" + port + "/?key=" + accessKey);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    /** Unpacks assets/canvas-app.zip into files/canvas-app, again after every app update. */
    private File unpackCanvas() throws Exception {
        PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
        String stamp = info.versionCode + "-" + info.lastUpdateTime;
        File root = new File(getFilesDir(), "canvas-app");
        File marker = new File(root, ".installed");
        if (marker.isFile() && stamp.equals(readText(marker))) {
            return root;
        }
        deleteTree(root);
        String rootPath = root.getCanonicalPath() + File.separator;
        try (InputStream in = getAssets().open("canvas-app.zip");
             ZipInputStream zip = new ZipInputStream(in)) {
            byte[] buf = new byte[64 * 1024];
            ZipEntry e;
            while ((e = zip.getNextEntry()) != null) {
                File out = new File(root, e.getName());
                if (!out.getCanonicalPath().startsWith(rootPath)) {
                    throw new IOException("bad entry " + e.getName());
                }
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
        try (InputStream in = new java.io.FileInputStream(f)) {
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
