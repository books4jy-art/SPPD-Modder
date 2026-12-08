package io.github.sppdmodder.testgame;

import android.os.SystemClock;

import io.github.sppdmodder.gamelink.GameLink;
import io.github.sppdmodder.gamelink.GameLinkException;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayDeque;
import java.util.Deque;

/**
 * The game's rules and state (same as canvas/host/testgame_sim.py): coins and energy; energy
 * refills by 1 per second up to energy_max unless paused; "play" spends 2 energy for 10 coins
 * and 5 score. One instance per process.
 */
public final class TestGame implements GameLink.Game {
    public interface Listener { void onChanged(); void onCloseRequested(); }

    static final TestGame INSTANCE = new TestGame(SystemClock::elapsedRealtime);

    interface Clock { long millis(); }

    private final Clock clock;
    int coins = 100, energy = 5, energyMax = 10, score = 0, level = 1;
    boolean paused;
    private long lastTick;
    private int seq;
    private final Deque<JSONObject> events = new ArrayDeque<>();
    private volatile Listener listener;

    TestGame(Clock clock) {
        this.clock = clock;
        this.lastTick = clock.millis();
    }

    public void setListener(Listener l) { listener = l; }

    synchronized void tick() {
        long now = clock.millis();
        long gained = (now - lastTick) / 1000;
        if (gained <= 0) return;
        lastTick += gained * 1000;
        if (!paused && energy < energyMax) energy = (int) Math.min(energyMax, energy + gained);
    }

    private void emit(String type, JSONObject data) throws JSONException {
        seq++;
        events.addLast(new JSONObject().put("seq", seq).put("type", type).put("data", data));
        while (events.size() > 200) events.removeFirst();
        Listener l = listener;
        if (l != null) l.onChanged();
    }

    public synchronized JSONObject state() throws JSONException {
        tick();
        return new JSONObject().put("coins", coins).put("energy", energy).put("energy_max", energyMax)
                .put("score", score).put("level", level).put("paused", paused);
    }

    /** The player taps "Play" in the game itself. */
    public synchronized JSONObject play() throws GameLinkException, JSONException {
        tick();
        if (paused) throw new GameLinkException("bad_request", "the game is paused");
        if (energy < 2) throw new GameLinkException("bad_request", "not enough energy");
        energy -= 2;
        coins += 10;
        score += 5;
        emit("played", new JSONObject().put("coins", coins).put("score", score));
        return new JSONObject().put("coins", coins).put("energy", energy).put("score", score);
    }

    @Override
    public JSONObject hello() throws JSONException {
        JSONObject writable = new JSONObject()
                .put("coins", new JSONObject().put("min", 0).put("max", 1_000_000))
                .put("energy", new JSONObject().put("min", 0).put("max", 20));
        return new JSONObject().put("game_id", "testgame").put("game_name", "SPPD Modder Test Game")
                .put("game_version", BuildConfigVersion.NAME)
                .put("readable", new JSONArray().put("coins").put("energy").put("energy_max").put("level").put("paused").put("score"))
                .put("writable", writable).put("actions", new JSONArray().put("play").put("pause").put("resume"))
                .put("events", true);
    }

    @Override
    public synchronized Object handle(String method, JSONObject params) throws GameLinkException, JSONException {
        tick();
        switch (method) {
            case "state.get": {
                JSONObject all = state();
                JSONArray keys = params.optJSONArray("keys");
                if (keys == null || keys.length() == 0) return all;
                JSONObject out = new JSONObject();
                for (int i = 0; i < keys.length(); i++) {
                    String k = keys.getString(i);
                    if (!all.has(k)) throw new GameLinkException("bad_request", "unknown state key: " + k);
                    out.put(k, all.get(k));
                }
                return out;
            }
            case "state.set": {
                String key = params.optString("key");
                Object value = params.opt("value");
                int max = key.equals("coins") ? 1_000_000 : key.equals("energy") ? 20 : -1;
                if (max < 0) throw new GameLinkException("forbidden", "'" + key + "' cannot be changed through GameLink");
                if (!(value instanceof Integer) || (Integer) value < 0 || (Integer) value > max)
                    throw new GameLinkException("bad_request", "'" + key + "' must be a whole number from 0 to " + max);
                int v = (Integer) value;
                int before = key.equals("coins") ? coins : energy;
                if (key.equals("coins")) coins = v; else energy = Math.min(v, energyMax);
                int after = key.equals("coins") ? coins : energy;
                emit("state_changed", new JSONObject().put("key", key).put("before", before).put("after", after).put("by", "host"));
                return new JSONObject().put(key, after);
            }
            case "action.run": {
                String name = params.optString("name");
                if (name.equals("play")) return play();
                if (name.equals("pause") || name.equals("resume")) {
                    paused = name.equals("pause");
                    emit(name + "d", new JSONObject());
                    return new JSONObject().put("paused", paused);
                }
                throw new GameLinkException("unknown", "unknown action '" + name + "'");
            }
            case "events.poll": {
                int since = params.optInt("since", 0);
                JSONArray out = new JSONArray();
                for (JSONObject e : events) if (e.getInt("seq") > since) out.put(e);
                return new JSONObject().put("next", seq).put("events", out);
            }
            case "game.close": {
                Listener l = listener;
                if (l != null) l.onCloseRequested();
                return new JSONObject().put("closing", true);
            }
            default:
                throw new GameLinkException("unknown", "unknown method '" + method + "'");
        }
    }
}
