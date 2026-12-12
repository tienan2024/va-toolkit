package cn.field.penbridge;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class ReconnectTest {
    @Test public void deliberateCloseIsNotRetried() {
        assertTrue(Reconnect.delay(CaptureLink.Failure.CLOSED, 0) < 0);
    }

    @Test public void transientFailuresBackOffToThreeSeconds() {
        assertEquals(500, Reconnect.delay(CaptureLink.Failure.REFUSED, 0));
        assertEquals(1000, Reconnect.delay(CaptureLink.Failure.BROKEN, 1));
        assertEquals(2000, Reconnect.delay(CaptureLink.Failure.REFUSED, 2));
        assertEquals(3000, Reconnect.delay(CaptureLink.Failure.REFUSED, 3));
        assertEquals(3000, Reconnect.delay(CaptureLink.Failure.BROKEN, 40));
    }

    @Test public void pairingProblemsWaitForTheToolbox() {
        assertEquals(3000, Reconnect.delay(CaptureLink.Failure.TOKEN, 0));
        assertEquals(2000, Reconnect.delay(CaptureLink.Failure.NO_TOKEN, 5));
        assertEquals(10000, Reconnect.delay(CaptureLink.Failure.LOCKED, 0));
    }

    @Test public void screenPositionsNormalizeToTheFullDisplay() {
        assertEquals(0.0, ScreenInfo.normalize(0, 3200), 1e-9);
        assertEquals(1.0, ScreenInfo.normalize(3199, 3200), 1e-9);
        assertEquals(0.5, ScreenInfo.normalize(1599.5f, 3200), 1e-9);
        assertEquals(1.0, ScreenInfo.normalize(5000, 3200), 1e-9);
        assertEquals(0.0, ScreenInfo.normalize(-4, 3200), 1e-9);
    }

    @Test public void resultColoursAreDistinct() {
        assertTrue(CaptureOverlay.markColor("executed") != CaptureOverlay.markColor("observed"));
        assertTrue(CaptureOverlay.markColor("error") != CaptureOverlay.markColor("executed"));
        assertEquals(CaptureOverlay.markColor("denied"), CaptureOverlay.markColor("error"));
    }
}
