package io.github.sppdmodder.gamelink;

import org.json.JSONException;
import org.json.JSONObject;

/**
 * GameLink protocol, version 1 (same messages as canvas/host/protocol.py).
 * A game implements {@link Game}; {@link #dispatch} turns one JSON request into one JSON response.
 */
public final class GameLink {
    public static final int PROTOCOL_VERSION = 1;
    public static final String ACTION_BIND = "io.github.sppdmodder.gamelink.BIND";
    public static final String PERMISSION = "io.github.sppdmodder.permission.GAME_LINK";

    /** Implemented by the game. Throw {@link GameLinkException} to refuse a request. */
    public interface Game {
        /** link.hello without "protocol" (added here): game_id, game_name, game_version, readable, writable, actions, events. */
        JSONObject hello() throws JSONException;

        /** Every other method: state.get, state.set, action.run, events.poll, game.close. */
        Object handle(String method, JSONObject params) throws GameLinkException, JSONException;
    }

    private GameLink() {}

    public static String dispatch(Game game, String request) {
        Object id = JSONObject.NULL;
        try {
            JSONObject msg = new JSONObject(request);
            id = msg.opt("id");
            String method = msg.optString("method", "");
            JSONObject params = msg.optJSONObject("params");
            if (params == null) params = new JSONObject();
            Object result;
            if (method.equals("link.hello")) {
                JSONObject hello = game.hello();
                hello.put("protocol", PROTOCOL_VERSION);
                result = hello;
            } else {
                synchronized (game) {
                    result = game.handle(method, params);
                }
            }
            return new JSONObject().put("id", id).put("ok", true).put("result", result == null ? JSONObject.NULL : result).toString();
        } catch (GameLinkException e) {
            return error(id, e.code, e.getMessage());
        } catch (JSONException | RuntimeException e) {
            return error(id, "bad_request", String.valueOf(e.getMessage()));
        }
    }

    static String error(Object id, String code, String message) {
        try {
            return new JSONObject().put("id", id).put("ok", false)
                    .put("error", new JSONObject().put("code", code).put("message", message)).toString();
        } catch (JSONException e) {
            return "{\"ok\":false,\"error\":{\"code\":\"bad_request\",\"message\":\"unencodable error\"}}";
        }
    }
}
