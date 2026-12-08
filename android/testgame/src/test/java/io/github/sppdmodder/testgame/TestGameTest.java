package io.github.sppdmodder.testgame;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.Application;
import android.content.ComponentName;
import android.content.Intent;
import android.os.IBinder;
import android.os.Looper;

import androidx.test.core.app.ApplicationProvider;

import io.github.sppdmodder.gamelink.GameLink;
import io.github.sppdmodder.gamelink.GameLinkClient;
import io.github.sppdmodder.gamelink.GameLinkException;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;

import java.util.concurrent.atomic.AtomicReference;

@RunWith(RobolectricTestRunner.class)
public class TestGameTest {
    private long now = 0;
    private final TestGame game = new TestGame(() -> now);

    private JSONObject call(String method, JSONObject params) throws Exception {
        String req = new JSONObject().put("id", 1).put("method", method).put("params", params).toString();
        return new JSONObject(GameLink.dispatch(game, req));
    }

    @Test
    public void rulesMatchTheDesktopTwin() throws Exception {
        assertEquals(5, game.state().getInt("energy"));
        now += 3000;
        assertEquals(8, game.state().getInt("energy"));
        JSONObject after = game.play();
        assertEquals(110, after.getInt("coins"));
        assertEquals(6, after.getInt("energy"));
        game.handle("action.run", new JSONObject().put("name", "pause"));
        now += 5000;
        assertEquals(6, game.state().getInt("energy"));
        try {
            game.play();
            throw new AssertionError("play while paused");
        } catch (GameLinkException e) {
            assertEquals("bad_request", e.code);
        }
    }

    @Test
    public void onlyDeclaredValuesCanBeSetWithinLimits() throws Exception {
        JSONObject ok = call("state.set", new JSONObject().put("key", "coins").put("value", 500));
        assertTrue(ok.getBoolean("ok"));
        assertEquals(500, game.state().getInt("coins"));
        JSONObject score = call("state.set", new JSONObject().put("key", "score").put("value", 9));
        assertEquals("forbidden", score.getJSONObject("error").getString("code"));
        JSONObject neg = call("state.set", new JSONObject().put("key", "coins").put("value", -1));
        assertFalse(neg.getBoolean("ok"));
        JSONObject events = call("events.poll", new JSONObject().put("since", 0)).getJSONObject("result");
        assertEquals(1, events.getJSONArray("events").length());
        assertEquals("state_changed", events.getJSONArray("events").getJSONObject(0).getString("type"));
    }

    /** The host's GameLinkClient against the game's real service, through Android binding. */
    @Test
    public void clientTalksToTheExportedServiceOverBinder() throws Exception {
        Application app = ApplicationProvider.getApplicationContext();
        IBinder binder = Robolectric.buildService(TestGameService.class).create().get().onBind(new Intent());
        shadowOf(app).setComponentNameAndServiceForBindService(
                new ComponentName("io.github.sppdmodder.testgame", TestGameService.class.getName()), binder);
        shadowOf(app).setBindServiceCallsOnServiceConnectedDirectly(true);

        AtomicReference<GameLinkClient> client = new AtomicReference<>();
        Thread t = new Thread(() -> client.set(GameLinkClient.bind(app, "io.github.sppdmodder.testgame", 3000)));
        t.start();
        while (t.isAlive()) { shadowOf(Looper.getMainLooper()).idle(); Thread.sleep(5); }
        GameLinkClient c = client.get();
        assertNotNull(c);
        assertTrue(c.isConnected());

        String hello = c.call("{\"id\":7,\"method\":\"link.hello\"}", 3000);
        assertNotNull(hello);
        JSONObject h = new JSONObject(hello).getJSONObject("result");
        assertEquals("testgame", h.getString("game_id"));
        assertEquals(1, h.getInt("protocol"));
        String set = c.call("{\"id\":8,\"method\":\"state.set\",\"params\":{\"key\":\"energy\",\"value\":9}}", 3000);
        assertEquals(9, new JSONObject(set).getJSONObject("result").getInt("energy"));
        c.close();
        assertFalse(c.isConnected());
        assertEquals(null, c.call("{\"id\":9,\"method\":\"state.get\"}", 500));
    }
}
