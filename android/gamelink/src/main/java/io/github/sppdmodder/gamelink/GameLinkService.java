package io.github.sppdmodder.gamelink;

import android.app.Service;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.RemoteException;

/**
 * The service a game exports so the host can reach it. Requests arrive as Messenger messages
 * (what = MSG_REQUEST, data "request" = JSON) and are answered on msg.replyTo. The game's
 * manifest protects it with the signature permission {@link GameLink#PERMISSION}.
 */
public abstract class GameLinkService extends Service {
    public static final int MSG_REQUEST = 1;
    public static final int MSG_RESPONSE = 2;
    public static final String KEY_REQUEST = "request";
    public static final String KEY_RESPONSE = "response";

    private HandlerThread thread;
    private Messenger messenger;

    /** The game this service exposes. */
    protected abstract GameLink.Game game();

    @Override
    public void onCreate() {
        super.onCreate();
        thread = new HandlerThread("gamelink");
        thread.start();
        messenger = new Messenger(new Handler(thread.getLooper(), this::onMessage));
    }

    private boolean onMessage(Message msg) {
        if (msg.what != MSG_REQUEST || msg.replyTo == null) return false;
        String request = msg.getData().getString(KEY_REQUEST, "");
        Message reply = Message.obtain(null, MSG_RESPONSE);
        Bundle data = new Bundle();
        data.putString(KEY_RESPONSE, GameLink.dispatch(game(), request));
        reply.setData(data);
        try {
            msg.replyTo.send(reply);
        } catch (RemoteException ignored) {
            // The host went away; nothing to answer.
        }
        return true;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return messenger.getBinder();
    }

    @Override
    public void onDestroy() {
        thread.quitSafely();
        super.onDestroy();
    }
}
