package cn.field.penbridge;

import android.content.Context;
import android.os.Build;
import android.util.DisplayMetrics;
import android.view.WindowManager;

/** Physical size of the tablet screen in pixels, including system bars, in the current rotation. */
final class ScreenInfo {
    private ScreenInfo() {}

    static int[] size(Context context) {
        try {
            WindowManager manager = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);
            if (manager == null) return new int[]{0, 0};
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Rect bounds = manager.getMaximumWindowMetrics().getBounds();
                return new int[]{bounds.width(), bounds.height()};
            }
            DisplayMetrics metrics = new DisplayMetrics();
            manager.getDefaultDisplay().getRealMetrics(metrics);
            return new int[]{metrics.widthPixels, metrics.heightPixels};
        } catch (RuntimeException unavailable) {
            return new int[]{0, 0};
        }
    }

    /** Normalizes a screen-space position to [0, 1]. */
    static double normalize(float position, int size) {
        if (size <= 1) return 0;
        return Math.max(0, Math.min(1, position / (size - 1)));
    }
}
