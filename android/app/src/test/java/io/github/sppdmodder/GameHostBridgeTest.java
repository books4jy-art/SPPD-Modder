package io.github.sppdmodder;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.Application;
import android.content.Intent;
import android.content.pm.PackageInfo;

import androidx.test.core.app.ApplicationProvider;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;

@RunWith(RobolectricTestRunner.class)
public class GameHostBridgeTest {
    private final Application app = ApplicationProvider.getApplicationContext();
    private final GameHostBridge bridge = new GameHostBridge(app);

    private void install(String pkg, String version, boolean launchable) {
        PackageInfo info = new PackageInfo();
        info.packageName = pkg;
        info.versionName = version;
        shadowOf(app.getPackageManager()).installPackage(info);
        if (launchable) {
            Intent main = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(pkg);
            android.content.pm.ResolveInfo ri = new android.content.pm.ResolveInfo();
            ri.activityInfo = new android.content.pm.ActivityInfo();
            ri.activityInfo.packageName = pkg;
            ri.activityInfo.name = pkg + ".Main";
            shadowOf(app.getPackageManager()).addResolveInfoForIntent(main, ri);
        }
    }

    @Test
    public void versionOfInstalledGamesOnly() {
        install("io.github.sppdmodder.testgame", "1.0.0", true);
        assertEquals("1.0.0", bridge.packageVersion("io.github.sppdmodder.testgame"));
        assertNull(bridge.packageVersion("com.ubisoft.dragonfire"));
    }

    @Test
    public void launchUsesTheNormalLauncherIntent() {
        install("io.github.sppdmodder.testgame", "1.0.0", true);
        assertTrue(bridge.launch("io.github.sppdmodder.testgame"));
        Intent started = shadowOf(app).getNextStartedActivity();
        assertEquals("io.github.sppdmodder.testgame", started.getComponent().getPackageName());
        assertFalse(bridge.launch("com.ubisoft.dragonfire"));
    }

    @Test
    public void foregroundUnknownWithoutUsageAccessAndNoLinkOnMainThread() {
        android.app.AppOpsManager ops = (android.app.AppOpsManager) app.getSystemService(android.content.Context.APP_OPS_SERVICE);
        shadowOf(ops).setMode(android.app.AppOpsManager.OPSTR_GET_USAGE_STATS, android.os.Process.myUid(),
                app.getPackageName(), android.app.AppOpsManager.MODE_IGNORED);
        assertEquals(-1, bridge.foregroundState("io.github.sppdmodder.testgame"));
        shadowOf(ops).setMode(android.app.AppOpsManager.OPSTR_GET_USAGE_STATS, android.os.Process.myUid(),
                app.getPackageName(), android.app.AppOpsManager.MODE_ALLOWED);
        assertEquals(0, bridge.foregroundState("io.github.sppdmodder.testgame"));
        assertThrows(IllegalStateException.class, () -> bridge.openLink("io.github.sppdmodder.testgame", 100));
    }
}
