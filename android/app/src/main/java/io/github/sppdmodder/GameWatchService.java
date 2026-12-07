package io.github.sppdmodder;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.content.res.Configuration;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

/**
 * Watches which app is in front (Android usage access) and shows the SPPD Modder overlay while
 * Phone Destroyer is in front. When the game leaves the front, the overlay is removed and the
 * phone is back to normal. Nothing here reads from or writes to the game.
 */
public class GameWatchService extends Service {
    static final String ACTION_STOP = "stop";
    static final String ACTION_PREVIEW = "preview";
    static final long POLL_MS = 1200;
    static final long IDLE_POLL_MS = 5000;   // screen off or a permission missing
    static final long PREVIEW_MS = 60_000;
    private static final String CHANNEL = "watch";

    /** What the service last saw, for the diagnostics in the overlay settings. */
    static final class Status {
        volatile boolean running;
        volatile String lastForeground = "";
        volatile long lastPoll;
        volatile boolean gameInFront;
        volatile String problem = "";
    }

    static final Status STATUS = new Status();

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ForegroundTracker tracker = new ForegroundTracker(OverlayPrefs.GAME_PACKAGE);
    private final Runnable endPreview = this::endPreview;
    private UsageStatsManager usage;
    private OverlayController overlay;
    private long lastQuery;
    private boolean running;
    private String shownProblem;

    public static void start(Context c) {
        Intent i = new Intent(c, GameWatchService.class);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
        else c.startService(i);
    }

    public static void stop(Context c) {
        c.stopService(new Intent(c, GameWatchService.class));
    }

    /** Shows the menu button for a minute without the game, to try the overlay out. */
    public static void preview(Context c) {
        Intent i = new Intent(c, GameWatchService.class).setAction(ACTION_PREVIEW);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
        else c.startService(i);
    }

    private void endPreview() {
        if (overlay != null && !tracker.watchedInFront()) overlay.gameClosed();
        if (!new OverlayPrefs(this).enabled()) stopSelf(); // started only for the preview
    }

    OverlayController overlay() {
        return overlay;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startInForeground("The menu button appears while Phone Destroyer is open.");
        String action = intent == null ? null : intent.getAction();
        OverlayPrefs prefs = new OverlayPrefs(this);
        if (ACTION_STOP.equals(action)) {
            prefs.setEnabled(false);
            stopSelf();
            return START_NOT_STICKY;
        }
        // Restarted by Android after the user switched the overlay off: do nothing.
        if (!prefs.enabled() && !ACTION_PREVIEW.equals(action)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            STATUS.running = true;
            usage = (UsageStatsManager) getSystemService(USAGE_STATS_SERVICE);
            overlay = new OverlayController(this);
            lastQuery = System.currentTimeMillis() - 60_000; // learn what is in front now
            new Thread(() -> {
                try {
                    CanvasRuntime.ensureStarted(this); // so the panel opens instantly
                } catch (Throwable ignored) {
                    // the panel shows that it is still starting
                }
            }, "canvas-start").start();
            handler.post(this::poll);
        }
        if (ACTION_PREVIEW.equals(action)) {
            overlay.preview();
            handler.removeCallbacks(endPreview);
            handler.postDelayed(endPreview, PREVIEW_MS);
        }
        return START_STICKY;
    }

    private void poll() {
        if (!running) return;
        long now = System.currentTimeMillis();
        STATUS.lastPoll = now;
        String problem = OverlaySettingsActivity.missingPermission(this);
        if (problem != null) {
            // Permission withdrawn in system settings: show nothing until it is back.
            overlay.gameClosed();
            STATUS.problem = problem;
            notifyProblem(problem);
            handler.postDelayed(this::poll, IDLE_POLL_MS);
            return;
        }
        STATUS.problem = "";
        notifyProblem(null);
        UsageEvents events = usage.queryEvents(lastQuery, now);
        UsageEvents.Event e = new UsageEvents.Event();
        while (events != null && events.hasNextEvent()) {
            events.getNextEvent(e);
            int kind = ForegroundTracker.classify(e.getEventType());
            if (kind != 0) tracker.onEvent(e.getPackageName(), kind);
        }
        lastQuery = now;
        STATUS.lastForeground = tracker.current() == null ? "" : tracker.current();
        switch (tracker.settle()) {
            case GAME_OPENED:
                handler.removeCallbacks(endPreview);
                overlay.gameOpened();
                break;
            case GAME_CLOSED:
                overlay.gameClosed();
                break;
            default:
                break;
        }
        STATUS.gameInFront = tracker.watchedInFront();
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        boolean screenOn = pm == null || pm.isInteractive();
        handler.postDelayed(this::poll, screenOn ? POLL_MS : IDLE_POLL_MS);
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        if (overlay != null) overlay.onConfigurationChanged();
    }

    private void notifyProblem(String problem) {
        if (problem == null ? shownProblem == null : problem.equals(shownProblem)) return;
        shownProblem = problem;
        startInForeground(problem == null ? "The menu button appears while Phone Destroyer is open."
                : "Paused: " + problem + ". Open to fix.");
    }

    private void startInForeground(String text) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(new NotificationChannel(CHANNEL, "Game detection", NotificationManager.IMPORTANCE_MIN));
            b = new Notification.Builder(this, CHANNEL);
        } else {
            b = new Notification.Builder(this);
        }
        int pf = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, OverlaySettingsActivity.class), pf);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, GameWatchService.class).setAction(ACTION_STOP), pf);
        Notification n = b.setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle("SPPD Modder overlay is on")
                .setContentText(text)
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(null, "Turn off", stop).build())
                .setOngoing(true)
                .build();
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, n);
    }

    @Override
    public void onDestroy() {
        running = false;
        STATUS.running = false;
        STATUS.gameInFront = false;
        handler.removeCallbacksAndMessages(null);
        if (overlay != null) overlay.gameClosed();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
