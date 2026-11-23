package cn.field.penbridge;
import org.junit.Test;
import static org.junit.Assert.*;
public class EventGateTest {
    @Test public void duplicateActivityAndServiceOnlySendOnce(){EventGate g=new EventGate();assertTrue(g.accept("pen",123,0,0,1000));assertFalse(g.accept("pen",123,0,0,1400));}
    @Test public void upAndRepeatNeverSend(){EventGate g=new EventGate();assertFalse(g.accept("pen",123,1,0,1000));assertFalse(g.accept("pen",124,0,1,1100));assertTrue(g.accept("pen",125,0,0,1200));}
    @Test public void floodIsBoundedButNextGestureWorks(){EventGate g=new EventGate();assertTrue(g.accept("pen",1,0,0,1000));assertFalse(g.accept("pen",2,0,0,1050));assertTrue(g.accept("pen",3,0,0,1200));}
}
