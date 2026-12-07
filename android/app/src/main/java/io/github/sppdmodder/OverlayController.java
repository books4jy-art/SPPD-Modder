package io.github.sppdmodder;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.WebView;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

/**
 * The optional external overlay: a small draggable menu button over Phone Destroyer that opens
 * a panel with SPPD Modder's pages. It is one front end among several: it only loads host pages
 * (see /api/host) and holds no game logic, so another host could replace it.
 *
 * The overlay is a separate window drawn by Android above the game. It does not run inside the
 * game, cannot read its screen or memory and does not change it.
 */
final class OverlayController {
    private final Context context;
    private final WindowManager wm;
    private final OverlayPrefs prefs;
    private final float dp;

    private TextView bubble;
    private WindowManager.LayoutParams bubbleLp;
    private LinearLayout panel;
    private WindowManager.LayoutParams panelLp;
    private WebView panelWeb;
    private boolean hiddenThisSession;
    private String lastError = "";

    OverlayController(Context context) {
        this.context = context;
        this.wm = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);
        this.prefs = new OverlayPrefs(context);
        this.dp = context.getResources().getDisplayMetrics().density;
    }

    // State, for the diagnostics screen and tests.
    boolean bubbleShown() { return bubble != null; }
    boolean panelShown() { return panel != null; }
    boolean hiddenThisSession() { return hiddenThisSession; }
    String lastError() { return lastError; }
    View bubbleView() { return bubble; }
    WindowManager.LayoutParams bubbleParams() { return bubbleLp; }
    View panelView() { return panel; }
    WindowManager.LayoutParams panelParams() { return panelLp; }

    /** The game came to the front. */
    void gameOpened() {
        hiddenThisSession = false;
        if (!prefs.enabled()) return;
        showBubble();
        if (prefs.autoOpen()) showPanel();
    }

    /** The game left the front (or detection stopped): remove everything. */
    void gameClosed() {
        hidePanel();
        if (bubble != null) {
            prefs.setBubble(bubbleLp.x, bubbleLp.y);
            safeRemove(bubble);
            bubble = null;
        }
    }

    /** Show the button now without the game, to try the overlay out. */
    void preview() {
        hiddenThisSession = false;
        showBubble();
    }

    /** Screen rotated or resized: keep the button on screen and resize the panel. */
    void onConfigurationChanged() {
        if (bubble != null) {
            clampBubble();
            safeUpdate(bubble, bubbleLp);
        }
        if (panel != null) {
            sizePanel();
            safeUpdate(panel, panelLp);
        }
    }

    boolean canDraw() {
        return Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(context);
    }

    private static int overlayType() {
        return Build.VERSION.SDK_INT >= 26 ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
    }

    // Window calls can fail if the permission was withdrawn a moment ago: never crash for that.
    private boolean safeAdd(View v, WindowManager.LayoutParams lp) {
        if (!canDraw()) {
            lastError = "Display over other apps is not allowed";
            return false;
        }
        try {
            wm.addView(v, lp);
            lastError = "";
            return true;
        } catch (RuntimeException e) { // BadTokenException, SecurityException, IllegalStateException
            lastError = "Android refused the overlay window: " + e.getMessage();
            return false;
        }
    }

    private void safeRemove(View v) {
        try {
            wm.removeViewImmediate(v);
        } catch (RuntimeException ignored) {
            // already gone
        }
    }

    private void safeUpdate(View v, WindowManager.LayoutParams lp) {
        try {
            wm.updateViewLayout(v, lp);
        } catch (RuntimeException ignored) {
            // not attached
        }
    }

    private void clampBubble() {
        DisplayMetrics m = context.getResources().getDisplayMetrics();
        bubbleLp.x = OverlayGeometry.clamp(bubbleLp.x, bubbleLp.width, m.widthPixels);
        bubbleLp.y = OverlayGeometry.clamp(bubbleLp.y, bubbleLp.height, m.heightPixels);
    }

    private void sizePanel() {
        DisplayMetrics m = context.getResources().getDisplayMetrics();
        int[] size = OverlayGeometry.panelSize(m.widthPixels, m.heightPixels);
        panelLp.width = size[0];
        panelLp.height = size[1];
    }

    @SuppressLint("ClickableViewAccessibility")
    private void showBubble() {
        if (bubble != null || hiddenThisSession) return;
        int size = (int) (52 * dp);
        TextView b = new TextView(context);
        b.setText("SP");
        b.setTextColor(Color.parseColor("#1B1B1D"));
        b.setTextSize(16);
        b.setGravity(Gravity.CENTER);
        b.setContentDescription("SPPD Modder menu");
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(Color.parseColor("#F2C230"));
        bg.setStroke((int) (3 * dp), Color.parseColor("#1B1B1D"));
        b.setBackground(bg);
        b.setAlpha(0.9f);

        bubbleLp = new WindowManager.LayoutParams(size, size, overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        bubbleLp.gravity = Gravity.TOP | Gravity.START;
        bubbleLp.x = prefs.bubbleX();
        bubbleLp.y = prefs.bubbleY();
        clampBubble(); // a position saved in the other orientation may be off screen now

        b.setOnTouchListener(new View.OnTouchListener() {
            float downX, downY;
            int startX, startY;
            boolean moved;

            @Override
            public boolean onTouch(View v, MotionEvent ev) {
                switch (ev.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = ev.getRawX();
                        downY = ev.getRawY();
                        startX = bubbleLp.x;
                        startY = bubbleLp.y;
                        moved = false;
                        return false; // let click / long-click see it too
                    case MotionEvent.ACTION_MOVE:
                        int dx = (int) (ev.getRawX() - downX), dy = (int) (ev.getRawY() - downY);
                        if (Math.abs(dx) > 8 * dp || Math.abs(dy) > 8 * dp) moved = true;
                        if (moved) {
                            bubbleLp.x = startX + dx;
                            bubbleLp.y = startY + dy;
                            clampBubble();
                            safeUpdate(v, bubbleLp);
                            v.cancelLongPress();
                            return true;
                        }
                        return false;
                    case MotionEvent.ACTION_UP:
                    case MotionEvent.ACTION_CANCEL:
                        if (moved) {
                            prefs.setBubble(bubbleLp.x, bubbleLp.y);
                            return true;
                        }
                        return false;
                    default:
                        return false;
                }
            }
        });
        b.setOnClickListener(v -> togglePanel());
        b.setOnLongClickListener(v -> {
            hideUntilNextLaunch();
            Toast.makeText(context, "SPPD Modder menu hidden until the game is opened again", Toast.LENGTH_SHORT).show();
            return true;
        });
        if (safeAdd(b, bubbleLp)) bubble = b;
    }

    void togglePanel() {
        if (panel == null) showPanel();
        else hidePanel();
    }

    void hideUntilNextLaunch() {
        hiddenThisSession = true;
        gameClosed();
    }

    private void showPanel() {
        if (panel != null) return;
        LinearLayout p = new LinearLayout(context) {
            @Override
            public boolean dispatchKeyEvent(KeyEvent event) {
                // Back closes the panel (and goes back inside it first, like a browser).
                if (event.getKeyCode() == KeyEvent.KEYCODE_BACK && event.getAction() == KeyEvent.ACTION_UP) {
                    if (panelWeb != null && panelWeb.canGoBack()) panelWeb.goBack();
                    else hidePanel();
                    return true;
                }
                return super.dispatchKeyEvent(event);
            }
        };
        p.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#1B1B1D"));
        bg.setCornerRadius(10 * dp);
        bg.setStroke((int) (2 * dp), Color.parseColor("#F2C230"));
        p.setBackground(bg);
        int pad = (int) (6 * dp);
        p.setPadding(pad, pad, pad, pad);

        LinearLayout head = new LinearLayout(context);
        head.setGravity(Gravity.CENTER_VERTICAL);
        Spinner pages = new Spinner(context);
        String[] labels = new String[OverlayPrefs.PAGES.length];
        for (int i = 0; i < labels.length; i++) labels[i] = OverlayPrefs.PAGES[i][0];
        ArrayAdapter<String> adapter = new ArrayAdapter<>(context, android.R.layout.simple_spinner_item, labels);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        pages.setAdapter(adapter);
        pages.setSelection(prefs.page(), false);
        pages.setBackgroundColor(Color.parseColor("#F0E8D0"));
        head.addView(pages, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        head.addView(button("Full app", v -> {
            String[] page = OverlayPrefs.PAGES[prefs.page()];
            hidePanel();
            context.startActivity(MainActivity.openPage(context, page[1], OverlayPrefs.fullAppFragment(page[2])));
        }));
        head.addView(button("✕", v -> hidePanel()));
        p.addView(head);

        WebView web = MainActivity.newWebView(context);
        p.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        pages.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override
            public void onItemSelected(AdapterView<?> parent, View view, int pos, long id) {
                if (pos != prefs.page()) {
                    prefs.setPage(pos);
                    loadPage();
                }
            }

            @Override
            public void onNothingSelected(AdapterView<?> parent) {}
        });

        // Focusable so text fields can be typed in; touches outside the panel still reach the game.
        panelLp = new WindowManager.LayoutParams(1, 1, overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL, PixelFormat.TRANSLUCENT);
        panelLp.gravity = Gravity.CENTER;
        panelLp.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE;
        sizePanel();
        if (!safeAdd(p, panelLp)) {
            web.destroy();
            return;
        }
        panel = p;
        panelWeb = web;
        loadPage();
    }

    private void loadPage() {
        if (panelWeb == null) return;
        if (!CanvasRuntime.isStarted()) {
            panelWeb.loadData("<body style='background:#1B1B1D;color:#F0E8D0;font-family:sans-serif'>"
                    + "<p>SPPD Modder is still starting. Close and reopen this panel in a moment.</p></body>", "text/html", "UTF-8");
            return;
        }
        String[] p = OverlayPrefs.PAGES[prefs.page()];
        panelWeb.loadUrl(CanvasRuntime.url(p[1], p[2]));
    }

    void hidePanel() {
        if (panel == null) return;
        safeRemove(panel);
        panelWeb.destroy();
        panel = null;
        panelWeb = null;
    }

    private Button button(String text, View.OnClickListener l) {
        Button b = new Button(context);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(l);
        return b;
    }
}
