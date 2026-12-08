package io.github.sppdmodder.testgame;

import io.github.sppdmodder.gamelink.GameLink;
import io.github.sppdmodder.gamelink.GameLinkService;

/** The test game's GameLink endpoint (exported, signature-protected; see AndroidManifest.xml). */
public class TestGameService extends GameLinkService {
    @Override
    protected GameLink.Game game() {
        return TestGame.INSTANCE;
    }
}
