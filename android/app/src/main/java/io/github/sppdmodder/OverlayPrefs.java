package io.github.sppdmodder;

import android.content.Context;
import android.content.SharedPreferences;

/** The user's overlay choices, kept between sessions. */
public final class OverlayPrefs {
    public static final String GAME_PACKAGE = "com.ubisoft.dragonfire"; // from the 5.4.2 XAPK manifest

    /** Pages the overlay can open: label, path, fragment (see /api/host). */
    public static final String[][] PAGES = {
            {"Plugin list", "/", "compact=1"},
            {"Card Lab", "/", "plugin=card_lab&compact=1"},
            {"Test Resources", "/", "plugin=test_resources&compact=1"},
            {"Energy Lab", "/", "plugin=energy_lab&compact=1"},
            {"Server Inspector", "/", "plugin=server_inspector&compact=1"},
            {"Sandbox: battle", "/sandbox", "tab=battle"},
            {"Sandbox: collection", "/sandbox", "tab=collection"},
    };

    /** The same page without compact mode, for the full app ("plugin=card_lab&compact=1" -> "plugin=card_lab"). */
    public static String fullAppFragment(String fragment) {
        StringBuilder out = new StringBuilder();
        for (String part : fragment.split("&")) {
            if (part.isEmpty() || part.equals("compact=1")) continue;
            if (out.length() > 0) out.append('&');
            out.append(part);
        }
        return out.toString();
    }

    private final SharedPreferences p;

    public OverlayPrefs(Context context) {
        p = context.getApplicationContext().getSharedPreferences("overlay", Context.MODE_PRIVATE);
    }

    public boolean enabled() { return p.getBoolean("enabled", false); }
    public void setEnabled(boolean v) { p.edit().putBoolean("enabled", v).apply(); }

    /** Open the menu panel straight away when the game starts (otherwise only the button). */
    public boolean autoOpen() { return p.getBoolean("auto_open", false); }
    public void setAutoOpen(boolean v) { p.edit().putBoolean("auto_open", v).apply(); }

    public int page() { return Math.max(0, Math.min(PAGES.length - 1, p.getInt("page", 1))); }
    public void setPage(int i) { p.edit().putInt("page", i).apply(); }

    public int bubbleX() { return p.getInt("bubble_x", 0); }
    public int bubbleY() { return p.getInt("bubble_y", 300); }
    public void setBubble(int x, int y) { p.edit().putInt("bubble_x", x).putInt("bubble_y", y).apply(); }
}
