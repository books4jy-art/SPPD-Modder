package io.github.sppdmodder.orchard;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

/** The game's screen. A day passes every 5 seconds. Orchard Wire is on only when the game was
 *  started by the host with a key ("ORCHARD_KEY" extra); started from the home screen it is a
 *  plain game nobody can connect to. */
public class OrchardActivity extends Activity implements Orchard.Listener {
    public static final String KEY_EXTRA = "ORCHARD_KEY";
    static final long DAY_MS = 5000;

    private final Handler main = new Handler(Looper.getMainLooper());
    private TextView status, wire;
    private WireServer server;
    private final Runnable day = new Runnable() {
        @Override public void run() { Orchard.INSTANCE.newDay(); show(); main.postDelayed(this, DAY_MS); }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        TextView title = new TextView(this);
        title.setText("Pocket Orchard\n(a test app, not Phone Destroyer)");
        title.setGravity(Gravity.CENTER);
        status = new TextView(this);
        status.setTextSize(20);
        status.setGravity(Gravity.CENTER);
        wire = new TextView(this);
        wire.setGravity(Gravity.CENTER);
        root.addView(title);
        root.addView(status);
        for (String c : Orchard.COMMANDS) {
            Button b = new Button(this);
            b.setText(c);
            b.setOnClickListener(v -> { try { Orchard.INSTANCE.command(c); } catch (Orchard.GameException ignored) { } show(); });
            root.addView(b);
        }
        root.addView(wire);
        setContentView(root);
        Orchard.INSTANCE.addListener(this);
        startWire(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        startWire(intent);
    }

    private void startWire(Intent intent) {
        String key = intent == null ? null : intent.getStringExtra(KEY_EXTRA);
        if (key == null || key.length() < 16) {
            wire.setText(server == null ? "Orchard Wire off (not started by SPPD Modder)" : wire.getText());
            return;
        }
        if (server != null) server.stop();
        server = new WireServer(this, key, installedVersion());
        try {
            server.start();
            wire.setText("Orchard Wire on");
        } catch (java.io.IOException e) {
            wire.setText("Orchard Wire could not start: " + e.getMessage());
        }
    }

    /** The version the game reports: its own installed versionName. */
    String installedVersion() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            return "0.0.0";
        }
    }

    String statusText() {
        try {
            JSONObject s = Orchard.INSTANCE.look(new String[]{"*"});
            return "Day " + s.getInt("day") + "\nWater " + s.getInt("water") + "\nTrees " + s.getInt("trees")
                    + "\nFruit " + s.getInt("fruit") + "\nBasket " + s.getInt("basket");
        } catch (Exception e) {
            return "?";
        }
    }

    private void show() { status.setText(statusText()); }

    @Override public void onEvent(JSONObject event) { main.post(this::show); }
    @Override protected void onResume() { super.onResume(); show(); main.postDelayed(day, DAY_MS); }
    @Override protected void onPause() { main.removeCallbacks(day); super.onPause(); }

    @Override
    protected void onDestroy() {
        Orchard.INSTANCE.removeListener(this);
        if (server != null) server.stop();
        super.onDestroy();
    }
}
