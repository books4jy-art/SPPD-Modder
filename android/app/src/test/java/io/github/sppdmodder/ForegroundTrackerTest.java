package io.github.sppdmodder;

import static io.github.sppdmodder.ForegroundTracker.Change.GAME_CLOSED;
import static io.github.sppdmodder.ForegroundTracker.Change.GAME_OPENED;
import static io.github.sppdmodder.ForegroundTracker.Change.NONE;
import static io.github.sppdmodder.ForegroundTracker.MOVED_TO_BACKGROUND;
import static io.github.sppdmodder.ForegroundTracker.MOVED_TO_FOREGROUND;
import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class ForegroundTrackerTest {
    private static final String GAME = "com.ubisoft.dragonfire";

    @Test
    public void opensAndClosesWithTheGame() {
        ForegroundTracker t = new ForegroundTracker(GAME);
        t.onEvent("com.android.launcher", MOVED_TO_FOREGROUND);
        assertEquals(NONE, t.settle());
        t.onEvent("com.android.launcher", MOVED_TO_BACKGROUND);
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        assertEquals(GAME_OPENED, t.settle());
        assertEquals(NONE, t.settle());
        t.onEvent(GAME, MOVED_TO_BACKGROUND);
        t.onEvent("com.android.launcher", MOVED_TO_FOREGROUND);
        assertEquals(GAME_CLOSED, t.settle());
    }

    @Test
    public void screenOffClosesAndBriefSwitchInOneBatchIsIgnored() {
        ForegroundTracker t = new ForegroundTracker(GAME);
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        assertEquals(GAME_OPENED, t.settle());
        t.onEvent(GAME, MOVED_TO_BACKGROUND); // screen off: no new foreground app
        assertEquals(GAME_CLOSED, t.settle());
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        t.settle();
        // Out and back within one poll: still in the game, nothing to do.
        t.onEvent(GAME, MOVED_TO_BACKGROUND);
        t.onEvent("com.example.other", MOVED_TO_FOREGROUND);
        t.onEvent("com.example.other", MOVED_TO_BACKGROUND);
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        assertEquals(NONE, t.settle());
    }

    @Test
    public void usageEventTypesAreClassified() {
        assertEquals(MOVED_TO_FOREGROUND, ForegroundTracker.classify(1));
        assertEquals(MOVED_TO_BACKGROUND, ForegroundTracker.classify(2));
        assertEquals(MOVED_TO_BACKGROUND, ForegroundTracker.classify(23)); // ACTIVITY_STOPPED
        assertEquals(0, ForegroundTracker.classify(5));  // configuration change: ignored
    }

    @Test
    public void gameCrashOrForceStopHandsTheScreenToAnotherApp() {
        ForegroundTracker t = new ForegroundTracker(GAME);
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        t.settle();
        // The game process dies without a pause event; Android resumes the launcher.
        t.onEvent("com.android.launcher", MOVED_TO_FOREGROUND);
        assertEquals(GAME_CLOSED, t.settle());
        t.onEvent(null, MOVED_TO_FOREGROUND); // malformed event: ignored
        assertEquals(NONE, t.settle());
    }

    @Test
    public void lateBackgroundEventOfAnotherAppDoesNotHideTheGame() {
        ForegroundTracker t = new ForegroundTracker(GAME);
        t.onEvent(GAME, MOVED_TO_FOREGROUND);
        t.onEvent("com.android.launcher", MOVED_TO_BACKGROUND);
        assertEquals(GAME_OPENED, t.settle());
    }
}
