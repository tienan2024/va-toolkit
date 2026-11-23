package cn.field.penbridge;

/** Converts accumulated distance ratios to wheel detents, independent of pixel density. */
final class PinchScroll {
    private static final double LOG_STEP=Math.log(1.08);
    private double previousSpan, remainder;
    private long lastDispatch;

    void begin(double span,long time) {
        previousSpan=span;
        remainder=0;
        lastDispatch=time-45;
    }

    int sample(double span,long time) {
        if(span<=0||previousSpan<=0)return 0;
        remainder=Math.max(-3*LOG_STEP,Math.min(3*LOG_STEP,remainder+Math.log(span/previousSpan)));
        previousSpan=span;
        if(time-lastDispatch<45)return 0;
        if(remainder>=LOG_STEP)return 1;
        if(remainder<=-LOG_STEP)return -1;
        return 0;
    }

    void dispatched(int direction,long time) {
        remainder-=direction*LOG_STEP;
        lastDispatch=time;
    }
}
