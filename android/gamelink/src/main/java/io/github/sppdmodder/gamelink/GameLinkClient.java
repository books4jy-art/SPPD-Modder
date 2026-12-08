package io.github.sppdmodder.gamelink;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.RemoteException;

import org.json.JSONObject;

import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * The host's side of a GameLink: binds to a game's exported GameLink service and sends JSON
 * requests. Blocking calls: never use it on the main thread.
 */
public final class GameLinkClient implements ServiceConnection {
    private final Context context;
    private final CountDownLatch bound = new CountDownLatch(1);
    private final Map<Object, Pending> pending = new ConcurrentHashMap<>();
    private final HandlerThread thread = new HandlerThread("gamelink-client");
    private volatile Messenger service;
    private volatile boolean connected;
    private volatile boolean closed;
    private Messenger replies;

    private static final class Pending {
        final CountDownLatch done = new CountDownLatch(1);
        volatile String response;
    }

    private GameLinkClient(Context context) {
        this.context = context.getApplicationContext();
    }

    /** Binds to the GameLink service of `pkg`. Returns null if the game does not offer one to us. */
    public static GameLinkClient bind(Context context, String pkg, long timeoutMs) {
        GameLinkClient c = new GameLinkClient(context);
        c.thread.start();
        c.replies = new Messenger(new Handler(c.thread.getLooper(), c::onReply));
        Intent intent = new Intent(GameLink.ACTION_BIND).setPackage(pkg);
        boolean ok;
        try {
            ok = c.context.bindService(intent, c, Context.BIND_AUTO_CREATE);
        } catch (SecurityException e) {
            ok = false; // not signed with the game's key: the signature permission refuses us
        }
        if (ok) {
            try {
                ok = c.bound.await(timeoutMs, TimeUnit.MILLISECONDS) && c.connected;
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                ok = false;
            }
        }
        if (!ok) {
            c.close();
            return null;
        }
        return c;
    }

    private boolean onReply(Message msg) {
        if (msg.what != GameLinkService.MSG_RESPONSE) return false;
        String response = msg.getData().getString(GameLinkService.KEY_RESPONSE, "");
        try {
            Pending p = pending.remove(new JSONObject(response).opt("id"));
            if (p != null) {
                p.response = response;
                p.done.countDown();
            }
        } catch (org.json.JSONException ignored) {
            // malformed answer: the waiting call times out
        }
        return true;
    }

    /** Sends one request (JSON with an "id") and waits for its answer; null on timeout or lost link. */
    public String call(String request, int timeoutMs) {
        Messenger s = service;
        if (!connected || s == null) return null;
        Object id;
        try {
            id = new JSONObject(request).opt("id");
        } catch (org.json.JSONException e) {
            return null;
        }
        Pending p = new Pending();
        pending.put(id, p);
        Message msg = Message.obtain(null, GameLinkService.MSG_REQUEST);
        Bundle data = new Bundle();
        data.putString(GameLinkService.KEY_REQUEST, request);
        msg.setData(data);
        msg.replyTo = replies;
        try {
            s.send(msg);
            if (!p.done.await(timeoutMs, TimeUnit.MILLISECONDS)) return null;
        } catch (RemoteException e) {
            connected = false;
            return null;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return null;
        } finally {
            pending.remove(id);
        }
        return p.response;
    }

    public boolean isConnected() {
        return connected && !closed;
    }

    public void close() {
        if (closed) return;
        closed = true;
        connected = false;
        try {
            context.unbindService(this);
        } catch (IllegalArgumentException ignored) {
            // was not bound
        }
        thread.quitSafely();
        for (Pending p : pending.values()) p.done.countDown();
    }

    @Override
    public void onServiceConnected(ComponentName name, IBinder binder) {
        service = new Messenger(binder);
        connected = true;
        bound.countDown();
    }

    @Override
    public void onServiceDisconnected(ComponentName name) {
        // The game's process died. Android may reconnect later; the host decides whether to wait.
        connected = false;
        service = null;
        for (Pending p : pending.values()) p.done.countDown();
    }

    @Override
    public void onBindingDied(ComponentName name) {
        onServiceDisconnected(name);
    }

    @Override
    public void onNullBinding(ComponentName name) {
        bound.countDown();
    }
}
