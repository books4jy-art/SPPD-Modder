package io.github.sppdmodder;

import android.app.Activity;
import android.app.AppOpsManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Process;
import android.provider.Settings;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

/**
 * Android-only settings: Phone Destroyer detection and the optional overlay. Everything else
 * lives in the shared web pages so every front end gets it.
 */
public class OverlaySettingsActivity extends Activity {
    private OverlayPrefs prefs;
    private LinearLayout root;

    static boolean hasUsageAccess(Context c) {
        AppOpsManager ops = (AppOpsManager) c.getSystemService(APP_OPS_SERVICE);
        int mode = Build.VERSION.SDK_INT >= 29
                ? ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName())
                : ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName());
        return mode == AppOpsManager.MODE_ALLOWED;
    }

    static boolean canDrawOverlays(Context c) {
        return Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(c);
    }

    static boolean permissionsGranted(Context c) {
        return missingPermission(c) == null;
    }

    /** null if detection and overlay can work, otherwise what is missing. */
    static String missingPermission(Context c) {
        if (!hasUsageAccess(c)) return "usage access is off";
        if (!canDrawOverlays(c)) return "display over other apps is off";
        return null;
    }

    static boolean gameInstalled(Context c) {
        try {
            c.getPackageManager().getPackageInfo(OverlayPrefs.GAME_PACKAGE, 0);
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setTitle("Game overlay");
        prefs = new OverlayPrefs(this);
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        build(); // permissions may have changed in system settings
    }

    private void build() {
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        root.setPadding(pad, pad, pad, pad);
        root.setBackgroundColor(Color.parseColor("#F0E8D0"));

        text("Phone Destroyer detection and overlay", 20);
        text("When this is on, a small SP button appears over South Park: Phone Destroyer while it is open. "
                + "Tap it for the SPPD Modder menu, drag it to move it, long-press it to hide it until the game is opened again. "
                + "It is removed as soon as you leave the game.\n\n"
                + "The overlay is a separate window on top of the game. It cannot see inside the game or change it; "
                + "plugins act through the sandbox or your server's tester token, as in the full app.", 14);

        boolean installed = gameInstalled(this);
        text("Phone Destroyer (" + OverlayPrefs.GAME_PACKAGE + "): " + (installed ? "installed" : "not found on this device"), 14);
        if (installed) {
            button("Open Phone Destroyer", v -> {
                Intent i = getPackageManager().getLaunchIntentForPackage(OverlayPrefs.GAME_PACKAGE);
                if (i != null) startActivity(i);
            });
        }

        boolean usage = hasUsageAccess(this), draw = canDrawOverlays(this);
        text("1. Usage access (to notice when the game is in front): " + (usage ? "granted" : "needed"), 15);
        if (!usage) button("Grant usage access", v -> startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)));
        text("2. Display over other apps (to draw the button): " + (draw ? "granted" : "needed"), 15);
        if (!draw && Build.VERSION.SDK_INT >= 23) {
            button("Grant display over other apps", v -> startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:" + getPackageName()))));
        }

        CheckBox enabled = new CheckBox(this);
        enabled.setText("Show the SPPD Modder menu over Phone Destroyer");
        enabled.setChecked(prefs.enabled() && usage && draw);
        enabled.setEnabled(usage && draw);
        enabled.setOnCheckedChangeListener((b, on) -> {
            prefs.setEnabled(on);
            if (on) GameWatchService.start(this);
            else GameWatchService.stop(this);
        });
        root.addView(enabled);

        CheckBox auto = new CheckBox(this);
        auto.setText("Open the menu panel as soon as the game starts");
        auto.setChecked(prefs.autoOpen());
        auto.setOnCheckedChangeListener((b, on) -> prefs.setAutoOpen(on));
        root.addView(auto);

        text("Page the menu opens on:", 15);
        Spinner page = new Spinner(this);
        String[] labels = new String[OverlayPrefs.PAGES.length];
        for (int i = 0; i < labels.length; i++) labels[i] = OverlayPrefs.PAGES[i][0];
        ArrayAdapter<String> a = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, labels);
        a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        page.setAdapter(a);
        page.setSelection(prefs.page(), false);
        page.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override
            public void onItemSelected(AdapterView<?> p, View v, int pos, long id) { prefs.setPage(pos); }

            @Override
            public void onNothingSelected(AdapterView<?> p) {}
        });
        root.addView(page);

        button("Reset menu button position", v -> prefs.setBubble(0, 300));

        text("Testing", 17);
        button("Show the menu button now for 1 minute (preview)", v -> {
            if (!permissionsGranted(this)) {
                android.widget.Toast.makeText(this, "Grant both permissions first", android.widget.Toast.LENGTH_SHORT).show();
                return;
            }
            GameWatchService.preview(this);
            moveTaskToBack(true); // go to the home screen so the button can be seen
        });
        GameWatchService.Status st = GameWatchService.STATUS;
        String seen = st.lastPoll == 0 ? "never"
                : ((System.currentTimeMillis() - st.lastPoll) / 1000) + " s ago";
        text("Detection running: " + (st.running ? "yes" : "no")
                + "\nLast check: " + seen
                + "\nApp in front at the last check: " + (st.lastForeground.isEmpty() ? "unknown" : st.lastForeground)
                + "\nPhone Destroyer in front: " + (st.gameInFront ? "yes" : "no")
                + (st.problem.isEmpty() ? "" : "\nPaused because " + st.problem)
                + "\n\nReopen this screen to refresh.", 13);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(root);
        setContentView(scroll);
    }

    private void text(String s, int size) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(Color.parseColor("#1B1B1D"));
        t.setPadding(0, 10, 0, 10);
        root.addView(t);
    }

    private void button(String s, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setOnClickListener(l);
        root.addView(b);
    }
}
