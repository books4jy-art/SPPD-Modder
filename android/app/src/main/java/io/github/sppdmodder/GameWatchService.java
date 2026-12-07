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
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

/**
 * Watches which app is in front (Android usage access) and shows the SPPD Modder overlay while
 * Phone Destroyer is in front. When the game leaves the front, the overlay is removed and the
 * phone is back to normal. Nothing here reads from or writes to the game.
 */
public class GameWatchService extends Service {
    private static final String CHANNEL = "watch";
    private static final String ACTION_STOP = "stop";
    private static final long POLL_MS = 1200;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ForegroundTracker tracker = new ForegroundTracker(OverlayPrefs.GAME_PACKAGE);
    private UsageStatsManager usage;
    private OverlayController overlay;
    private long lastQuery;
    private boolean running;

    public static void start(Context c) {
        Intent i = new Intent(c, GameWatchService.class);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
        else c.startService(i);
    }

    public static void stop(Context c) {
        c.stopService(new Intent(c, GameWatchService.class));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            new OverlayPrefs(this).setEnabled(false);
            stopSelf();
            return START_NOT_STICKY;
        }
        startInForeground();
        if (!running) {
            running = true;
            usage = (UsageStatsManager) getSystemService(USAGE_STATS_SERVICE);
            overlay = new OverlayController(this);
            lastQuery = System.currentTimeMillis() - 60_000; // learn what is in front now
            new Thread(() -> {
                try {
                    CanvasRuntime.ensureStarted(this); // so the panel opens instantly
                } catch (Throwable ignored) {
                    // the panel shows the error when opened
                }
            }, "canvas-start").start();
            handler.post(this::poll);
        }
        return START_STICKY;
    }

    private void poll() {
        if (!running) return;
        long now = System.currentTimeMillis();
        try {
            UsageEvents events = usage.queryEvents(lastQuery, now);
            UsageEvents.Event e = new UsageEvents.Event();
            while (events.hasNextEvent()) {
                events.getNextEvent(e);
                int t = e.getEventType();
                if (t == UsageEvents.Event.MOVE_TO_FOREGROUND) tracker.onEvent(e.getPackageName(), ForegroundTracker.MOVED_TO_FOREGROUND);
                else if (t == UsageEvents.Event.MOVE_TO_BACKGROUND) tracker.onEvent(e.getPackageName(), ForegroundTracker.MOVED_TO_BACKGROUND);
            }
            lastQuery = now;
        } catch (SecurityException ignored) {
            // usage access was withdrawn: nothing can be detected
        }
        switch (tracker.settle()) {
            case GAME_OPENED:
                overlay.gameOpened();
                break;
            case GAME_CLOSED:
                overlay.gameClosed();
                break;
            default:
                break;
        }
        handler.postDelayed(this::poll, POLL_MS);
    }

    private void startInForeground() {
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
                .setContentText("The menu button appears while Phone Destroyer is open.")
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
        handler.removeCallbacksAndMessages(null);
        if (overlay != null) overlay.gameClosed();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
