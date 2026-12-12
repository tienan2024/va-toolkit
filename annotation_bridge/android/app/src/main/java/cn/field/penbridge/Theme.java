package cn.field.penbridge;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.widget.Button;
import android.widget.TextView;

/** The desktop toolbox palette ("经典深蓝 · 铜橙") and small view factories shared by all screens. */
final class Theme {
    private Theme() {}

    static final int NAVY = 0xff172332, NAVY_2 = 0xff25374c, NAVY_3 = 0xff354257, NAV_TEXT = 0xffd1dbe8, NAV_MUTED = 0xff97a8bd;
    static final int COPPER = 0xffb5531c, COPPER_DARK = 0xff984215, COPPER_SOFT = 0xfffff0e4, COPPER_INK = 0xff78360e;
    static final int PAGE = 0xfff5f6f8, CARD = 0xffffffff, LINE = 0xffd6dfe9, FIELD_LINE = 0xffc8d1dd;
    static final int INK = 0xff263548, TITLE = 0xff18283a, MUTED = 0xff58687b;
    static final int INFO_BG = 0xffe8eef4, INFO_INK = 0xff30465e, WARN_BG = 0xfffff0e7, WARN_INK = 0xff8e3e19;
    static final int OK = 0xff2f8f5b, WAIT = 0xffc98a1b, ERROR = 0xffc4462b, OFF = 0xff9aa5b1;

    static int dp(Context c, float value) { return Math.round(value * c.getResources().getDisplayMetrics().density); }

    static GradientDrawable rect(Context c, int color, float radiusDp, int stroke) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(c, radiusDp));
        if (stroke != 0) d.setStroke(dp(c, 1), stroke);
        return d;
    }

    static Drawable ripple(Drawable content, int ripple) {
        return new RippleDrawable(ColorStateList.valueOf(ripple), content, null);
    }

    static TextView text(Context c, String value, float sp, int color, boolean bold) {
        TextView t = new TextView(c);
        t.setText(value);
        t.setTextSize(sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return t;
    }

    /** Toolbox primary (copper) or default (white, bordered) button. */
    static Button button(Context c, String title, boolean primary, Runnable action) {
        Button b = new Button(c);
        b.setText(title);
        b.setAllCaps(false);
        b.setTextSize(14);
        b.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        b.setTextColor(primary ? 0xffffffff : INK);
        b.setMinWidth(0); b.setMinimumWidth(0); b.setMinHeight(0); b.setMinimumHeight(0);
        b.setPadding(dp(c, 14), 0, dp(c, 14), 0);
        b.setStateListAnimator(null);
        b.setElevation(0);
        b.setGravity(Gravity.CENTER);
        b.setBackground(ripple(primary ? rect(c, COPPER, 6, 0) : rect(c, CARD, 6, FIELD_LINE), primary ? 0x40ffffff : 0x22b5531c));
        b.setOnClickListener(v -> action.run());
        return b;
    }

    static int level(String status) {
        switch (status) {
            case "ok": return OK;
            case "wait": return WAIT;
            case "error": return ERROR;
            default: return OFF;
        }
    }
}
