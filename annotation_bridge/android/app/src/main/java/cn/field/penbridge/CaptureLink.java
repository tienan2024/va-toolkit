package cn.field.penbridge;

import android.content.Context;
import android.os.SystemClock;
import org.json.JSONObject;
import java.net.*;
import java.io.*;
import java.util.ArrayDeque;

/**
 * Ordered canvas channel to the Windows receiver (TCP 18767 through adb reverse).
 * Inputs are never queued before authentication or replayed after reconnect. One instance is one
 * connection; the overlay creates a new one to reconnect. Protocol v2 sends coordinates normalized to
 * the tablet screen ("raw") when the receiver confirms support, so Windows does the mapping.
 */
final class CaptureLink implements AutoCloseable {
    enum Failure { NONE, NO_TOKEN, TOKEN, LOCKED, DISPLAY, REFUSED, BROKEN, CLOSED }

    interface Listener {
        /** Called on the link thread after the receiver answered an input that carried a tag. */
        void onResult(Object tag, String status, String message);
    }

    private static final class Pending {
        final JSONObject json; final Object tag;
        Pending(JSONObject json, Object tag) { this.json = json; this.tag = tag; }
    }

    static volatile String status = "未连接画布通道", compactStatus = "未连接", hint = "正在连接电脑…";
    private static final java.util.concurrent.atomic.AtomicInteger GENERATION = new java.util.concurrent.atomic.AtomicInteger();
    private final int generation = GENERATION.incrementAndGet();
    private final Listener listener;
    private String connected = "连接画布通道…", lastResult = "";
    private final ArrayDeque<Pending> queue = new ArrayDeque<>();
    private volatile boolean alive = true, ready, pressed, tapSupported, raw, calibrating;
    private volatile boolean streamMoves;
    private volatile Boolean control;
    private volatile String mode = "", spacedesk = "";
    private volatile int displayWidth, displayHeight;
    private volatile Failure failure = Failure.NONE;
    private String controlStatus = "";
    private volatile Socket socket;
    private int sentEdges, confirmedEdges, errors;

    CaptureLink(Context context) { this(context, null); }

    CaptureLink(Context context, Listener listener) {
        this.listener = listener;
        String token = Store.prefs(context).getString("token", "");
        int width = ResolutionConfig.width(context), height = ResolutionConfig.height(context);
        int[] screen = ScreenInfo.size(context);
        boolean stretch = ResolutionConfig.stretch(context);
        publish();
        new Thread(() -> run(token, width, height, screen[0], screen[1], stretch), "pen-canvas").start();
    }

    boolean ready() { return alive && ready; }
    boolean alive() { return alive; }
    boolean supportsTap() { return ready() && tapSupported; }
    /** True when the receiver maps tablet-screen coordinates itself (protocol v2). */
    boolean rawSupported() { return ready() && raw; }
    boolean calibrating() { return ready() && calibrating; }
    /** Windows input control as last reported; null before the first answer. */
    Boolean control() { return control; }
    String mode() { return mode; }
    /**
     * The PC dropped the spacedesk viewer during this run ("lost"): the picture under the canvas is the
     * viewer's last frame and Windows has paused tablet input.
     */
    boolean spacedeskLost() { return ready() && spacedesk.equals("lost"); }
    /** The PC sees no spacedesk viewer, without an earlier connection to compare against. */
    boolean spacedeskMissing() { return ready() && spacedesk.equals("off"); }
    Failure failure() { return failure; }
    int displayWidth() { return displayWidth; }
    int displayHeight() { return displayHeight; }

    private synchronized void publish() {
        if (generation != GENERATION.get()) return;
        status = connected + controlStatus + "\n发送 " + sentEdges + " / 执行 " + confirmedEdges + " / 错误 " + errors
                + (lastResult.isEmpty() ? "" : "\n" + lastResult);
        if (!ready) {
            switch (failure) {
                case NO_TOKEN: compactStatus = "等待配对"; hint = "等待电脑通过 USB 下发配对码"; break;
                case TOKEN: compactStatus = "配对码失效"; hint = "配对码已失效，等待电脑重新下发"; break;
                case LOCKED: compactStatus = "配对锁定"; hint = "配对暂时锁定，稍后自动重试"; break;
                case DISPLAY: compactStatus = "屏幕未确定"; hint = "电脑无法确定投屏屏幕，请在工具箱选择「目标屏幕」"; break;
                case REFUSED: compactStatus = "等待电脑"; hint = "电脑接收未就绪：打开 VT 工具箱「平板标注」页并连接 USB"; break;
                case BROKEN: compactStatus = "正在重连"; hint = "画布通道已断开，正在自动重连"; break;
                default: compactStatus = errors > 0 ? "连接异常，展开查看" : "正在连接"; hint = "正在连接电脑…";
            }
        } else if (spacedesk.equals("lost")) { compactStatus = "spacedesk 已断开"; hint = ""; }
        else if (calibrating) { compactStatus = "电脑校准中"; hint = ""; }
        else if (controlStatus.contains("仅观察")) { compactStatus = "仅观察"; hint = ""; }
        else { compactStatus = "画布已连接"; hint = ""; }
    }

    synchronized void localFeedback(String message) { lastResult = message; publish(); }

    private synchronized boolean canQueue() {
        if (!ready()) {
            if (alive) { lastResult = "通道尚未就绪，请等连接成功后重新落笔"; publish(); }
            return false;
        }
        return true;
    }

    synchronized boolean send(String phase, double x, double y, String button) { return send(phase, x, y, button, null); }

    synchronized boolean send(String phase, double x, double y, String button, Object tag) {
        if (!canQueue()) return false;
        try {
            if (phase.equals("down")) pressed = true; else if (phase.equals("up") || phase.equals("release")) pressed = false;
            JSONObject obj = new JSONObject().put("phase", phase).put("x", x).put("y", y).put("button", button).put("queued", SystemClock.elapsedRealtime());
            if (phase.equals("move") && !queue.isEmpty() && queue.peekLast().json.optString("phase").equals("move")) queue.removeLast();
            if (queue.size() >= 128) { fail(Failure.BROKEN, "通道拥堵，已断开并自动重连"); return false; }
            queue.addLast(new Pending(obj, tag)); notifyAll(); return true;
        } catch (Exception ex) { fail(Failure.BROKEN, "输入异常，已断开并自动重连"); return false; }
    }

    synchronized boolean zoom(int direction, double x, double y) {
        if (!ready()) return false;
        for (Pending pending : queue) if (pending.json.optBoolean("zoom")) return false;
        if (queue.size() >= 12) return false;
        try {
            JSONObject event = new JSONObject().put("phase", "action")
                .put("command", direction > 0 ? "wheel_up" : "wheel_down")
                .put("x", x).put("y", y).put("queued", SystemClock.elapsedRealtime()).put("zoom", true);
            queue.addLast(new Pending(event, null));
            notifyAll();
            return true;
        } catch (org.json.JSONException badCoordinate) { return false; }
    }

    synchronized void discardQueuedZoom() {
        java.util.Iterator<Pending> events = queue.iterator();
        while (events.hasNext()) if (events.next().json.optBoolean("zoom")) events.remove();
    }

    synchronized boolean action(String command) { return action(command, null, null, null); }

    synchronized boolean action(String command, Double x, Double y) { return action(command, x, y, null); }

    synchronized boolean action(String command, Double x, Double y, Object tag) {
        if (!canQueue()) return false;
        try {
            if (queue.size() >= 128) { fail(Failure.BROKEN, "通道拥堵，已断开并自动重连"); return false; }
            JSONObject event = new JSONObject().put("phase", "action").put("command", command).put("queued", SystemClock.elapsedRealtime());
            if (x != null && y != null) event.put("x", x).put("y", y);
            queue.addLast(new Pending(event, tag)); notifyAll(); return true;
        } catch (Exception ex) { fail(Failure.BROKEN, "输入异常，已断开并自动重连"); return false; }
    }

    private synchronized void fail(Failure kind, String message) {
        failure = kind; connected = message; controlStatus = ""; ready = false; errors++; publish(); close(false);
    }

    private void deny(JSONObject reply) {
        String reason = reply.optString("reason");
        String message = reply.optString("message", "画布未获授权，请检查配对码");
        Failure kind = reason.equals("token") ? Failure.TOKEN : reason.equals("locked") ? Failure.LOCKED
                : reason.equals("display") ? Failure.DISPLAY
                : message.contains("配对") ? Failure.TOKEN : Failure.BROKEN;
        fail(kind, message);
    }

    private void run(String token, int width, int height, int screenWidth, int screenHeight, boolean stretch) {
        if (!token.matches("[0-9]{8}")) { fail(Failure.NO_TOKEN, "尚未配对：在电脑 VT 工具箱打开「平板标注」页并连接 USB，配对码会自动下发"); return; }
        try (Socket s = new Socket()) {
            socket = s; if (!alive) return;
            s.connect(new InetSocketAddress("127.0.0.1", 18767), 2200); s.setSoTimeout(2500); s.setTcpNoDelay(true);
            InputStream in = new BufferedInputStream(s.getInputStream()); OutputStream out = s.getOutputStream();
            JSONObject auth = new JSONObject().put("token", token).put("v", 2).put("client", BuildConfig.VERSION_NAME)
                .put("streamMoves", true).put("autoDisplay", true);
            if (screenWidth >= 64 && screenHeight >= 64)
                auth.put("raw", true).put("screenWidth", screenWidth).put("screenHeight", screenHeight).put("fit", stretch ? "stretch" : "contain");
            if (ResolutionConfig.valid(width, height)) auth.put("width", width).put("height", height);
            write(out, auth);
            JSONObject first = read(in);
            if (!first.optString("status").equals("ready")) { deny(first); return; }
            synchronized (this) {
                if (!alive) return;
                connected = first.optString("message", "通道已连接 · 等待操作"); lastResult = "";
                tapSupported = first.optBoolean("tap"); streamMoves = first.optBoolean("streamMoves");
                raw = first.optBoolean("raw"); failure = Failure.NONE;
                updateFlags(first);
                displayWidth = first.optInt("displayWidth"); displayHeight = first.optInt("displayHeight");
                ready = true; publish();
            }
            while (alive) {
                Pending next;
                synchronized (this) { if (queue.isEmpty()) wait(180); if (!alive) break; next = queue.pollFirst(); }
                JSONObject message = next == null ? new JSONObject().put("phase", "keep").put("pressed", pressed) : next.json;
                String phase = message.optString("phase"); long age = SystemClock.elapsedRealtime() - message.optLong("queued");
                boolean zoom = message.optBoolean("zoom");
                if (next != null && ((phase.equals("move") && age > 300) || (zoom && age > 200))) continue;
                message.remove("zoom");
                if (next != null && (phase.equals("down") || phase.equals("tap") || phase.equals("action")) && age > 500) {
                    fail(Failure.BROKEN, "输入等待过久，已断开并自动重连");
                    return;
                }
                boolean edge = phase.equals("down") || phase.equals("up") || phase.equals("tap") || phase.equals("action");
                message.remove("queued"); write(out, message);
                if (streamMoves && phase.equals("move")) continue;
                synchronized (this) { if (edge) sentEdges++; }
                JSONObject reply = read(in); String response = reply.optString("status");
                synchronized (this) {
                    updateFlags(reply);
                    if (edge && response.equals("executed")) confirmedEdges++;
                    if (response.equals("error") || response.equals("denied")) errors++;
                    if ((edge && !response.equals("ignored")) || response.equals("error") || response.equals("denied")) {
                        lastResult = reply.optString("message", "电脑已收到事件"); publish();
                        if (!phase.equals("up")) Store.log(lastResult);
                    } else publish();
                }
                if (next != null && next.tag != null && listener != null) listener.onResult(next.tag, response, reply.optString("message"));
            }
        } catch (Exception ex) {
            if (alive) fail(ex instanceof ConnectException ? Failure.REFUSED : Failure.BROKEN,
                    ex instanceof ConnectException ? "电脑接收未就绪：请打开 VT 工具箱「平板标注」页并连接 USB" : "画布通道已断开，正在自动重连");
        } finally { synchronized (this) { ready = false; alive = false; socket = null; queue.clear(); } }
    }

    static void testConnection(Context context) {
        String token = Store.prefs(context).getString("token", "").trim();
        if (!token.matches("[0-9]{8}")) { Store.connection = "尚未配对：在电脑 VT 工具箱连接平板，配对码会自动下发"; return; }
        Store.connection = "正在测试画布连接…";
        int[] screen = ScreenInfo.size(context);
        new Thread(() -> {
            try (Socket socket = new Socket()) {
                socket.connect(new InetSocketAddress("127.0.0.1", 18767), 2200);
                socket.setSoTimeout(2500);
                OutputStream out = socket.getOutputStream();
                JSONObject probe = new JSONObject().put("token", token).put("v", 2).put("client", BuildConfig.VERSION_NAME)
                    .put("autoDisplay", true).put("probe", true);
                if (screen[0] >= 64 && screen[1] >= 64) probe.put("raw", true).put("screenWidth", screen[0]).put("screenHeight", screen[1]);
                write(out, probe);
                JSONObject result = read(new BufferedInputStream(socket.getInputStream()));
                boolean ok = result.optString("status").equals("ready");
                String suffix = "";
                if (ok) {
                    String mode = result.optString("mode");
                    suffix = mode.equals("auto") ? " · 开始接管后电脑自动允许控制"
                           : mode.equals("observe") || !result.optBoolean("control") ? " · 电脑仅观察" : " · 电脑已允许控制";
                }
                Store.connection = (ok ? "连接正常：" : "") + result.optString("message", "电脑返回未知响应") + suffix;
            } catch (IOException ex) {
                Store.connection = "画布连接失败：请打开 VT 工具箱「平板标注」页，并确认 USB 已连接、已允许调试";
            } catch (Exception ex) {
                Store.connection = "画布响应异常，请查看 VT 工具箱的连接诊断";
            }
            Store.log(Store.connection);
        }, "pen-canvas-test").start();
    }

    private void updateFlags(JSONObject reply) {
        if (reply.has("control")) {
            control = reply.optBoolean("control");
            controlStatus = control ? " · 控制开启" : " · 仅观察";
        }
        if (reply.has("calibrating")) calibrating = reply.optBoolean("calibrating");
        if (reply.has("mode")) mode = reply.optString("mode");
        if (reply.has("spacedesk")) spacedesk = reply.optString("spacedesk");
    }

    private static void write(OutputStream out, JSONObject obj) throws IOException { out.write((obj.toString() + "\n").getBytes("UTF-8")); out.flush(); }

    private static JSONObject read(InputStream in) throws Exception {
        ByteArrayOutputStream b = new ByteArrayOutputStream(); int c;
        while ((c = in.read()) != -1 && c != '\n') { if (b.size() >= 2048) throw new IOException("large response"); b.write(c); }
        if (c == -1) throw new EOFException();
        return new JSONObject(b.toString("UTF-8"));
    }

    @Override public void close() { close(true); }

    private synchronized void close(boolean byOwner) {
        if (byOwner && alive) failure = Failure.CLOSED;
        ready = false; alive = false; pressed = false; queue.clear(); notifyAll();
        try { if (socket != null) socket.close(); } catch (IOException ignored) {}
    }
}
