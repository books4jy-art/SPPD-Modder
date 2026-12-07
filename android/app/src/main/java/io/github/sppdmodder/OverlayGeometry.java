package io.github.sppdmodder;

/** Screen arithmetic for the overlay, kept free of Android classes so it can be unit-tested. */
final class OverlayGeometry {
    private OverlayGeometry() {}

    /** Keeps a square button of `size` fully on a screen of `screen` pixels along one axis. */
    static int clamp(int pos, int size, int screen) {
        return Math.max(0, Math.min(pos, Math.max(0, screen - size)));
    }

    /** Panel {width, height}: most of the screen, leaving room to see the game around it. */
    static int[] panelSize(int screenW, int screenH) {
        boolean landscape = screenW > screenH;
        int w = (int) (screenW * (landscape ? 0.62 : 0.94));
        int h = (int) (screenH * (landscape ? 0.92 : 0.78));
        return new int[]{w, h};
    }
}
