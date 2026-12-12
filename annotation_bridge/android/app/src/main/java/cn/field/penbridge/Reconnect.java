package cn.field.penbridge;

/** Retry delay for the canvas channel while the overlay is shown. Pure logic for unit tests. */
final class Reconnect {
    private Reconnect() {}

    static long delay(CaptureLink.Failure failure, int attempts) {
        switch (failure) {
            case CLOSED: return -1;            // Closed on purpose; the owner decides.
            case NO_TOKEN: return 2000;        // Waiting for the toolbox to deliver a code over USB.
            case TOKEN: return 3000;           // A new code arrives through PairReceiver and reconnects at once.
            case LOCKED: return 10000;
            case DISPLAY: return 3000;         // Waiting for the user to pick the target screen.
            default:
                return Math.min(3000, 500L << Math.min(3, Math.max(0, attempts)));
        }
    }
}
