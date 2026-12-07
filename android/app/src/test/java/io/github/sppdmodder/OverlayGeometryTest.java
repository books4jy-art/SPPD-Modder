package io.github.sppdmodder;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class OverlayGeometryTest {
    @Test
    public void buttonStaysOnScreen() {
        assertEquals(0, OverlayGeometry.clamp(-50, 100, 1080));
        assertEquals(980, OverlayGeometry.clamp(5000, 100, 1080));
        assertEquals(300, OverlayGeometry.clamp(300, 100, 1080));
        // A position saved in portrait (y = 2000) is pulled onto a landscape screen 1080 high.
        assertEquals(980, OverlayGeometry.clamp(2000, 100, 1080));
        assertEquals(0, OverlayGeometry.clamp(10, 100, 50)); // tiny screen: never negative
    }

    @Test
    public void panelFitsBothOrientations() {
        assertArrayEquals(new int[]{1015, 1872}, OverlayGeometry.panelSize(1080, 2400));
        assertArrayEquals(new int[]{1488, 993}, OverlayGeometry.panelSize(2400, 1080));
    }

    @Test
    public void fullAppDropsCompactMode() {
        assertEquals("plugin=card_lab", OverlayPrefs.fullAppFragment("plugin=card_lab&compact=1"));
        assertEquals("", OverlayPrefs.fullAppFragment("compact=1"));
        assertEquals("tab=battle", OverlayPrefs.fullAppFragment("tab=battle"));
    }
}
