package cn.field.penbridge;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class GesturesTest {
    private static final float SLOP = 16;

    @Test public void spreadingFingersIsAPinch() {
        assertEquals(Gestures.PINCH, Gestures.classify(200, 260, 500, 500, 503, 502, SLOP));
        assertEquals(Gestures.PINCH, Gestures.classify(300, 230, 500, 500, 498, 501, SLOP));
    }

    @Test public void fingersMovingTogetherDragThePicture() {
        assertEquals(Gestures.PAN, Gestures.classify(200, 205, 500, 500, 560, 520, SLOP));
    }

    @Test public void smallMotionStaysUndecided() {
        assertEquals(Gestures.UNDECIDED, Gestures.classify(200, 204, 500, 500, 506, 503, SLOP));
        assertEquals(Gestures.UNDECIDED, Gestures.classify(0, 204, 500, 500, 506, 503, SLOP));
    }

    @Test public void twoFingerTapIsShortAndStill() {
        assertTrue(Gestures.isTwoFingerTap(180, 4, 3, SLOP));
        assertFalse(Gestures.isTwoFingerTap(600, 4, 3, SLOP));
        assertFalse(Gestures.isTwoFingerTap(180, 30, 3, SLOP));
        assertFalse(Gestures.isTwoFingerTap(180, 4, 40, SLOP));
    }

    @Test public void regionIsNormalizedAndRejectsTinyAreas() {
        assertArrayEquals(new double[]{0.1, 0.12, 0.8, 0.95}, Gestures.region(0.8, 0.95, 0.1, 0.12), 1e-9);
        assertNull(Gestures.region(0.4, 0.4, 0.5, 0.9));
        assertArrayEquals(new double[]{0.1, 0.12, 0.8, 0.95}, Gestures.decode(Gestures.encode(Gestures.region(0.1, 0.12, 0.8, 0.95))), 1e-4);
        assertNull(Gestures.decode("bad"));
        assertNull(Gestures.decode(null));
    }

    @Test public void onlyPointsOutsideTheComfortZonePanTheView() {
        double[] region = Gestures.region(0.1, 0.1, 0.9, 0.9);
        assertArrayEquals(new double[]{0.5, 0.5}, Gestures.center(region), 1e-9);
        assertFalse(Gestures.needsPan(region, 0.5, 0.5));
        assertFalse(Gestures.needsPan(region, 0.65, 0.4));   // inside the central half
        assertTrue(Gestures.needsPan(region, 0.85, 0.5));    // near the right edge
        assertTrue(Gestures.needsPan(region, 0.5, 0.15));    // near the top edge
        assertFalse(Gestures.needsPan(region, 0.95, 0.5));   // outside the image area: no pan
        assertFalse(Gestures.needsPan(null, 0.85, 0.5));
    }
}
