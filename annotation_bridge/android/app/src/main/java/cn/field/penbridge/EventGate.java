package cn.field.penbridge;

/** Pure decision logic: one fresh press, no repeat or duplicate dispatch. */
public final class EventGate {
    private String lastId = "";
    private long lastEvent = -1;
    private long lastSent = -1000;
    public boolean accept(String id, long eventTime, int action, int repeats, long now) {
        if (action != 0 || repeats != 0) return false;
        if (id.equals(lastId) && eventTime == lastEvent) return false;
        lastId = id; lastEvent = eventTime;
        if (now - lastSent < 150) return false;
        lastSent = now;
        return true;
    }
}
