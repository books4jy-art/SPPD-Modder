package io.github.sppdmodder.gamelink;

/** A game refuses a GameLink request. code: forbidden, bad_request, unknown, ... */
public class GameLinkException extends Exception {
    public final String code;

    public GameLinkException(String code, String message) {
        super(message);
        this.code = code;
    }
}
