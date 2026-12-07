package io.github.sppdmodder;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.AppOpsManager;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.Intent;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Process;

import androidx.test.core.app.ApplicationProvider;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ServiceController;
import org.robolectric.shadows.ShadowSettings;

import java.time.Duration;

/** Detection end to end: usage events in, overlay shown and removed. */
@RunWith(RobolectricTestRunner.class)
public class GameWatchServiceTest {
    private static final String GAME = OverlayPrefs.GAME_PACKAGE;
    private Context context;
    private OverlayPrefs prefs;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        ShadowSettings.setCanDrawOverlays(true);
        usageAccess(AppOpsManager.MODE_ALLOWED);
        prefs = new OverlayPrefs(context);
        prefs.setEnabled(true);
        prefs.setAutoOpen(false);
        PowerManager pm = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
        shadowOf(pm).setIsInteractive(true); // screen on: normal polling speed
    }

    private void usageAccess(int mode) {
        AppOpsManager ops = (AppOpsManager) context.getSystemService(Context.APP_OPS_SERVICE);
        shadowOf(ops).setMode(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.getPackageName(), mode);
    }

    private void event(String pkg, int type) {
        UsageStatsManager usm = (UsageStatsManager) context.getSystemService(Context.USAGE_STATS_SERVICE);
        shadowOf(usm).addEvent(pkg, System.currentTimeMillis(), type);
        try {
            Thread.sleep(3); // usage queries end just before "now": let the event fall inside the next one
        } catch (InterruptedException ignored) {
            Thread.currentThread().interrupt();
        }
    }

    private void idle(long ms) {
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(ms));
    }

    private ServiceController<GameWatchService> start(String action) {
        Intent i = new Intent(context, GameWatchService.class);
        if (action != null) i.setAction(action);
        return Robolectric.buildService(GameWatchService.class, i).create().startCommand(0, 1);
    }

    @Test
    public void showsWhileTheGameIsInFrontAndClearsWhenItLeaves() {
        GameWatchService s = start(null).get();
        idle(GameWatchService.POLL_MS);
        assertFalse(s.overlay().bubbleShown());
        event(GAME, UsageEvents.Event.MOVE_TO_FOREGROUND);
        idle(GameWatchService.POLL_MS + 10);
        assertTrue("fg=" + GameWatchService.STATUS.lastForeground + " problem=" + GameWatchService.STATUS.problem
                + " poll=" + GameWatchService.STATUS.lastPoll + " now=" + System.currentTimeMillis()
                + " err=" + s.overlay().lastError(), s.overlay().bubbleShown());
        assertTrue(GameWatchService.STATUS.gameInFront);
        assertEquals(GAME, GameWatchService.STATUS.lastForeground);
        event(GAME, UsageEvents.Event.MOVE_TO_BACKGROUND);
        event("com.android.launcher", UsageEvents.Event.MOVE_TO_FOREGROUND);
        idle(GameWatchService.POLL_MS + 10);
        assertFalse(s.overlay().bubbleShown());
        assertFalse(GameWatchService.STATUS.gameInFront);
    }

    @Test
    public void pausesWhenAPermissionIsWithdrawnAndResumes() {
        GameWatchService s = start(null).get();
        event(GAME, UsageEvents.Event.MOVE_TO_FOREGROUND);
        idle(GameWatchService.POLL_MS + 10);
        assertTrue(s.overlay().bubbleShown());
        ShadowSettings.setCanDrawOverlays(false);
        idle(GameWatchService.POLL_MS + 10);
        assertFalse(s.overlay().bubbleShown());
        assertEquals("display over other apps is off", GameWatchService.STATUS.problem);
        ShadowSettings.setCanDrawOverlays(true);
        usageAccess(AppOpsManager.MODE_IGNORED);
        idle(GameWatchService.IDLE_POLL_MS + 10);
        assertEquals("usage access is off", GameWatchService.STATUS.problem);
        usageAccess(AppOpsManager.MODE_ALLOWED);
        idle(GameWatchService.IDLE_POLL_MS + 10);
        assertEquals("", GameWatchService.STATUS.problem);
    }

    @Test
    public void screenOffPollsSlowly() {
        PowerManager pm = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
        shadowOf(pm).setIsInteractive(false);
        GameWatchService s = start(null).get();
        idle(10);
        long first = GameWatchService.STATUS.lastPoll;
        idle(GameWatchService.POLL_MS + 10);
        assertEquals(first, GameWatchService.STATUS.lastPoll);
        idle(GameWatchService.IDLE_POLL_MS);
        assertTrue(GameWatchService.STATUS.lastPoll > first);
    }

    @Test
    public void stopsItselfWhenTheOverlayIsOff() {
        prefs.setEnabled(false);
        GameWatchService s = start(null).get();
        assertTrue(shadowOf(s).isStoppedBySelf());
    }

    @Test
    public void notificationTurnOffDisablesTheOverlay() {
        GameWatchService s = start(GameWatchService.ACTION_STOP).get();
        assertTrue(shadowOf(s).isStoppedBySelf());
        assertFalse(prefs.enabled());
    }

    @Test
    public void previewShowsTheButtonForAMinuteThenStops() {
        prefs.setEnabled(false);
        GameWatchService s = start(GameWatchService.ACTION_PREVIEW).get();
        assertTrue(s.overlay().bubbleShown());
        idle(GameWatchService.PREVIEW_MS + 100);
        assertFalse(s.overlay().bubbleShown());
        assertTrue(shadowOf(s).isStoppedBySelf());
    }

    @Test
    public void restartAfterTheAppWasKilledWorks() {
        // Android restarts a sticky service with no intent after killing the process.
        ServiceController<GameWatchService> c = Robolectric.buildService(GameWatchService.class).create();
        GameWatchService s = c.get();
        s.onStartCommand(null, 0, 1);
        event(GAME, UsageEvents.Event.MOVE_TO_FOREGROUND);
        idle(GameWatchService.POLL_MS + 10);
        assertTrue(s.overlay().bubbleShown());
        c.destroy();
        assertFalse(s.overlay().bubbleShown());
        assertFalse(GameWatchService.STATUS.running);
    }
}
