package io.github.sppdmodder.testgame;

import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

/** The game's only screen: shows the state and lets the player play or pause. */
public class GameActivity extends Activity implements TestGame.Listener {
    private final Handler main = new Handler(Looper.getMainLooper());
    private TextView status;
    private final Runnable refresh = new Runnable() {
        @Override public void run() { show(); main.postDelayed(this, 500); }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        TextView title = new TextView(this);
        title.setText("SPPD Modder Test Game\n(a test app, not Phone Destroyer)");
        title.setGravity(Gravity.CENTER);
        status = new TextView(this);
        status.setTextSize(20);
        status.setGravity(Gravity.CENTER);
        Button play = new Button(this);
        play.setText("Play (2 energy → 10 coins)");
        play.setOnClickListener(v -> { try { TestGame.INSTANCE.play(); } catch (Exception ignored) { } show(); });
        Button pause = new Button(this);
        pause.setText("Pause / resume");
        pause.setOnClickListener(v -> {
            try {
                boolean p = TestGame.INSTANCE.state().getBoolean("paused");
                TestGame.INSTANCE.handle("action.run", new JSONObject().put("name", p ? "resume" : "pause"));
            } catch (Exception ignored) { }
            show();
        });
        root.addView(title);
        root.addView(status);
        root.addView(play);
        root.addView(pause);
        setContentView(root);
        TestGame.INSTANCE.setListener(this);
    }

    String statusText() {
        try {
            JSONObject s = TestGame.INSTANCE.state();
            return "Coins " + s.getInt("coins") + "\nEnergy " + s.getInt("energy") + " / " + s.getInt("energy_max")
                    + "\nScore " + s.getInt("score") + (s.getBoolean("paused") ? "\nPAUSED" : "");
        } catch (Exception e) {
            return "?";
        }
    }

    private void show() { status.setText(statusText()); }

    @Override protected void onResume() { super.onResume(); main.post(refresh); }
    @Override protected void onPause() { main.removeCallbacks(refresh); super.onPause(); }

    @Override public void onChanged() { main.post(this::show); }

    @Override public void onCloseRequested() { main.post(this::finishAndRemoveTask); }

    @Override
    protected void onDestroy() {
        TestGame.INSTANCE.setListener(null);
        super.onDestroy();
    }
}
