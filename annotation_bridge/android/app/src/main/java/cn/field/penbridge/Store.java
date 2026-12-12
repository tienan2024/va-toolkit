package cn.field.penbridge;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;
import java.text.SimpleDateFormat;
import java.util.ArrayDeque;
import java.util.Date;
import java.util.Locale;

final class Store {
    static final String[] NAMES = {"轻捏", "双击笔身", "笔身上滑", "笔身下滑"};
    static final String[] COMMANDS = {"right", "right", "wheel_up", "wheel_down"};
    private static final ArrayDeque<String> LOG = new ArrayDeque<>();
    private static final EventGate GATE = new EventGate();
    static int learning = -1;
    static long learnUntil;
    static int foregroundKeys, backgroundKeys;
    static boolean activityVisible;
    static volatile String connection = "尚未连接电脑";
    static String lastPen = "请在下面的画板上落笔或悬浮";
    static long lastKeyTime = -1;
    static String lastKeyId = "";

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("penbridge", Context.MODE_PRIVATE); }
    /** Stores the pairing code; returns true when it changed. usb marks codes delivered by the toolbox. */
    static boolean saveToken(Context c, String token, boolean usb) {
        SharedPreferences p = prefs(c);
        boolean changed = !token.equals(p.getString("token", ""));
        p.edit().putString("token", token).putBoolean("token_usb", usb).putLong("token_at", System.currentTimeMillis()).commit();
        return changed;
    }
    static boolean tokenFromUsb(Context c) { return prefs(c).getBoolean("token_usb", false); }
    static long tokenTime(Context c) { return prefs(c).getLong("token_at", 0); }
    static synchronized void log(String message) {
        LOG.addLast(new SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(new Date()) + "  " + message);
        while (LOG.size() > 160) LOG.removeFirst();
    }
    static synchronized String logs() { StringBuilder b = new StringBuilder(); for (String s : LOG) b.append(s).append('\n'); return b.toString(); }
    static synchronized void clear() { LOG.clear(); foregroundKeys = 0; backgroundKeys = 0; }
    static String report(Context c) {
        StringBuilder b = new StringBuilder("标注助手 " + BuildConfig.VERSION_NAME + " 检测报告\n");
        b.append(Build.MANUFACTURER).append(' ').append(Build.MODEL).append(" Android ").append(Build.VERSION.RELEASE).append('\n');
        b.append("前台非文字按键: ").append(foregroundKeys).append(" 后台非文字按键: ").append(backgroundKeys).append('\n');
        for (int i=0; i<NAMES.length; i++) b.append(NAMES[i]).append(": ").append(prefs(c).contains("map"+i) ? "已学习" : "未学习").append('\n');
        b.append("备注：按键计数不等于小米手势已兼容；需要逐项真机验证。连接码和文字输入不包含在报告中。\n\n");
        return b.append(logs()).toString();
    }
    static void learn(int slot) {
        learning = slot; learnUntil = SystemClock.uptimeMillis() + 15000;
        log("学习「"+NAMES[slot]+"」：请在 15 秒内只做一次该手势");
    }
    static void expireLearning() {
        if (learning >= 0 && SystemClock.uptimeMillis() > learnUntil) {
            learning = -1; log("学习超时：没有收到可用按键。不能据此判断笔故障。");
        }
    }
    static boolean allowed(KeyEvent e) {
        if (e.getUnicodeChar() != 0) return false;
        switch (e.getKeyCode()) {
            case KeyEvent.KEYCODE_HOME: case KeyEvent.KEYCODE_BACK: case KeyEvent.KEYCODE_POWER:
            case KeyEvent.KEYCODE_VOLUME_DOWN: case KeyEvent.KEYCODE_VOLUME_UP: case KeyEvent.KEYCODE_VOLUME_MUTE:
            case KeyEvent.KEYCODE_ENTER: case KeyEvent.KEYCODE_DEL: case KeyEvent.KEYCODE_FORWARD_DEL:
            case KeyEvent.KEYCODE_TAB: case KeyEvent.KEYCODE_ESCAPE: case KeyEvent.KEYCODE_MENU:
            case KeyEvent.KEYCODE_APP_SWITCH: case KeyEvent.KEYCODE_SHIFT_LEFT: case KeyEvent.KEYCODE_SHIFT_RIGHT:
            case KeyEvent.KEYCODE_CTRL_LEFT: case KeyEvent.KEYCODE_CTRL_RIGHT: case KeyEvent.KEYCODE_ALT_LEFT:
            case KeyEvent.KEYCODE_ALT_RIGHT: case KeyEvent.KEYCODE_META_LEFT: case KeyEvent.KEYCODE_META_RIGHT:
            case KeyEvent.KEYCODE_CAPS_LOCK: case KeyEvent.KEYCODE_DPAD_UP: case KeyEvent.KEYCODE_DPAD_DOWN:
            case KeyEvent.KEYCODE_DPAD_LEFT: case KeyEvent.KEYCODE_DPAD_RIGHT: case KeyEvent.KEYCODE_DPAD_CENTER:
                return false;
            default: return e.getDevice() != null;
        }
    }
    static String identity(KeyEvent e) {
        InputDevice d = e.getDevice();
        return (d == null ? "none" : d.getDescriptor()) + ":" + e.getKeyCode() + ":" + e.getScanCode();
    }
    static void key(Context c, KeyEvent e, boolean service) {
        expireLearning();
        if (!allowed(e) || e.getAction() != KeyEvent.ACTION_DOWN || e.getRepeatCount() != 0) return;
        String id = identity(e);
        if (lastKeyTime == e.getEventTime() && lastKeyId.equals(id)) return;
        lastKeyTime = e.getEventTime(); lastKeyId = id;
        boolean background = service && !activityVisible;
        SharedPreferences p = prefs(c);
        int mapped = -1;
        for (int i=0; i<NAMES.length; i++) if (id.equals(p.getString("map"+i, ""))) mapped = i;
        InputDevice d = e.getDevice();
        String name = d == null ? "" : d.getName().toLowerCase(Locale.ROOT);
        boolean pen = (e.getSource() & InputDevice.SOURCE_STYLUS) == InputDevice.SOURCE_STYLUS
                || name.contains("stylus") || name.contains(" pen") || name.startsWith("pen");
        // Outside explicit learning, ignore unrelated background keyboard/media events.
        if (background && learning < 0 && mapped < 0 && !pen) return;
        if (background) backgroundKeys++; else foregroundKeys++;
        log((background ? "后台" : "前台") + " key="+e.getKeyCode()+" scan="+e.getScanCode()+" source="+e.getSource());
        if (learning >= 0) {
            int slot = learning; learning = -1;
            if (mapped >= 0 && mapped != slot) {
                log("未保存：与「"+NAMES[mapped]+"」收到相同事件，暂时无法区分。先清除原映射再试。");
                return;
            }
            p.edit().putString("map"+slot,id).apply();
            log("已学习「"+NAMES[slot]+"」。请切到 spacedesk 后再次验证后台计数。");
            return;
        }
        if (mapped >= 0 && p.getBoolean("forward",false)
                && GATE.accept(id,e.getEventTime(),e.getAction(),e.getRepeatCount(),SystemClock.uptimeMillis())) {
            Bridge.send(c,COMMANDS[mapped]);
        }
    }
}
