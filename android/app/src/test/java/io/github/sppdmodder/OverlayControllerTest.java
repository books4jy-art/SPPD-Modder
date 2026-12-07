package io.github.sppdmodder;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.content.Context;
import android.os.Looper;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

import androidx.test.core.app.ApplicationProvider;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowSettings;

/** The overlay window logic, run against Robolectric's Android framework (no device needed). */
@RunWith(RobolectricTestRunner.class)
@Config(qualifiers = "w400dp-h800dp-port-xhdpi")
public class OverlayControllerTest {
    private Context context;
    private OverlayPrefs prefs;
    private OverlayController overlay;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        ShadowSettings.setCanDrawOverlays(true);
        prefs = new OverlayPrefs(context);
        prefs.setEnabled(true);
        prefs.setAutoOpen(false);
        overlay = new OverlayController(context);
    }

    private static void idle() {
        shadowOf(Looper.getMainLooper()).idle(); // let Android attach and detach the windows
    }

    private DisplayMetrics screen() {
        return context.getResources().getDisplayMetrics();
    }

    @Test
    public void buttonFollowsTheGame() {
        overlay.gameOpened();
        idle();
        assertTrue(overlay.bubbleShown());
        assertTrue(overlay.bubbleView().isAttachedToWindow());
        assertFalse(overlay.panelShown());
        View bubble = overlay.bubbleView();
        overlay.gameClosed();
        idle();
        assertFalse(overlay.bubbleShown());
        assertFalse(bubble.isAttachedToWindow());
        overlay.gameClosed(); // closing twice is harmless
    }

    @Test
    public void nothingWhenSwitchedOff() {
        prefs.setEnabled(false);
        overlay.gameOpened();
        assertFalse(overlay.bubbleShown());
    }

    @Test
    public void tapOpensAndClosesThePanel_autoOpenOpensIt() {
        overlay.gameOpened();
        overlay.bubbleView().performClick();
        idle();
        assertTrue(overlay.panelShown());
        assertTrue(overlay.panelView().isAttachedToWindow());
        overlay.bubbleView().performClick();
        assertFalse(overlay.panelShown());
        overlay.gameClosed();
        prefs.setAutoOpen(true);
        overlay.gameOpened();
        assertTrue(overlay.panelShown());
        overlay.gameClosed();
        assertFalse(overlay.panelShown());
    }

    @Test
    public void backKeyClosesThePanel() {
        overlay.gameOpened();
        overlay.togglePanel();
        View panel = overlay.panelView();
        panel.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_BACK));
        panel.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_BACK));
        assertFalse(overlay.panelShown());
        assertTrue(overlay.bubbleShown());
    }

    @Test
    public void longPressHidesUntilTheGameIsOpenedAgain() {
        overlay.gameOpened();
        overlay.bubbleView().performLongClick();
        assertFalse(overlay.bubbleShown());
        assertTrue(overlay.hiddenThisSession());
        overlay.gameClosed();
        overlay.gameOpened(); // next launch
        assertTrue(overlay.bubbleShown());
    }

    @Test
    public void dragMovesClampsAndRemembersThePosition() {
        prefs.setBubble(10, 10);
        overlay.gameOpened();
        View b = overlay.bubbleView();
        long t = SystemClock.uptimeMillis();
        b.dispatchTouchEvent(MotionEvent.obtain(t, t, MotionEvent.ACTION_DOWN, 30, 30, 0));
        b.getRootView(); // keep the view alive
        b.dispatchTouchEvent(MotionEvent.obtain(t, t + 50, MotionEvent.ACTION_MOVE, 230, 330, 0));
        b.dispatchTouchEvent(MotionEvent.obtain(t, t + 100, MotionEvent.ACTION_UP, 230, 330, 0));
        assertEquals(210, prefs.bubbleX());
        assertEquals(310, prefs.bubbleY());
        // Dragging far past the edge stops at the edge.
        b.dispatchTouchEvent(MotionEvent.obtain(t, t + 200, MotionEvent.ACTION_DOWN, 0, 0, 0));
        b.dispatchTouchEvent(MotionEvent.obtain(t, t + 250, MotionEvent.ACTION_MOVE, 99999, 99999, 0));
        b.dispatchTouchEvent(MotionEvent.obtain(t, t + 300, MotionEvent.ACTION_UP, 99999, 99999, 0));
        int size = overlay.bubbleParams().width;
        assertEquals(screen().widthPixels - size, prefs.bubbleX());
        assertEquals(screen().heightPixels - size, prefs.bubbleY());
        // Restored at the same place next time.
        overlay.gameClosed();
        overlay.gameOpened();
        assertEquals(screen().widthPixels - size, overlay.bubbleParams().x);
    }

    @Test
    public void savedPositionOffScreenIsPulledBack() {
        prefs.setBubble(-500, 100000);
        overlay.gameOpened();
        assertEquals(0, overlay.bubbleParams().x);
        assertEquals(screen().heightPixels - overlay.bubbleParams().height, overlay.bubbleParams().y);
    }

    @Test
    public void rotationKeepsButtonOnScreenAndResizesPanel() {
        prefs.setBubble(0, 1500); // near the bottom in portrait (800dp x 2 = 1600 px)
        overlay.gameOpened();
        overlay.togglePanel();
        int portraitWidth = overlay.panelParams().width;
        RuntimeEnvironment.setQualifiers("w800dp-h400dp-land");
        overlay.onConfigurationChanged();
        assertTrue(overlay.bubbleParams().y <= screen().heightPixels - overlay.bubbleParams().height);
        int[] expected = OverlayGeometry.panelSize(screen().widthPixels, screen().heightPixels);
        assertEquals(expected[0], overlay.panelParams().width);
        assertEquals(expected[1], overlay.panelParams().height);
        assertTrue(overlay.panelParams().width != portraitWidth);
        assertTrue(overlay.panelShown());
        assertTrue(overlay.bubbleShown());
    }

    @Test
    public void withdrawnPermissionNeverCrashes() {
        ShadowSettings.setCanDrawOverlays(false);
        overlay.gameOpened();
        overlay.togglePanel();
        overlay.preview();
        assertFalse(overlay.bubbleShown());
        assertFalse(overlay.panelShown());
        assertFalse(overlay.lastError().isEmpty());
        // Withdrawn while showing: closing still works.
        ShadowSettings.setCanDrawOverlays(true);
        overlay.gameOpened();
        ShadowSettings.setCanDrawOverlays(false);
        overlay.gameClosed();
        assertFalse(overlay.bubbleShown());
    }

    @Test
    public void previewWorksWithoutTheGame() {
        prefs.setEnabled(false);
        overlay.preview();
        assertNotNull(overlay.bubbleView());
    }
}
