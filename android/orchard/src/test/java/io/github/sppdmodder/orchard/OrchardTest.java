package io.github.sppdmodder.orchard;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import android.app.Application;
import android.content.pm.PackageInfo;

import androidx.test.core.app.ApplicationProvider;

import org.json.JSONObject;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;

import java.util.ArrayList;
import java.util.List;

@RunWith(RobolectricTestRunner.class)
public class OrchardTest {
    private static final String KEY = "0123456789abcdef0123456789abcdef";
    private final List<String> out = new ArrayList<>();

    @Before public void reset() { Orchard.INSTANCE.reset(); }

    private String nonce(WireSession s) {
        s.start();
        String[] f = out.get(0).split("\t");
        assertEquals("WELCOME", f[0]);
        assertEquals("orchard-wire/2", f[1]);
        return f[2];
    }

    private WireSession loggedIn() {
        WireSession s = new WireSession(Orchard.INSTANCE, KEY, "2.1.0", out::add);
        s.onLine("AUTH\t" + WireSession.sign(KEY, nonce(s)));
        assertTrue(out.get(1).startsWith("READY\t"));
        out.clear();
        return s;
    }

    @Test public void rules() throws Exception {
        Orchard g = Orchard.INSTANCE;
        assertEquals(80, g.command("water").getInt("water"));
        g.command("rest");
        assertEquals(3, g.command("harvest").getInt("basket"));
        Orchard.GameException e = assertThrows(Orchard.GameException.class, () -> g.command("plant"));
        assertEquals("not_enough", e.code);
    }

    @Test public void loginNeedsTheKeyFromLaunch() {
        WireSession s = new WireSession(Orchard.INSTANCE, KEY, "2.1.0", out::add);
        nonce(s);
        s.onLine("AUTH\t" + WireSession.sign("another-key-another-key", "x"));
        assertTrue(out.get(1).startsWith("DENY\t"));
        assertTrue(s.isClosed());
    }

    @Test public void framesAnswersAndPushedEvents() throws Exception {
        WireSession s = loggedIn();
        s.onLine("Q\tt1\tLOOK\twater,trees");
        assertEquals("A\tt1\t" + new JSONObject().put("water", 50).put("trees", 3), out.get(0));
        s.onLine("Q\tt2\tDO\twater\t{}");
        assertTrue(out.contains("A\tt2\t{\"water\":80}"));
        assertTrue(out.stream().anyMatch(l -> l.startsWith("E\t") && l.contains("\"watered\"")));
        s.onLine("Q\tt3\tLOOK\tgold");
        assertTrue(out.get(out.size() - 1).startsWith("X\tt3\tno_field\t"));
        s.onLine("BYE");
        out.clear();
        Orchard.INSTANCE.newDay();
        assertTrue("no pushes after BYE", out.isEmpty());
    }

    @Test public void onlyTheSameSignedHostIsTrusted() {
        Application app = ApplicationProvider.getApplicationContext();
        assertFalse(WireServer.trustedPeer(app, 99999));  // an unknown uid
        PackageInfo info = new PackageInfo();
        info.packageName = "com.example.other";
        org.robolectric.Shadows.shadowOf(app.getPackageManager()).installPackage(info);
        int uid = 12345;
        org.robolectric.Shadows.shadowOf(app.getPackageManager()).setPackagesForUid(uid, "com.example.other");
        assertFalse(WireServer.trustedPeer(app, uid));     // not SPPD Modder
    }
}
