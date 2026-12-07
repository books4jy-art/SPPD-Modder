package io.github.sppdmodder;

/**
 * Works out which app is in front from Android's usage events, and reports when a watched app
 * (Phone Destroyer) comes to the front or leaves it. Pure Java so it can be unit-tested.
 *
 * Detection only says THAT the game is in front. It gives no access to the game itself.
 */
public final class ForegroundTracker {
    public static final int MOVED_TO_FOREGROUND = 1; // UsageEvents.Event.MOVE_TO_FOREGROUND / ACTIVITY_RESUMED
    public static final int MOVED_TO_BACKGROUND = 2; // UsageEvents.Event.MOVE_TO_BACKGROUND / ACTIVITY_PAUSED

    public enum Change { NONE, GAME_OPENED, GAME_CLOSED }

    // android.app.usage.UsageEvents.Event types (values are part of the public Android API).
    static final int EVENT_ACTIVITY_RESUMED = 1;   // MOVE_TO_FOREGROUND before Android 10
    static final int EVENT_ACTIVITY_PAUSED = 2;    // MOVE_TO_BACKGROUND before Android 10
    static final int EVENT_ACTIVITY_STOPPED = 23;  // Android 10+

    /** Maps a usage event type to MOVED_TO_FOREGROUND, MOVED_TO_BACKGROUND or 0 (ignore). */
    public static int classify(int usageEventType) {
        switch (usageEventType) {
            case EVENT_ACTIVITY_RESUMED:
                return MOVED_TO_FOREGROUND;
            case EVENT_ACTIVITY_PAUSED:
            case EVENT_ACTIVITY_STOPPED:
                return MOVED_TO_BACKGROUND;
            default:
                return 0;
        }
    }

    private final String watched;
    private String current;
    private boolean watchedInFront;

    public ForegroundTracker(String watchedPackage) {
        this.watched = watchedPackage;
    }

    /** Sets the starting state (e.g. from the most recently used app). */
    public void assume(String foregroundPackage) {
        current = foregroundPackage;
        watchedInFront = watched.equals(current);
    }

    /** Feeds one usage event, oldest first. */
    public void onEvent(String packageName, int type) {
        if (packageName == null) return;
        if (type == MOVED_TO_FOREGROUND) {
            current = packageName;
        } else if (type == MOVED_TO_BACKGROUND && packageName != null && packageName.equals(current)) {
            current = null; // e.g. screen off or home screen with no further event yet
        }
    }

    /** Call after feeding a batch of events: what changed for the watched app. */
    public Change settle() {
        boolean now = watched.equals(current);
        Change change = now == watchedInFront ? Change.NONE : (now ? Change.GAME_OPENED : Change.GAME_CLOSED);
        watchedInFront = now;
        return change;
    }

    public boolean watchedInFront() {
        return watchedInFront;
    }

    public String current() {
        return current;
    }
}
