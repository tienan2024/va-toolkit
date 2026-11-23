package cn.field.penbridge;
import org.junit.Test;
import static org.junit.Assert.*;
public class CanvasTransformTest {
    @Test public void letterboxedDesktopMapsCornersAndClampsUp(){CanvasTransform t=new CanvasTransform();assertTrue(t.set(100,50,1100,650));assertEquals(0,t.x(100),.0001);assertEquals(1,t.y(650),.0001);assertEquals(.5,t.x(600),.0001);assertEquals(1,t.x(1300),.0001);assertFalse(t.contains(40,60));}
    @Test public void badCalibrationNeverEnablesInput(){CanvasTransform t=new CanvasTransform();assertFalse(t.set(400,300,100,100));assertFalse(t.ready);assertFalse(t.set(Float.NaN,0,1000,1000));}
    @Test public void resolutionFitIgnoresLetterboxesAndMapsImageCorners(){CanvasTransform t=new CanvasTransform();assertTrue(t.automatic(1600,1000,2400,1350,false));assertFalse(t.contains(800,20));assertEquals(50,t.top,.01);assertEquals(0,t.x(0),.001);assertEquals(1,t.y(950),.001);assertEquals(.5,t.y(500),.001);}
    @Test public void stretchedProjectionAndRotationUseCurrentCanvasSize(){CanvasTransform t=new CanvasTransform();assertTrue(t.automatic(1000,1600,2400,1350,true));assertEquals(0,t.top,.01);assertEquals(1,t.x(1000),.001);assertTrue(t.automatic(1000,1600,2400,1350,false));assertFalse(t.contains(500,100));assertEquals(.5,t.y(800),.001);assertFalse(t.automatic(0,1000,2400,1350,false));}
    @Test public void customShortcutAcceptsCombinationsAndRejectsCommands(){assertTrue(ButtonMaps.valid("CTRL+SHIFT+Z"));assertTrue(ButtonMaps.valid("F12"));assertTrue(ButtonMaps.valid("DELETE"));assertFalse(ButtonMaps.valid("CTRL+CTRL+Z"));assertFalse(ButtonMaps.valid("WIN+R"));assertFalse(ButtonMaps.valid("rm -rf"));}
}
