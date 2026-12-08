package io.github.sppdmodder.orchard;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Map;
import java.util.concurrent.CopyOnWriteArraySet;

/** The game's rules (same as canvas/host/orchard_sim.py). Thread-safe; one per process. */
public final class Orchard {
    public static final String TITLE = "Pocket Orchard";
    public static final String GAME_ID = "orchard";
    public static final String[] FIELDS = {"day", "water", "trees", "fruit", "basket"};
    public static final String[] COMMANDS = {"water", "harvest", "plant", "rest"};
    public static final int WATER_ADDS = 30, PLANT_COST = 5;

    public static final Orchard INSTANCE = new Orchard();

    /** Receives pushed events ({"kind": ..., ...}). */
    public interface Listener { void onEvent(JSONObject event); }

    public static final class GameException extends Exception {
        public final String code;
        GameException(String code, String message) { super(message); this.code = code; }
    }

    private int day = 1, water = 50, trees = 3, fruit = 0, basket = 0;
    private final CopyOnWriteArraySet<Listener> listeners = new CopyOnWriteArraySet<>();

    public void addListener(Listener l) { listeners.add(l); }
    public void removeListener(Listener l) { listeners.remove(l); }

    private void emit(String kind, Object... kv) {
        try {
            JSONObject e = new JSONObject().put("kind", kind);
            for (int i = 0; i + 1 < kv.length; i += 2) e.put((String) kv[i], kv[i + 1]);
            for (Listener l : listeners) l.onEvent(e);
        } catch (JSONException ignored) { }
    }

    public synchronized void reset() { day = 1; water = 50; trees = 3; fruit = 0; basket = 0; }

    public synchronized JSONObject look(String[] fields) throws GameException {
        Map<String, Integer> all = Map.of("day", day, "water", water, "trees", trees, "fruit", fruit, "basket", basket);
        JSONObject out = new JSONObject();
        try {
            if (fields.length == 1 && fields[0].equals("*")) {
                for (String f : FIELDS) out.put(f, all.get(f));
                return out;
            }
            for (String f : fields) {
                if (!all.containsKey(f)) throw new GameException("no_field", "no such field: " + f);
                out.put(f, all.get(f));
            }
        } catch (JSONException e) {
            throw new GameException("bad_request", e.getMessage());
        }
        return out;
    }

    public synchronized void newDay() {
        day++;
        if (water >= 10) {
            water -= 10;
            fruit += trees;
            emit("grew", "day", day, "fruit", fruit);
        } else {
            emit("dry", "day", day);
        }
    }

    public synchronized JSONObject command(String name) throws GameException {
        switch (name) {
            case "rest":
                newDay();
                return look(new String[]{"day", "water", "fruit"});
            case "water":
                water = Math.min(100, water + WATER_ADDS);
                emit("watered", "water", water);
                return look(new String[]{"water"});
            case "harvest": {
                int got = fruit;
                basket += fruit;
                fruit = 0;
                emit("harvested", "amount", got);
                return look(new String[]{"basket", "fruit"});
            }
            case "plant":
                if (basket < PLANT_COST) throw new GameException("not_enough", "planting costs " + PLANT_COST + " fruit from the basket");
                basket -= PLANT_COST;
                trees++;
                emit("planted", "trees", trees);
                return look(new String[]{"trees", "basket"});
            default:
                throw new GameException("no_command", "no such command: " + name);
        }
    }
}
