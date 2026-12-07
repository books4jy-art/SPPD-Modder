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
    private WebView panelWeb;
    private boolean hiddenThisSession;

    OverlayController(Context context) {
        this.context = context;
        this.wm = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);
        this.prefs = new OverlayPrefs(context);
        this.dp = context.getResources().getDisplayMetrics().density;
    }

    void gameOpened() {
        hiddenThisSession = false;
        if (!prefs.enabled() || !canDraw()) return;
        showBubble();
        if (prefs.autoOpen()) showPanel();
    }

    void gameClosed() {
        hidePanel();
        if (bubble != null) {
            wm.removeView(bubble);
            bubble = null;
        }
    }

    private boolean canDraw() {
        return Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(context);
    }

    private static int overlayType() {
        return Build.VERSION.SDK_INT >= 26 ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
    }

    @SuppressLint("ClickableViewAccessibility")
    private void showBubble() {
        if (bubble != null || hiddenThisSession) return;
        int size = (int) (52 * dp);
        bubble = new TextView(context);
        bubble.setText("SP");
        bubble.setTextColor(Color.parseColor("#1B1B1D"));
        bubble.setTextSize(16);
        bubble.setGravity(Gravity.CENTER);
        bubble.setContentDescription("SPPD Modder menu");
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(Color.parseColor("#F2C230"));
        bg.setStroke((int) (3 * dp), Color.parseColor("#1B1B1D"));
        bubble.setBackground(bg);
        bubble.setAlpha(0.9f);

        bubbleLp = new WindowManager.LayoutParams(size, size, overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        bubbleLp.gravity = Gravity.TOP | Gravity.START;
        bubbleLp.x = prefs.bubbleX();
        bubbleLp.y = prefs.bubbleY();

        bubble.setOnTouchListener(new View.OnTouchListener() {
            float downX, downY;
            int startX, startY;
            boolean moved;

            @Override
            public boolean onTouch(View v, MotionEvent ev) {
                switch (ev.getAction()) {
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
                            wm.updateViewLayout(bubble, bubbleLp);
                            v.cancelLongPress();
                            return true;
                        }
                        return false;
                    case MotionEvent.ACTION_UP:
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
        bubble.setOnClickListener(v -> {
            if (panel == null) showPanel();
            else hidePanel();
        });
        bubble.setOnLongClickListener(v -> {
            hiddenThisSession = true;
            gameClosed();
            Toast.makeText(context, "SPPD Modder menu hidden until the game is opened again", Toast.LENGTH_SHORT).show();
            return true;
        });
        wm.addView(bubble, bubbleLp);
    }

    private void showPanel() {
        if (panel != null) return;
        DisplayMetrics m = context.getResources().getDisplayMetrics();
        panel = new LinearLayout(context);
        panel.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#1B1B1D"));
        bg.setCornerRadius(10 * dp);
        bg.setStroke((int) (2 * dp), Color.parseColor("#F2C230"));
        panel.setBackground(bg);
        int pad = (int) (6 * dp);
        panel.setPadding(pad, pad, pad, pad);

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
            String[] p = OverlayPrefs.PAGES[prefs.page()];
            context.startActivity(MainActivity.openPage(context, p[1], p[2].replace("compact=1", "").replaceAll("&$", "")));
        }));
        head.addView(button("✕", v -> hidePanel()));
        panel.addView(head);

        panelWeb = MainActivity.newWebView(context);
        panel.addView(panelWeb, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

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
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                (int) (m.widthPixels * 0.92), (int) (m.heightPixels * 0.78), overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL, PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.CENTER;
        lp.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE;
        wm.addView(panel, lp);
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

    private void hidePanel() {
        if (panel == null) return;
        wm.removeView(panel);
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
