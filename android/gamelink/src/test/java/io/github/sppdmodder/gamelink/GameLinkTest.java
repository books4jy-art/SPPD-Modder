package io.github.sppdmodder.gamelink;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;

@RunWith(RobolectricTestRunner.class)
public class GameLinkTest {
    private final GameLink.Game game = new GameLink.Game() {
        @Override public JSONObject hello() throws org.json.JSONException {
            return new JSONObject().put("game_id", "fake");
        }
        @Override public Object handle(String method, JSONObject params) throws GameLinkException {
            if (method.equals("state.set")) throw new GameLinkException("forbidden", "no");
            return params;
        }
    };

    @Test
    public void helloCarriesTheProtocolVersion() throws Exception {
        JSONObject r = new JSONObject(GameLink.dispatch(game, "{\"id\":1,\"method\":\"link.hello\"}"));
        assertTrue(r.getBoolean("ok"));
        assertEquals(1, r.getInt("id"));
        assertEquals(GameLink.PROTOCOL_VERSION, r.getJSONObject("result").getInt("protocol"));
    }

    @Test
    public void refusalsAndBadRequestsAreErrors() throws Exception {
        JSONObject r = new JSONObject(GameLink.dispatch(game, "{\"id\":2,\"method\":\"state.set\",\"params\":{}}"));
        assertFalse(r.getBoolean("ok"));
        assertEquals("forbidden", r.getJSONObject("error").getString("code"));
        r = new JSONObject(GameLink.dispatch(game, "not json"));
        assertEquals("bad_request", r.getJSONObject("error").getString("code"));
    }
}
