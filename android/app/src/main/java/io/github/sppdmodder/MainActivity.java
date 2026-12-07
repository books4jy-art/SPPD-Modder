package io.github.sppdmodder;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The full-screen front end: shows the SPPD Modder pages (plugins, sandbox) served by
 * {@link CanvasRuntime}. A thin native bar on top opens the Android-only settings
 * (game detection and the optional overlay).
 */
public class MainActivity extends Activity {
    public static final String EXTRA_PATH = "path";         // "/" or "/sandbox"
    public static final String EXTRA_FRAGMENT = "fragment"; // e.g. "plugin=card_lab"

    private WebView webView;
    private TextView status;

    /** Intent that opens a page in the app (used by the overlay's "Full app" button). */
    public static Intent openPage(Context c, String path, String fragment) {
        return new Intent(c, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .putExtra(EXTRA_PATH, path)
                .putExtra(EXTRA_FRAGMENT, fragment);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        status = new TextView(this);
        status.setText("Starting SPPD Modder…");
        status.setTextColor(Color.parseColor("#F0E8D0"));
        status.setTextSize(18);
        status.setGravity(Gravity.CENTER);
        setContentView(status);
        new Thread(() -> {
            try {
                CanvasRuntime.ensureStarted(this);
                runOnUiThread(() -> showPage(getIntent()));
            } catch (Throwable t) {
                runOnUiThread(() -> status.setText("SPPD Modder could not start:\n\n" + t));
            }
        }, "canvas-start").start();
        // Keep watching for the game if the user switched the overlay on earlier.
        if (new OverlayPrefs(this).enabled() && OverlaySettingsActivity.permissionsGranted(this)) {
            GameWatchService.start(this);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (webView != null && intent.hasExtra(EXTRA_PATH)) load(intent);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void showPage(Intent intent) {
        webView = newWebView(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#1B1B1D"));

        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL | Gravity.END);
        bar.setPadding(8, 4, 8, 4);
        Button overlay = new Button(this);
        overlay.setText("Game overlay…");
        overlay.setAllCaps(false);
        overlay.setOnClickListener(v -> startActivity(new Intent(this, OverlaySettingsActivity.class)));
        bar.addView(overlay);
        root.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(webView, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));
        setContentView(root);
        load(intent);
    }

    private void load(Intent intent) {
        String path = intent.getStringExtra(EXTRA_PATH);
        webView.loadUrl(CanvasRuntime.url(path == null ? "/" : path, intent.getStringExtra(EXTRA_FRAGMENT)));
    }

    /** A WebView that only shows SPPD Modder's own pages; other links open in the browser. */
    @SuppressLint("SetJavaScriptEnabled")
    static WebView newWebView(Context context) {
        WebView wv = new WebView(context);
        WebSettings s = wv.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        wv.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("127.0.0.1".equals(uri.getHost()) && uri.getPort() == CanvasRuntime.port()) return false;
                Intent i = new Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                try {
                    view.getContext().startActivity(i);
                } catch (Exception ignored) {
                    // no browser
                }
                return true;
            }
        });
        return wv;
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }
}
