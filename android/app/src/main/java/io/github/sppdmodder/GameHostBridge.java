package io.github.sppdmodder;

import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Looper;

import io.github.sppdmodder.gamelink.GameLinkClient;

/**
 * What the Python game host (canvas/host/platforms.py, AndroidPlatform) may ask Android to do.
 * Only ordinary, documented app-to-app mechanisms:
 *  - read another app's version (PackageManager; the package must be listed in <queries>),
 *  - start it with its normal launcher intent,
 *  - start it with extras for the game itself (e.g. the Orchard Wire key),
 *  - bind to a GameLink service the game itself exports (signature-protected),
 *  - connect to a local socket the game itself listens on (Orchard Wire), checking who listens,
 *  - ask usage access whether it is in front (only if the user granted usage access).
 * Nothing here can read or change another app's memory, files or screen.
 */
public final class GameHostBridge {
    private final Context context;

    public GameHostBridge(Context context) {
        this.context = context.getApplicationContext();
    }

    /** versionName of an installed package, or null if it is not installed or not visible to us. */
    public String packageVersion(String pkg) {
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(pkg, 0);
            return info.versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return null;
        }
    }

    /** Starts the app the way the home screen does. False if it has no launcher activity. */
    public boolean launch(String pkg) {
        Intent intent = context.getPackageManager().getLaunchIntentForPackage(pkg);
        if (intent == null) return false;
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            context.startActivity(intent);
            return true;
        } catch (RuntimeException e) {
            return false;
        }
    }

    /** Like launch, with string extras (a JSON object) for the game. Uses an explicit package, so
     *  only that app receives them. */
    public boolean launchWithExtras(String pkg, String extrasJson) {
        Intent intent = context.getPackageManager().getLaunchIntentForPackage(pkg);
        if (intent == null) return false;
        try {
            org.json.JSONObject extras = new org.json.JSONObject(extrasJson);
            java.util.Iterator<String> keys = extras.keys();
            while (keys.hasNext()) {
                String k = keys.next();
                intent.putExtra(k, extras.getString(k));
            }
        } catch (org.json.JSONException e) {
            return false;
        }
        intent.setPackage(pkg).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            context.startActivity(intent);
            return true;
        } catch (RuntimeException e) {
            return false;
        }
    }

    /** An Orchard Wire line connection, or null. Not on the main thread. */
    public WireClient openWire(String socketName, String pkg, int timeoutMs) {
        if (Looper.myLooper() == Looper.getMainLooper()) throw new IllegalStateException("openWire blocks: not on the main thread");
        return WireClient.connect(context, socketName, pkg);
    }

    /** A GameLink connection, or null if the game offers none to this app. Not on the main thread. */
    public GameLinkClient openLink(String pkg, int timeoutMs) {
        if (Looper.myLooper() == Looper.getMainLooper()) throw new IllegalStateException("openLink blocks: not on the main thread");
        return GameLinkClient.bind(context, pkg, timeoutMs);
    }

    /** 1 = in front, 0 = not, -1 = unknown (no usage access). */
    public int foregroundState(String pkg) {
        if (!OverlaySettingsActivity.hasUsageAccess(context)) return -1;
        UsageStatsManager usage = (UsageStatsManager) context.getSystemService(Context.USAGE_STATS_SERVICE);
        if (usage == null) return -1;
        long now = System.currentTimeMillis();
        UsageEvents events;
        try {
            events = usage.queryEvents(now - 6 * 3600_000L, now);
        } catch (SecurityException e) {
            return -1;
        }
        if (events == null) return -1;
        ForegroundTracker tracker = new ForegroundTracker(pkg);
        UsageEvents.Event e = new UsageEvents.Event();
        while (events.hasNextEvent()) {
            events.getNextEvent(e);
            int type = ForegroundTracker.classify(e.getEventType());
            if (type != 0) {
                tracker.onEvent(e.getPackageName(), type);
            }
        }
        tracker.settle();
        return tracker.watchedInFront() ? 1 : 0;
    }
}
