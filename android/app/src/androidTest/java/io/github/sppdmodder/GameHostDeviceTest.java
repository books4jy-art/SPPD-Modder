package io.github.sppdmodder;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import android.content.Context;
import android.os.ParcelFileDescriptor;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.json.JSONObject;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.FileInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import io.github.sppdmodder.gamelink.GameLinkClient;

/**
 * Device tests for both game integrations, from inside SPPD Modder (the real host app, with its
 * real package name, uid and signing key). Needs, on the device or emulator:
 *   io.github.sppdmodder.testgame  (GameLink)       and
 *   io.github.sppdmodder.orchard   (Orchard Wire),
 * both built on the same machine as this app, so the debug signing keys match.
 * android/run-device-tests.sh installs all of them and runs this class.
 *
 * These tests use the Java transports directly (GameLinkClient, WireClient). The Python host on
 * top of them (canvas/host) is tested on a computer; on a device it is covered by the manual
 * checklist in docs/DEVICE_TESTING.md.
 */
@RunWith(AndroidJUnit4.class)
public class GameHostDeviceTest {
    static final String TESTGAME = "io.github.sppdmodder.testgame";
    static final String ORCHARD = "io.github.sppdmodder.orchard";
    static final String WIRE = "io.github.sppdmodder.orchard.wire";
    static final String KEY = "device-test-key-0123456789abcdef";

    private final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
    private final GameHostBridge bridge = new GameHostBridge(context);
    private final List<AutoCloseable> open = new ArrayList<>();

    // --- helpers --------------------------------------------------------------------------

    static String shell(String cmd) {
        ParcelFileDescriptor pfd = InstrumentationRegistry.getInstrumentation().getUiAutomation().executeShellCommand(cmd);
        StringBuilder out = new StringBuilder();
        try (FileInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(pfd)) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0) out.append(new String(buf, 0, n, StandardCharsets.UTF_8));
        } catch (IOException ignored) { }
        return out.toString();
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }

    static void forceStop(String pkg) {
        shell("am force-stop " + pkg);
        sleep(500);
    }

    /** GameLink, the way canvas/host/protocol.py speaks it. */
    final class Link implements AutoCloseable {
        final GameLinkClient client;
        int next = 0;

        Link(GameLinkClient client) { this.client = client; }

        JSONObject raw(String request) throws Exception {
            String r = client.call(request, 3000);
            if (r == null) return null;
            return new JSONObject(r);
        }

        Object call(String method, JSONObject params) throws Exception {
            JSONObject r = raw(new JSONObject().put("id", ++next).put("method", method)
                    .put("params", params == null ? new JSONObject() : params).toString());
            assertNotNull(method + ": no answer", r);
            if (!r.getBoolean("ok")) throw new IllegalStateException(r.getJSONObject("error").getString("code"));
            return r.get("result");
        }

        @Override public void close() { client.close(); }
    }

    Link linkTestGame() {
        for (int i = 0; i < 20; i++) {
            GameLinkClient c = bridge.openLink(TESTGAME, 2000);
            if (c != null) {
                Link l = new Link(c);
                open.add(l);
                return l;
            }
            sleep(250);
        }
        fail("the test game did not accept a GameLink connection");
        return null;
    }

    static String sign(String key, String nonce) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        StringBuilder s = new StringBuilder();
        for (byte b : mac.doFinal(nonce.getBytes(StandardCharsets.UTF_8))) s.append(String.format("%02x", b));
        return s.toString();
    }

    /** Orchard Wire, the way canvas/host/orchard_wire.py speaks it (single-threaded here). */
    final class Wire implements AutoCloseable {
        final WireClient client;
        final List<JSONObject> events = new ArrayList<>();
        JSONObject manifest;
        int next = 0;

        Wire(WireClient client) { this.client = client; }

        String line() throws IOException {
            String l = client.read(3000);
            assertNotNull("the game did not send a frame in time", l);
            return l;
        }

        /** Returns the READY manifest, or null with the DENY reason in `denied`. */
        String denied;

        Wire login(String key) throws Exception {
            String[] w = line().split("\t");
            assertEquals("WELCOME", w[0]);
            assertEquals("orchard-wire/2", w[1]);
            client.send("AUTH\t" + sign(key, w[2]));
            String[] r = line().split("\t", 2);
            if (r[0].equals("READY")) manifest = new JSONObject(r[1]);
            else denied = r.length > 1 ? r[1] : r[0];
            return this;
        }

        /** Sends a request and returns the answer frame's fields; pushed events are collected. */
        String[] request(String... fields) throws Exception {
            String tag = "t" + (++next);
            client.send("Q\t" + tag + "\t" + String.join("\t", fields));
            while (true) {
                String[] f = line().split("\t", 4);
                if (f[0].equals("E")) events.add(new JSONObject(f[1]));
                else if ((f[0].equals("A") || f[0].equals("X")) && f[1].equals(tag)) return f;
            }
        }

        JSONObject ok(String... fields) throws Exception {
            String[] f = request(fields);
            assertEquals("expected an answer, got " + String.join(" ", f), "A", f[0]);
            return new JSONObject(f[2]);
        }

        @Override public void close() { client.close(); }
    }

    Wire wireOrchard(String key) throws Exception {
        for (int i = 0; i < 20; i++) {
            WireClient c = bridge.openWire(WIRE, ORCHARD, 2000);
            if (c != null) {
                Wire w = new Wire(c);
                open.add(w);
                return w.login(key);
            }
            sleep(250);
        }
        fail("Pocket Orchard is not listening on Orchard Wire");
        return null;
    }

    Link startTestGame() {
        assertTrue("could not launch the test game", bridge.launch(TESTGAME));
        return linkTestGame();
    }

    Wire startOrchard() throws Exception {
        assertTrue("could not launch Pocket Orchard",
                bridge.launchWithExtras(ORCHARD, new JSONObject().put("ORCHARD_KEY", KEY).toString()));
        Wire w = wireOrchard(KEY);
        assertNotNull("login refused: " + w.denied, w.manifest);
        return w;
    }

    int coins(Link l) throws Exception {
        return ((JSONObject) l.call("state.get", new JSONObject().put("keys", new org.json.JSONArray().put("coins")))).getInt("coins");
    }

    /** Puts 3 fruit in the basket. The basket only changes through commands, so it tells a
     *  preserved game (basket > 0) from a fresh one (basket == 0) despite the day clock. */
    int fillBasket(Wire w) throws Exception {
        w.ok("DO", "water", "{}");
        w.ok("DO", "rest", "{}");
        return w.ok("DO", "harvest", "{}").getInt("basket");
    }

    @Before public void freshGames() {
        forceStop(TESTGAME);
        forceStop(ORCHARD);
    }

    @After public void cleanUp() {
        for (AutoCloseable c : open) {
            try { c.close(); } catch (Exception ignored) { }
        }
        forceStop(TESTGAME);
        forceStop(ORCHARD);
    }

    // --- 1. installed, versions --------------------------------------------------------------

    @Test public void bothTestGamesAreInstalledAndVisible() {
        assertNotNull("install testgame-debug.apk", bridge.packageVersion(TESTGAME));
        assertNotNull("install orchard-debug.apk", bridge.packageVersion(ORCHARD));
        assertEquals("1.0.0", bridge.packageVersion(TESTGAME));
    }

    // --- 2-4. launch through the host, authenticate, state and events ---------------------------

    @Test public void gameLinkLaunchConnectStateAndEvents() throws Exception {
        Link l = startTestGame();
        JSONObject hello = (JSONObject) l.call("link.hello", null);
        assertEquals(1, hello.getInt("protocol"));
        assertEquals("testgame", hello.getString("game_id"));
        assertEquals(bridge.packageVersion(TESTGAME), hello.getString("game_version"));
        assertEquals(500, ((JSONObject) l.call("state.set", new JSONObject().put("key", "coins").put("value", 500))).getInt("coins"));
        l.call("action.run", new JSONObject().put("name", "play"));
        JSONObject polled = (JSONObject) l.call("events.poll", new JSONObject().put("since", 0));
        String types = polled.getJSONArray("events").toString();
        assertTrue(types, types.contains("state_changed") && types.contains("played"));
    }

    @Test public void orchardLaunchLoginStateAndPushedEvents() throws Exception {
        Wire w = startOrchard();
        assertEquals("orchard", w.manifest.getString("game"));
        assertEquals(bridge.packageVersion(ORCHARD), w.manifest.getString("build"));
        int before = w.ok("LOOK", "water").getInt("water");
        assertEquals(Math.min(100, before + 30), w.ok("DO", "water", "{}").getInt("water"));
        long until = System.currentTimeMillis() + 3000;
        while (w.events.stream().noneMatch(e -> e.optString("kind").equals("watered")) && System.currentTimeMillis() < until) {
            w.ok("PING");
        }
        assertTrue("no pushed 'watered' event: " + w.events, w.events.stream().anyMatch(e -> e.optString("kind").equals("watered")));
    }

    // --- 9. credentials, unsupported versions, malformed messages ------------------------------

    @Test public void orchardRefusesWrongKeyAndBadLogin() throws Exception {
        startOrchard().close();
        Wire wrong = wireOrchard("another-key-0123456789abcdef-xyz");
        assertNull(wrong.manifest);
        assertTrue(wrong.denied, wrong.denied.contains("wrong key"));
        WireClient c = bridge.openWire(WIRE, ORCHARD, 2000);
        assertNotNull(c);
        assertTrue(c.read(3000).startsWith("WELCOME"));
        c.send("this is not a login");
        assertTrue(c.read(3000).startsWith("DENY"));
        c.close();
    }

    @Test public void orchardStartedFromTheHomeScreenOffersNoInterface() {
        assertTrue(bridge.launch(ORCHARD));  // no key in the intent
        sleep(1500);
        assertNull(bridge.openWire(WIRE, ORCHARD, 2000));
    }

    @Test public void malformedMessagesAreRefusedAndTheConnectionSurvives() throws Exception {
        Link l = startTestGame();
        JSONObject bad = l.raw("{\"id\": 90, \"method\": \"state.set\", \"params\": {\"key\": \"coins\", \"value\": \"lots\"}}");
        assertFalse(bad.getBoolean("ok"));
        JSONObject unknown = l.raw("{\"id\": 91, \"method\": \"no.such.method\"}");
        assertFalse(unknown.getBoolean("ok"));
        assertNull("the client refuses to send non-JSON", l.client.call("not json", 1000));
        assertEquals(100, coins(l));

        Wire w = startOrchard();
        w.client.send("garbage without tabs");
        w.client.send("Q");
        assertEquals("X", w.request("NOPE")[0]);
        assertEquals("X", w.request("LOOK", "gold")[0]);
        assertEquals("X", w.request("DO", "fly", "{}")[0]);
        assertEquals("\"pong\"", w.request("PING")[2]);
    }

    @Test public void reportedVersionsMatchTheInstalledPackages() throws Exception {
        // The host refuses unsupported versions (tests/test_game_host*.py). On a device, check the
        // games report what is installed; a 3.0.0 Orchard build is a manual step (DEVICE_TESTING.md).
        Wire w = startOrchard();
        assertEquals(bridge.packageVersion(ORCHARD), w.manifest.getString("build"));
        Link l = startTestGame();
        assertEquals(bridge.packageVersion(TESTGAME), ((JSONObject) l.call("link.hello", null)).getString("game_version"));
    }

    // --- 5. background and reopen ----------------------------------------------------------------

    @Test public void backgroundingAndReopeningKeepsBothConnections() throws Exception {
        Link l = startTestGame();
        l.call("state.set", new JSONObject().put("key", "coins").put("value", 777));
        Wire w = startOrchard();
        int basket = fillBasket(w);
        shell("input keyevent KEYCODE_HOME");
        sleep(2000);
        assertEquals("GameLink in the background", 777, coins(l));
        assertEquals("Orchard Wire in the background", basket, w.ok("LOOK", "basket").getInt("basket"));
        assertTrue(bridge.launch(TESTGAME));  // reopen
        assertTrue(bridge.launchWithExtras(ORCHARD, new JSONObject().put("ORCHARD_KEY", KEY).toString()));
        sleep(1500);
        assertEquals(777, coins(linkTestGame()));
        assertEquals(basket, wireOrchard(KEY).ok("LOOK", "basket").getInt("basket"));
    }

    // --- 6-7. disconnect, reconnect, and a new host connection to running games --------------------

    @Test public void disconnectAndReconnectKeepGameState() throws Exception {
        Link l = startTestGame();
        l.call("state.set", new JSONObject().put("key", "coins").put("value", 321));
        Wire w = startOrchard();
        int basket = fillBasket(w);
        l.close();
        w.close();
        assertFalse(l.client.isConnected());
        assertEquals(321, coins(linkTestGame()));
        assertEquals(basket, wireOrchard(KEY).ok("LOOK", "basket").getInt("basket"));
    }

    @Test public void aNewHostConnectionAttachesToRunningGames() throws Exception {
        // What a restarted host does: a new bridge, new clients, same app identity and key.
        // (Killing the host process itself would end this test; that step is manual.)
        Link l = startTestGame();
        l.call("state.set", new JSONObject().put("key", "coins").put("value", 654));
        int basket = fillBasket(startOrchard());
        GameHostBridge restarted = new GameHostBridge(context);
        GameLinkClient c = restarted.openLink(TESTGAME, 3000);
        assertNotNull(c);
        Link again = new Link(c);
        open.add(again);
        assertEquals(654, coins(again));
        assertEquals(basket, wireOrchard(KEY).ok("LOOK", "basket").getInt("basket"));
    }

    // --- 8. crashes and unexpected termination ----------------------------------------------------

    @Test public void killedGamesAreDetectedAndRelaunchingStartsFresh() throws Exception {
        Link l = startTestGame();
        l.call("state.set", new JSONObject().put("key", "coins").put("value", 999));
        Wire w = startOrchard();
        fillBasket(w);

        forceStop(TESTGAME);
        long until = System.currentTimeMillis() + 5000;
        while (l.client.isConnected() && System.currentTimeMillis() < until) sleep(100);
        assertFalse("the host noticed the GameLink service died", l.client.isConnected());
        assertNull(l.client.call("{\"id\": 1, \"method\": \"state.get\"}", 1000));

        forceStop(ORCHARD);
        assertThrows("the host noticed the socket closed", IOException.class, () -> {
            for (int i = 0; i < 10; i++) w.client.read(500);
        });

        assertEquals(100, coins(startTestGame()));
        assertEquals(0, startOrchard().ok("LOOK", "basket").getInt("basket"));
    }

    // --- 10. one game's connection cannot interfere with the other ------------------------------------

    @Test public void theTwoGamesAreIndependent() throws Exception {
        Link l = startTestGame();
        l.call("state.set", new JSONObject().put("key", "coins").put("value", 4321));
        Wire w = startOrchard();
        fillBasket(w);
        assertEquals("Orchard commands do not touch the test game", 4321, coins(l));

        forceStop(ORCHARD);
        assertEquals("the test game survives Orchard being killed", 4321, coins(l));
        assertNull("nothing else answers on Orchard's socket", bridge.openWire(WIRE, ORCHARD, 1000));

        assertTrue(bridge.launchWithExtras(ORCHARD, new JSONObject().put("ORCHARD_KEY", KEY).toString()));
        Wire back = wireOrchard(KEY);
        forceStop(TESTGAME);
        assertEquals("Orchard survives the test game being killed", "\"pong\"", back.request("PING")[2]);
        assertNull("GameLink does not bind to Orchard", bridge.openLink(ORCHARD, 1000));
    }
}
