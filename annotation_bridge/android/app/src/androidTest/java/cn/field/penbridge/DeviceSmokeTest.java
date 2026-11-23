package cn.field.penbridge;

import android.content.Intent;
import android.test.InstrumentationTestCase;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;
import java.net.ServerSocket;
import java.net.Socket;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

/** Runs only in the isolated emulator. Synthetic input is not pen compatibility evidence. */
public class DeviceSmokeTest extends InstrumentationTestCase {
    private MainActivity activity;
    @Override protected void setUp() throws Exception {
        super.setUp();Intent i=new Intent(getInstrumentation().getTargetContext(),MainActivity.class);i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity=(MainActivity)getInstrumentation().startActivitySync(i);getInstrumentation().waitForIdleSync();
    }
    @Override protected void tearDown() throws Exception {if(activity!=null)getInstrumentation().runOnMainSync(()->activity.finish());super.tearDown();}
    public void testActivityAndLearningControl() throws Throwable {
        runTestOnUiThread(()->{
            View root=activity.getWindow().getDecorView();find(root,"输入诊断").performClick();assertNotNull(find(root,"标注助手"));
            View learn=find(root,"学习轻捏");assertNotNull(learn);learn.performClick();assertEquals(0,Store.learning);
            Store.learning=-1;
            assertFalse(Store.allowed(new KeyEvent(KeyEvent.ACTION_DOWN,KeyEvent.KEYCODE_A)));
            assertFalse(Store.allowed(new KeyEvent(KeyEvent.ACTION_DOWN,KeyEvent.KEYCODE_VOLUME_UP)));
        });
    }
    public void testPageNavigationPreservesLearningState() throws Throwable {
        runTestOnUiThread(()->{
            View root=activity.getWindow().getDecorView();
            find(root,"学习轻捏").performClick();
            find(root,"电脑连接").performClick();assertTrue(find(root,"接管设置").isShown());
            assertFalse(find(root,"输入测试").isShown());
            find(root,"输入诊断").performClick();assertTrue(find(root,"输入测试").isShown());assertEquals(0,Store.learning);
            find(root,"取消学习").performClick();assertEquals(-1,Store.learning);
        });
    }
    public void testConnectionCodeIsNotExported() throws Throwable {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));
        Store.prefs(activity).edit().putString("token",token).commit();
        assertFalse(Store.report(activity).contains(token));
        Store.prefs(activity).edit().remove("token").commit();
    }
    public void testPermissionGuideDoesNotAssumeUsbConnectionIsPermission() throws Throwable {
        runTestOnUiThread(()->{
            assertFalse(PermissionGuide.enabled(activity));
            android.app.AlertDialog dialog=PermissionGuide.show(activity);
            assertEquals("打开辅助功能",dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).getText().toString());
            assertEquals("打开应用信息",dialog.getButton(android.app.AlertDialog.BUTTON_NEUTRAL).getText().toString());
            dialog.dismiss();
            android.app.AlertDialog canvas=PermissionGuide.showCanvas(activity);
            assertEquals("打开悬浮窗设置",canvas.getButton(android.app.AlertDialog.BUTTON_POSITIVE).getText().toString());
            assertFalse(canvas.getButton(android.app.AlertDialog.BUTTON_NEUTRAL).isShown());canvas.dismiss();
        });
    }
    public void testCustomMappingPersistsAndSurfaceConsumesTouch() throws Throwable {
        final android.app.AlertDialog[] editor=new android.app.AlertDialog[1];
        final String[] old=new String[1];final int[] index=new int[1];
        runTestOnUiThread(()->{
            android.content.SharedPreferences p=Store.prefs(activity);old[0]=p.getString("canvas_key_0","");index[0]=p.getInt("canvas_button_0",0);
            editor[0]=ButtonMaps.edit(activity);View form=editor[0].getWindow().getDecorView();first(form,android.widget.Spinner.class).setSelection(ButtonMaps.CUSTOM);first(form,android.widget.EditText.class).setText("Ctrl+Shift+Z");
        });
        getInstrumentation().waitForIdleSync();
        runTestOnUiThread(()->{
            editor[0].getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick();assertEquals("key:CTRL+SHIFT+Z",ButtonMaps.command(activity,0));assertEquals("CTRL+SHIFT+Z",ButtonMaps.name(activity,0));
            Store.prefs(activity).edit().putInt("canvas_button_0",index[0]).putString("canvas_key_0",old[0]).commit();
            CaptureOverlay view=new CaptureOverlay(activity,()->{});((ViewGroup)activity.findViewById(android.R.id.content)).addView(view,new android.widget.FrameLayout.LayoutParams(-1,-1));View surface=find(view,"透明触摸输入画布");assertNotNull(surface);assertNotNull(find(view,"立即退出透明画布接管"));
            long now=android.os.SystemClock.uptimeMillis();android.view.MotionEvent down=android.view.MotionEvent.obtain(now,now,android.view.MotionEvent.ACTION_DOWN,50,70,0);assertTrue(surface.dispatchTouchEvent(down));down.recycle();android.view.MotionEvent up=android.view.MotionEvent.obtain(now,now+20,android.view.MotionEvent.ACTION_UP,50,70,0);assertTrue(surface.dispatchTouchEvent(up));up.recycle();view.shutdown();
        });
        getInstrumentation().waitForIdleSync();android.graphics.Bitmap screenshot=getInstrumentation().getUiAutomation().takeScreenshot();if(screenshot!=null){try(java.io.FileOutputStream out=new java.io.FileOutputStream(new java.io.File(activity.getExternalFilesDir(null),"capture-component.png"))){screenshot.compress(android.graphics.Bitmap.CompressFormat.PNG,100,out);}screenshot.recycle();}
    }
    public void testFingerInputWorksWithoutAccessibilityAndCanBeDisabled() throws Throwable {
        assertFalse(PermissionGuide.enabled(activity));
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));
        android.content.SharedPreferences prefs=Store.prefs(activity);boolean hadFinger=prefs.contains("canvas_finger"),oldFinger=prefs.getBoolean("canvas_finger",true);int oldMap=prefs.getInt("canvas_button_0",0);
        prefs.edit().putString("token",token).remove("canvas_finger").putInt("canvas_button_0",0).commit();
        final CaptureOverlay[] overlayView=new CaptureOverlay[1];
        java.util.List<String> phases=java.util.Collections.synchronizedList(new java.util.ArrayList<>());AtomicReference<Throwable> failure=new AtomicReference<>();
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(6000);
            Thread reader=new Thread(()->{try(Socket client=server.accept()){client.setSoTimeout(6000);java.io.BufferedReader input=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));
                assertEquals(token,new org.json.JSONObject(input.readLine()).getString("token"));client.getOutputStream().write("{\"status\":\"ready\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();
                for(String line;(line=input.readLine())!=null;){org.json.JSONObject message=new org.json.JSONObject(line);String phase=message.getString("phase");if(!phase.equals("keep"))phases.add(phase);client.getOutputStream().write("{\"status\":\"ack\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();if(phase.equals("action")){assertEquals("right",message.getString("command"));break;}}
            }catch(Throwable ex){failure.set(ex);}});reader.start();
            runTestOnUiThread(()->{overlayView[0]=new CaptureOverlay(activity,()->{},android.view.WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY);((ViewGroup)activity.findViewById(android.R.id.content)).addView(overlayView[0],new android.widget.FrameLayout.LayoutParams(-1,-1));});
            getInstrumentation().waitForIdleSync();
            waitCanvasReady(overlayView[0]);
            runTestOnUiThread(()->{
                CaptureOverlay view=overlayView[0];View surface=find(view,"透明触摸输入画布");assertNotNull(find(view,"输入：手指与笔"));
                touch(surface,android.view.MotionEvent.ACTION_DOWN,50,70);touch(surface,android.view.MotionEvent.ACTION_UP,50,70);
                touch(surface,android.view.MotionEvent.ACTION_DOWN,500,700);touch(surface,android.view.MotionEvent.ACTION_UP,500,700);
                touch(surface,android.view.MotionEvent.ACTION_DOWN,100,120);touch(surface,android.view.MotionEvent.ACTION_MOVE,150,170);touch(surface,android.view.MotionEvent.ACTION_UP,150,170);
                find(view,"输入：手指与笔").performClick();assertFalse(prefs.getBoolean("canvas_finger",true));
                touch(surface,android.view.MotionEvent.ACTION_DOWN,100,120);touch(surface,android.view.MotionEvent.ACTION_UP,100,120);
                find(view,"映射按钮1，长按修改").performClick();
            });
            reader.join(7000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());
            assertEquals(1,java.util.Collections.frequency(phases,"down"));assertEquals(1,java.util.Collections.frequency(phases,"up"));assertTrue(phases.contains("move"));assertEquals("action",phases.get(phases.size()-1));
        }finally{
            runTestOnUiThread(()->{if(overlayView[0]!=null){overlayView[0].shutdown();((ViewGroup)overlayView[0].getParent()).removeView(overlayView[0]);}});
            android.content.SharedPreferences.Editor e=prefs.edit().remove("token").putInt("canvas_button_0",oldMap);if(hadFinger)e.putBoolean("canvas_finger",oldFinger);else e.remove("canvas_finger");e.commit();
        }
    }
    private void touch(View surface,int action,float x,float y){long now=android.os.SystemClock.uptimeMillis();android.view.MotionEvent e=android.view.MotionEvent.obtain(now,now,action,x,y,0);assertTrue(surface.dispatchTouchEvent(e));e.recycle();}
    public void testReportedDesktopDimensionsCalibrateFirstTap() throws Throwable {
        android.content.SharedPreferences prefs=Store.prefs(activity);int ow=ResolutionConfig.width(activity),oh=ResolutionConfig.height(activity),om=prefs.getInt("canvas_button_0",0);boolean os=ResolutionConfig.stretch(activity),of=prefs.getBoolean("canvas_finger",true);String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));prefs.edit().putString("token",token).putBoolean("canvas_finger",true).putInt("canvas_button_0",0).remove("projection_width").remove("projection_height").commit();
        final CaptureOverlay[] overlayView=new CaptureOverlay[1];AtomicReference<Throwable> failure=new AtomicReference<>();final boolean[] clicked={false};
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(6000);
            Thread reader=new Thread(()->{try(Socket client=server.accept()){client.setSoTimeout(6000);java.io.BufferedReader input=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));org.json.JSONObject auth=new org.json.JSONObject(input.readLine());assertEquals(token,auth.getString("token"));assertTrue(auth.getBoolean("autoDisplay"));assertFalse(auth.has("width"));client.getOutputStream().write("{\"status\":\"ready\",\"message\":\"TEST_CONNECTED\",\"displayWidth\":2400,\"displayHeight\":1350}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();
                for(String line;(line=input.readLine())!=null;){org.json.JSONObject msg=new org.json.JSONObject(line);String phase=msg.getString("phase");if(phase.equals("down")){clicked[0]=true;assertEquals(.5,msg.getDouble("x"),.01);assertEquals(.5,msg.getDouble("y"),.01);}client.getOutputStream().write("{\"status\":\"ack\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();if(phase.equals("action"))break;}
            }catch(Throwable ex){failure.set(ex);}});reader.start();
            runTestOnUiThread(()->{overlayView[0]=new CaptureOverlay(activity,()->{});((ViewGroup)activity.findViewById(android.R.id.content)).addView(overlayView[0],new android.widget.FrameLayout.LayoutParams(-1,-1));});getInstrumentation().waitForIdleSync();
            waitCanvasReady(overlayView[0]);runTestOnUiThread(()->{View surface=find(overlayView[0],"透明触摸输入画布");touch(surface,0,surface.getWidth()/2f,surface.getHeight()/2f);touch(surface,1,surface.getWidth()/2f,surface.getHeight()/2f);find(overlayView[0],"映射按钮1，长按修改").performClick();});reader.join(7000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());assertTrue("First tap must work without two-point calibration",clicked[0]);
        }finally{runTestOnUiThread(()->{if(overlayView[0]!=null){overlayView[0].shutdown();((ViewGroup)overlayView[0].getParent()).removeView(overlayView[0]);}});prefs.edit().remove("token").putInt("projection_width",ow).putInt("projection_height",oh).putBoolean("projection_stretch",os).putInt("canvas_button_0",om).putBoolean("canvas_finger",of).commit();}
    }
    public void testPauseClosesStrokeAllowsUnderlyingTouchAndResumesCalibration() throws Throwable {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));android.content.SharedPreferences prefs=Store.prefs(activity);
        boolean had=prefs.contains("canvas_finger"),old=prefs.getBoolean("canvas_finger",true);int oldMap=prefs.getInt("canvas_button_0",0);prefs.edit().putString("token",token).putBoolean("canvas_finger",true).putInt("canvas_button_0",0).commit();
        AtomicReference<Throwable> failure=new AtomicReference<>();java.util.concurrent.CountDownLatch downSeen=new java.util.concurrent.CountDownLatch(1),closed=new java.util.concurrent.CountDownLatch(1);
        final android.widget.FrameLayout[] host=new android.widget.FrameLayout[1];final CaptureOverlay[] view=new CaptureOverlay[1];final ResumeOverlay[] bubble=new ResumeOverlay[1];final int[] clicks={0};
        try(ServerSocket server=new ServerSocket(18767,2,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(6000);
            Thread reader=new Thread(()->{try{
                for(int session=0;session<2;session++){try(Socket client=server.accept()){client.setSoTimeout(6000);java.io.BufferedReader input=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));assertEquals(token,new org.json.JSONObject(input.readLine()).getString("token"));
                    client.getOutputStream().write("{\"status\":\"ready\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();boolean resumedDown=false;
                    for(String line;(line=input.readLine())!=null;){org.json.JSONObject msg=new org.json.JSONObject(line);String phase=msg.getString("phase");if(phase.equals("down")&&session==1)resumedDown=true;
                        client.getOutputStream().write("{\"status\":\"ack\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();
                        if(phase.equals("down")&&session==0)downSeen.countDown();
                        if(session==1&&phase.equals("action")){assertTrue("Calibration must survive detach/re-attach",resumedDown);assertEquals("right",msg.getString("command"));return;}}
                    if(session==0)closed.countDown();else throw new AssertionError("Resumed session ended before action");
                }catch(java.net.SocketException ex){if(session==0&&downSeen.getCount()==0)closed.countDown();else throw ex;}}
            }catch(Throwable ex){failure.set(ex);}});reader.start();
            runTestOnUiThread(()->{
                host[0]=new android.widget.FrameLayout(activity);((ViewGroup)activity.findViewById(android.R.id.content)).addView(host[0],new android.widget.FrameLayout.LayoutParams(-1,-1));
                android.widget.Button beneath=new android.widget.Button(activity);beneath.setText("底层按钮");beneath.setOnClickListener(v->clicks[0]++);host[0].addView(beneath,new android.widget.FrameLayout.LayoutParams(-1,100));
                view[0]=new CaptureOverlay(activity,()->{},android.view.WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,()->{
                    view[0].shutdown();host[0].removeView(view[0]);bubble[0]=new ResumeOverlay(activity,()->{host[0].removeView(bubble[0]);host[0].addView(view[0],new android.widget.FrameLayout.LayoutParams(-1,-1));},()->{},(dx,dy)->{});
                    int width=Math.round(224*activity.getResources().getDisplayMetrics().density);
                    host[0].addView(bubble[0],new android.widget.FrameLayout.LayoutParams(width,-2,android.view.Gravity.RIGHT));
                });host[0].addView(view[0],new android.widget.FrameLayout.LayoutParams(-1,-1));
            });getInstrumentation().waitForIdleSync();
            waitCanvasReady(view[0]);runTestOnUiThread(()->{View surface=find(view[0],"透明触摸输入画布");touch(surface,0,50,70);touch(surface,1,50,70);touch(surface,0,500,700);touch(surface,1,500,700);touch(surface,0,100,120);});
            assertTrue(downSeen.await(2,java.util.concurrent.TimeUnit.SECONDS));
            runTestOnUiThread(()->{find(view[0],"暂停接管并操作 spacedesk").performClick();assertNull(view[0].getParent());assertNotNull(bubble[0].getParent());});
            assertTrue("Pause must close the pressed stroke connection",closed.await(2,java.util.concurrent.TimeUnit.SECONDS));getInstrumentation().waitForIdleSync();
            runTestOnUiThread(()->{
                View resume=find(bubble[0],"开始 / 恢复接管"),exit=find(bubble[0],"退出");
                assertNotNull(resume);assertNotNull(exit);
                assertTrue(resume.getWidth()>0&&resume.getRight()<=exit.getLeft()&&exit.getRight()<=bubble[0].getWidth());
            });
            android.graphics.Bitmap paused=getInstrumentation().getUiAutomation().takeScreenshot();
            if(paused!=null){
                try(java.io.FileOutputStream out=new java.io.FileOutputStream(new java.io.File(activity.getExternalFilesDir(null),"pause-component.png"))){
                    paused.compress(android.graphics.Bitmap.CompressFormat.PNG,100,out);
                }finally{paused.recycle();}
            }
            runTestOnUiThread(()->{touch(host[0],0,100,40);touch(host[0],1,100,40);});getInstrumentation().waitForIdleSync();
            runTestOnUiThread(()->{assertEquals(1,clicks[0]);find(bubble[0],"开始 / 恢复接管").performClick();});getInstrumentation().waitForIdleSync();
            waitCanvasReady(view[0]);runTestOnUiThread(()->{View surface=find(view[0],"透明触摸输入画布");touch(surface,0,200,220);touch(surface,1,200,220);find(view[0],"映射按钮1，长按修改").performClick();});
            reader.join(7000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());
        }finally{runTestOnUiThread(()->{if(view[0]!=null)view[0].shutdown();if(host[0]!=null)((ViewGroup)host[0].getParent()).removeView(host[0]);});android.content.SharedPreferences.Editor e=prefs.edit().remove("token").putInt("canvas_button_0",oldMap);if(had)e.putBoolean("canvas_finger",old);else e.remove("canvas_finger");e.commit();}
    }
    public void testOrderedCanvasTcpProtocol() throws Exception {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));Store.prefs(activity).edit().putString("token",token).commit();
        java.util.List<String> received=java.util.Collections.synchronizedList(new java.util.ArrayList<>());AtomicReference<Throwable> failure=new AtomicReference<>();CaptureLink link=null;
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(6000);
            Thread reader=new Thread(()->{try(Socket client=server.accept()){client.setSoTimeout(3000);java.io.BufferedReader in=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));java.io.OutputStream out=client.getOutputStream();org.json.JSONObject auth=new org.json.JSONObject(in.readLine());assertEquals(token,auth.getString("token"));out.write("{\"status\":\"ready\"}\n".getBytes(StandardCharsets.UTF_8));out.flush();
                while(true){String line=in.readLine();if(line==null)break;org.json.JSONObject message=new org.json.JSONObject(line);String phase=message.getString("phase");if(!phase.equals("keep"))received.add(phase);out.write("{\"status\":\"ack\",\"message\":\"TEST_CANVAS_ACK\"}\n".getBytes(StandardCharsets.UTF_8));out.flush();if(phase.equals("action")){assertEquals("key:CTRL+SHIFT+Z",message.getString("command"));break;}}
            }catch(Throwable ex){failure.set(ex);}});reader.start();link=new CaptureLink(activity);waitLinkReady(link);link.send("down",.1,.2,"left");link.send("move",.2,.3,"left");link.send("move",.3,.4,"left");link.send("up",.3,.4,"left");link.action("key:CTRL+SHIFT+Z");reader.join(7000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());assertEquals("down",received.get(0));assertTrue(received.contains("move"));assertEquals("up",received.get(received.size()-2));assertEquals("action",received.get(received.size()-1));
        }finally{if(link!=null)link.close();Store.prefs(activity).edit().remove("token").commit();}
    }
    public void testHeartbeatDoesNotOverwriteInputFailure() throws Exception {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));Store.prefs(activity).edit().putString("token",token).commit();AtomicReference<Throwable> failure=new AtomicReference<>();CaptureLink link=null;
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(5000);
            Thread reader=new Thread(()->{try(Socket client=server.accept()){client.setSoTimeout(4000);java.io.BufferedReader in=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));assertEquals(token,new org.json.JSONObject(in.readLine()).getString("token"));client.getOutputStream().write("{\"status\":\"ready\"}\n".getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();int keeps=0;boolean action=false;
                while(true){org.json.JSONObject message=new org.json.JSONObject(in.readLine());String phase=message.getString("phase");if(phase.equals("action"))action=true;String reply=phase.equals("action")?"{\"status\":\"error\",\"message\":\"TEST_INPUT_REJECTED\"}\n":"{\"status\":\"ack\",\"message\":\"TEST_HEARTBEAT\"}\n";client.getOutputStream().write(reply.getBytes(StandardCharsets.UTF_8));client.getOutputStream().flush();if(action&&phase.equals("keep")&&++keeps==2)break;}
            }catch(Throwable ex){failure.set(ex);}});reader.start();link=new CaptureLink(activity);waitLinkReady(link);link.action("right");reader.join(6000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());assertTrue(CaptureLink.status.contains("TEST_INPUT_REJECTED"));assertFalse(CaptureLink.status.contains("TEST_HEARTBEAT"));
        }finally{if(link!=null)link.close();Store.prefs(activity).edit().remove("token").commit();}
    }
    public void testRealAndroidHttpAndObservationStatus() throws Exception {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));
        Store.prefs(activity).edit().putString("token",token).commit();
        AtomicReference<Throwable> failure=new AtomicReference<>();
        try(ServerSocket server=new ServerSocket(18765,1,java.net.InetAddress.getByName("127.0.0.1"))){
            server.setSoTimeout(6000);
            Thread responder=new Thread(()->{try(Socket client=server.accept()){
                client.setSoTimeout(3000);InputStream in=client.getInputStream();java.io.ByteArrayOutputStream header=new java.io.ByteArrayOutputStream();
                int a=-1,b=-1,c=-1;while(header.size()<4096){int d=in.read();if(d<0)throw new java.io.IOException();header.write(d);if(a==13&&b==10&&c==13&&d==10)break;a=b;b=c;c=d;}
                String h=header.toString("UTF-8");assertTrue(h.startsWith("POST /action HTTP/1.1"));
                int length=0;for(String line:h.split("\r\n"))if(line.toLowerCase(java.util.Locale.ROOT).startsWith("content-length:"))length=Integer.parseInt(line.substring(15).trim());
                byte[] body=new byte[length];int pos=0;while(pos<length){int n=in.read(body,pos,length-pos);if(n<0)throw new java.io.IOException();pos+=n;}
                org.json.JSONObject request=new org.json.JSONObject(new String(body,StandardCharsets.UTF_8));assertEquals(token,request.getString("token"));assertEquals("right",request.getString("command"));
                byte[] reply="{\"status\":\"observed\",\"message\":\"TEST_OBSERVED_NO_INPUT\"}".getBytes(StandardCharsets.UTF_8);
                client.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: "+reply.length+"\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));client.getOutputStream().write(reply);
            }catch(Throwable ex){failure.set(ex);}});responder.start();
            Bridge.send(activity,"right");responder.join(7000);assertFalse(responder.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());
            long limit=android.os.SystemClock.elapsedRealtime()+2000;while(!Store.connection.equals("TEST_OBSERVED_NO_INPUT")&&android.os.SystemClock.elapsedRealtime()<limit)Thread.sleep(40);
            assertEquals("TEST_OBSERVED_NO_INPUT",Store.connection);
        } finally {Store.prefs(activity).edit().remove("token").commit();}
    }
    public void testInputsBeforeAuthenticationAreNotReplayed() throws Exception {
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));Store.prefs(activity).edit().putString("token",token).commit();
        java.util.concurrent.CountDownLatch authSeen=new java.util.concurrent.CountDownLatch(1),permitReady=new java.util.concurrent.CountDownLatch(1);java.util.List<String> received=java.util.Collections.synchronizedList(new java.util.ArrayList<>());AtomicReference<Throwable> failure=new AtomicReference<>();CaptureLink link=null;
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){server.setSoTimeout(4000);
            Thread reader=new Thread(()->{try(Socket c=server.accept()){c.setSoTimeout(4000);java.io.BufferedReader in=new java.io.BufferedReader(new java.io.InputStreamReader(c.getInputStream(),StandardCharsets.UTF_8));assertEquals(token,new org.json.JSONObject(in.readLine()).getString("token"));authSeen.countDown();assertTrue(permitReady.await(2,java.util.concurrent.TimeUnit.SECONDS));c.getOutputStream().write("{\"status\":\"ready\"}\n".getBytes(StandardCharsets.UTF_8));c.getOutputStream().flush();
                while(true){org.json.JSONObject msg=new org.json.JSONObject(in.readLine());String phase=msg.getString("phase");if(!phase.equals("keep"))received.add(phase);c.getOutputStream().write("{\"status\":\"executed\",\"message\":\"TEST_ACCEPTED\"}\n".getBytes(StandardCharsets.UTF_8));c.getOutputStream().flush();if(phase.equals("action"))break;}
            }catch(Throwable e){failure.set(e);}});reader.start();link=new CaptureLink(activity);assertTrue(authSeen.await(2,java.util.concurrent.TimeUnit.SECONDS));
            assertFalse(link.send("down",.1,.2,"left"));assertFalse(link.send("up",.1,.2,"left"));assertFalse(link.action("double"));permitReady.countDown();waitLinkReady(link);
            assertTrue(link.send("down",.4,.5,"left"));assertTrue(link.send("up",.4,.5,"left"));assertTrue(link.action("right"));reader.join(5000);assertFalse(reader.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());assertEquals(java.util.Arrays.asList("down","up","action"),received);
        }finally{permitReady.countDown();if(link!=null)link.close();Store.prefs(activity).edit().remove("token").commit();}
    }
    public void testNegotiatedTapAndPositionedShortcutAfterMoveBurst() throws Throwable {
        android.content.SharedPreferences prefs=Store.prefs(activity);
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));
        prefs.edit().putString("token",token).putInt("projection_width",2400).putInt("projection_height",1350)
                .putBoolean("canvas_finger",true).putInt("canvas_button_0",0).commit();
        AtomicReference<Throwable> failure=new AtomicReference<>();
        final CaptureOverlay[] board=new CaptureOverlay[1];
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){
            server.setSoTimeout(5000);
            Thread peer=new Thread(()->{
                try(Socket client=server.accept()){
                    client.setSoTimeout(4000);
                    java.io.BufferedReader in=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));
                    org.json.JSONObject hello=new org.json.JSONObject(in.readLine());
                    assertTrue(hello.getBoolean("streamMoves"));assertEquals(token,hello.getString("token"));
                    java.io.OutputStream out=client.getOutputStream();
                    out.write("{\"status\":\"ready\",\"tap\":true,\"streamMoves\":true,\"control\":true}\n".getBytes(StandardCharsets.UTF_8));
                    boolean tapped=false,dragDown=false,dragUp=false;
                    for(String line;(line=in.readLine())!=null;){
                        org.json.JSONObject frame=new org.json.JSONObject(line);
                        String phase=frame.getString("phase");
                        if(phase.equals("move"))continue;
                        if(phase.equals("tap")){assertFalse(tapped);tapped=true;assertEquals(.5,frame.getDouble("x"),.02);}
                        if(phase.equals("down")){assertTrue(tapped);dragDown=true;}
                        if(phase.equals("up")){assertTrue(dragDown);dragUp=true;}
                        if(phase.equals("action")){
                            assertTrue(dragUp);assertEquals("right",frame.getString("command"));
                            assertTrue(frame.getDouble("x")>.5);
                        }
                        out.write("{\"status\":\"executed\",\"control\":true}\n".getBytes(StandardCharsets.UTF_8));
                        if(phase.equals("action"))return;
                    }
                    throw new AssertionError("Missing shortcut");
                }catch(Throwable ex){failure.set(ex);}
            });
            peer.start();
            runTestOnUiThread(()->{
                board[0]=new CaptureOverlay(activity,()->{});
                ((ViewGroup)activity.findViewById(android.R.id.content)).addView(board[0],new android.widget.FrameLayout.LayoutParams(-1,-1));
            });
            getInstrumentation().waitForIdleSync();waitCanvasReady(board[0]);
            runTestOnUiThread(()->{
                View canvas=find(board[0],"透明触摸输入画布");
                float x=canvas.getWidth()/2f,y=canvas.getHeight()/2f;
                touch(canvas,0,x,y);touch(canvas,1,x,y);
                touch(canvas,0,x,y);
                for(int shift=10;shift<=100;shift+=10)touch(canvas,android.view.MotionEvent.ACTION_MOVE,x+shift,y);
                touch(canvas,1,x+100,y);
                find(board[0],"映射按钮1，长按修改").performClick();
            });
            peer.join(5500);assertFalse(peer.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());
        }finally{
            runTestOnUiThread(()->{if(board[0]!=null)((ViewGroup)board[0].getParent()).removeView(board[0]);});
            prefs.edit().remove("token").remove("projection_width").remove("projection_height").remove("canvas_finger").remove("canvas_button_0").commit();
        }
    }
    public void testTwoFingerZoomDoesNotClickOnLift() throws Throwable {
        android.content.SharedPreferences prefs=Store.prefs(activity);
        String token=String.format(java.util.Locale.ROOT,"%08d",new java.security.SecureRandom().nextInt(100000000));
        prefs.edit().putString("token",token).putInt("projection_width",2400).putInt("projection_height",1350)
                .putBoolean("canvas_finger",true).commit();
        AtomicReference<Throwable> failure=new AtomicReference<>();
        java.util.concurrent.CountDownLatch spread=new java.util.concurrent.CountDownLatch(1),close=new java.util.concurrent.CountDownLatch(1);
        java.util.List<String> frames=java.util.Collections.synchronizedList(new java.util.ArrayList<>());
        final CaptureOverlay[] board=new CaptureOverlay[1];
        try(ServerSocket server=new ServerSocket(18767,1,java.net.InetAddress.getByName("127.0.0.1"))){
            server.setSoTimeout(5000);
            Thread peer=new Thread(()->{
                try(Socket client=server.accept()){
                    client.setSoTimeout(5000);
                    java.io.BufferedReader in=new java.io.BufferedReader(new java.io.InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8));
                    assertEquals(token,new org.json.JSONObject(in.readLine()).getString("token"));
                    java.io.OutputStream out=client.getOutputStream();
                    out.write("{\"status\":\"ready\",\"tap\":true,\"streamMoves\":true,\"control\":true}\n".getBytes(StandardCharsets.UTF_8));
                    for(String line;(line=in.readLine())!=null;){
                        org.json.JSONObject msg=new org.json.JSONObject(line);
                        String phase=msg.getString("phase");
                        if(phase.equals("move"))continue;
                        if(phase.equals("action")){
                            String command=msg.getString("command");
                            assertEquals(.5,msg.getDouble("x"),.02);
                            assertEquals(.5,msg.getDouble("y"),.02);
                            frames.add(command);
                            if(command.equals("wheel_up"))spread.countDown();
                            if(command.equals("wheel_down"))close.countDown();
                        }else if(!phase.equals("keep"))frames.add(phase);
                        out.write("{\"status\":\"executed\"}\n".getBytes(StandardCharsets.UTF_8));
                        if(phase.equals("tap"))return;
                    }
                }catch(Throwable ex){failure.set(ex);}
            });
            peer.start();
            runTestOnUiThread(()->{
                board[0]=new CaptureOverlay(activity,()->{});
                ((ViewGroup)activity.findViewById(android.R.id.content)).addView(board[0],new android.widget.FrameLayout.LayoutParams(-1,-1));
            });
            getInstrumentation().waitForIdleSync();waitCanvasReady(board[0]);
            final long t=android.os.SystemClock.uptimeMillis();
            runTestOnUiThread(()->{
                View canvas=find(board[0],"透明触摸输入画布");
                fingerEvent(canvas,t,t,0,40,1);
                fingerEvent(canvas,t,t+10,5|(1<<8),40,2);
                fingerEvent(canvas,t,t+50,2,75,2);
            });
            assertTrue("Spread should emit wheel_up",spread.await(2,java.util.concurrent.TimeUnit.SECONDS));
            runTestOnUiThread(()->{
                View canvas=find(board[0],"透明触摸输入画布");
                fingerEvent(canvas,t,t+110,2,27,2);
            });
            assertTrue("Pinch should emit wheel_down",close.await(2,java.util.concurrent.TimeUnit.SECONDS));
            runTestOnUiThread(()->{
                View canvas=find(board[0],"透明触摸输入画布");
                fingerEvent(canvas,t,t+120,6|(1<<8),27,2);
                fingerEvent(canvas,t,t+130,2,100,1);
                fingerEvent(canvas,t,t+140,1,100,1);
                fingerEvent(canvas,t+180,t+180,0,40,1);
                fingerEvent(canvas,t+180,t+195,1,40,1);
            });
            peer.join(5500);assertFalse(peer.isAlive());if(failure.get()!=null)throw new AssertionError(failure.get());
            assertEquals(java.util.Arrays.asList("wheel_up","wheel_down","tap"),frames);
        }finally{
            runTestOnUiThread(()->{if(board[0]!=null)((ViewGroup)board[0].getParent()).removeView(board[0]);});
            prefs.edit().remove("token").remove("projection_width").remove("projection_height").remove("canvas_finger").commit();
        }
    }
    private void fingerEvent(View view,long down,long time,int action,float offset,int count){
        android.view.MotionEvent.PointerProperties[] props=new android.view.MotionEvent.PointerProperties[count];
        android.view.MotionEvent.PointerCoords[] points=new android.view.MotionEvent.PointerCoords[count];
        for(int i=0;i<count;i++){
            props[i]=new android.view.MotionEvent.PointerProperties();
            props[i].id=i==0?3:7;
            props[i].toolType=android.view.MotionEvent.TOOL_TYPE_FINGER;
            points[i]=new android.view.MotionEvent.PointerCoords();
            points[i].x=view.getWidth()/2f+(i==0?-offset:offset);
            points[i].y=view.getHeight()/2f;
            points[i].pressure=1;
        }
        android.view.MotionEvent event=android.view.MotionEvent.obtain(down,time,action,count,props,points,
                0,0,1,1,0,0,android.view.InputDevice.SOURCE_TOUCHSCREEN,0);
        assertTrue(view.dispatchTouchEvent(event));
        event.recycle();
    }
    private void waitCanvasReady(CaptureOverlay view) throws Exception {long limit=android.os.SystemClock.elapsedRealtime()+2500;while(!view.inputReady()&&android.os.SystemClock.elapsedRealtime()<limit)Thread.sleep(10);assertTrue("Canvas must authenticate before accepting input",view.inputReady());}
    private void waitLinkReady(CaptureLink link) throws Exception {long limit=android.os.SystemClock.elapsedRealtime()+2500;while(!link.ready()&&android.os.SystemClock.elapsedRealtime()<limit)Thread.sleep(10);assertTrue("Link must authenticate before accepting input",link.ready());}
    private View find(View v,String text){if(text.contentEquals(v.getContentDescription()==null?"":v.getContentDescription()))return v;if(v instanceof TextView&&text.contentEquals(((TextView)v).getText()))return v;if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++){View result=find(g.getChildAt(i),text);if(result!=null)return result;}}return null;}
    private <T extends View> T first(View view,Class<T> type){if(type.isInstance(view))return type.cast(view);if(view instanceof ViewGroup){ViewGroup group=(ViewGroup)view;for(int i=0;i<group.getChildCount();i++){T result=first(group.getChildAt(i),type);if(result!=null)return result;}}return null;}
}
