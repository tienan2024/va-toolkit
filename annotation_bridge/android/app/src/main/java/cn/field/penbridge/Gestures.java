package cn.field.penbridge;

import java.util.Locale;

/** Pure gesture and follow-focus decisions, kept free of Android types for unit tests. */
final class Gestures {
    private Gestures() {}

    static final int UNDECIDED = 0, PINCH = 1, PAN = 2;
    /** A two-finger tap lasts at most this long. */
    static final long TAP_MS = 350;
    /** The comfort zone is this share of the follow region, centred. */
    static final double COMFORT = 0.5;

    /**
     * Two fingers either change their spread (pinch to zoom) or move together (drag the picture).
     * Undecided until one of the two clearly dominates.
     */
    static int classify(double startSpan, double span, float startX, float startY, float x, float y, float slop) {
        if (startSpan <= 0 || span <= 0) return UNDECIDED;
        double spread = Math.abs(span - startSpan);
        double travel = Math.hypot(x - startX, y - startY);
        double ratio = Math.abs(Math.log(span / startSpan));
        if (ratio >= 0.1 && spread > travel) return PINCH;
        if (travel >= slop * 1.5 && travel >= spread) return PAN;
        return UNDECIDED;
    }

    static boolean isTwoFingerTap(long duration, double travel, double spread, float slop) {
        return duration <= TAP_MS && travel < slop && spread < slop;
    }

    /** Follow region {left, top, right, bottom} in coordinates normalized to the tablet screen. */
    static double[] region(double u1, double v1, double u2, double v2) {
        double left = Math.min(u1, u2), right = Math.max(u1, u2), top = Math.min(v1, v2), bottom = Math.max(v1, v2);
        if (right - left < 0.15 || bottom - top < 0.15) return null;
        return new double[]{clamp(left), clamp(top), clamp(right), clamp(bottom)};
    }

    static boolean inside(double[] r, double u, double v) {
        return r != null && u >= r[0] && u <= r[2] && v >= r[1] && v <= r[3];
    }

    static double[] center(double[] r) {
        return new double[]{(r[0] + r[2]) / 2, (r[1] + r[3]) / 2};
    }

    /** True when a point inside the region lies outside its central comfort zone. */
    static boolean needsPan(double[] r, double u, double v) {
        if (!inside(r, u, v)) return false;
        double[] c = center(r);
        return Math.abs(u - c[0]) > (r[2] - r[0]) * COMFORT / 2 || Math.abs(v - c[1]) > (r[3] - r[1]) * COMFORT / 2;
    }

    static String encode(double[] r) {
        return String.format(Locale.ROOT, "%.4f,%.4f,%.4f,%.4f", r[0], r[1], r[2], r[3]);
    }

    static double[] decode(String text) {
        if (text == null) return null;
        String[] parts = text.split(",");
        if (parts.length != 4) return null;
        try {
            return region(Double.parseDouble(parts[0]), Double.parseDouble(parts[1]), Double.parseDouble(parts[2]), Double.parseDouble(parts[3]));
        } catch (NumberFormatException bad) {
            return null;
        }
    }

    private static double clamp(double value) { return Math.max(0, Math.min(1, value)); }
}
