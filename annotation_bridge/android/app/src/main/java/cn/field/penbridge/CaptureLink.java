package cn.field.penbridge;

import android.content.Context;
import android.os.SystemClock;
import org.json.JSONObject;
import java.net.*;
import java.io.*;
import java.util.ArrayDeque;

/** Ordered channel. Inputs are never queued before authentication or replayed after reconnect. */
final class CaptureLink implements AutoCloseable {
    static volatile String status="未连接画布通道",compactStatus="未连接";
    private static final java.util.concurrent.atomic.AtomicInteger GENERATION=new java.util.concurrent.atomic.AtomicInteger();
    private final int generation=GENERATION.incrementAndGet();
    private String connected="连接画布通道…",lastResult="";
    private final ArrayDeque<JSONObject> queue=new ArrayDeque<>();
    private volatile boolean alive=true,ready,pressed,tapSupported;
    private volatile boolean streamMoves;
    private volatile int displayWidth,displayHeight;
    private String controlStatus="";
    private volatile Socket socket;
    private int sentEdges,confirmedEdges,errors;
    CaptureLink(Context context){String token=Store.prefs(context).getString("token","");int width=ResolutionConfig.width(context),height=ResolutionConfig.height(context);publish();new Thread(()->run(token,width,height),"pen-canvas").start();}
    boolean ready(){return alive&&ready;}
    boolean supportsTap(){return ready()&&tapSupported;}
    int displayWidth(){return displayWidth;}
    int displayHeight(){return displayHeight;}
    private synchronized void publish(){
        if(generation!=GENERATION.get())return;
        status=connected+controlStatus+"\n发送 "+sentEdges+" / 接受 "+confirmedEdges+" / 错误 "+errors+
                (lastResult.isEmpty()?"":"\n"+lastResult);
        if(!ready)compactStatus=errors>0?"连接异常，展开查看":"正在连接";
        else if(controlStatus.contains("仅观察"))compactStatus="仅观察";
        else compactStatus="画布已连接";
    }
    synchronized void localFeedback(String message){lastResult=message;publish();}
    private synchronized boolean canQueue(){if(!ready()){if(alive){lastResult="通道尚未就绪，请等连接成功后重新落笔";publish();}return false;}return true;}
    synchronized boolean send(String phase,double x,double y,String button){
        if(!canQueue())return false;
        try{
            if(phase.equals("down"))pressed=true;else if(phase.equals("up")||phase.equals("release"))pressed=false;
            JSONObject obj=new JSONObject().put("phase",phase).put("x",x).put("y",y).put("button",button).put("queued",SystemClock.elapsedRealtime());
            if(phase.equals("move")&&!queue.isEmpty()&&queue.peekLast().optString("phase").equals("move"))queue.removeLast();
            if(queue.size()>=128){fail("通道拥堵，已停止；请重连");return false;}
            queue.addLast(obj);notifyAll();return true;
        }catch(Exception ex){fail("输入异常，已停止");return false;}
    }
    synchronized boolean zoom(int direction,double x,double y){
        if(!ready())return false;
        for(JSONObject pending:queue)if(pending.optBoolean("zoom"))return false;
        if(queue.size()>=12)return false;
        try{
            JSONObject event=new JSONObject().put("phase","action")
                .put("command",direction>0?"wheel_up":"wheel_down")
                .put("x",x).put("y",y).put("queued",SystemClock.elapsedRealtime()).put("zoom",true);
            queue.addLast(event);
            notifyAll();
            return true;
        }catch(org.json.JSONException badCoordinate){return false;}
    }
    synchronized void discardQueuedZoom(){
        java.util.Iterator<JSONObject> events=queue.iterator();
        while(events.hasNext())if(events.next().optBoolean("zoom"))events.remove();
    }
    synchronized boolean action(String command){return action(command,null,null);}
    synchronized boolean action(String command,Double x,Double y){
        if(!canQueue())return false;
        try{if(queue.size()>=128){fail("通道拥堵，已停止；请重连");return false;}JSONObject event=new JSONObject().put("phase","action").put("command",command).put("queued",SystemClock.elapsedRealtime());
            if(x!=null&&y!=null)event.put("x",x).put("y",y);
            queue.addLast(event);notifyAll();return true;}catch(Exception ex){fail("输入异常，已停止");return false;}
    }
    private synchronized void fail(String message){connected=message;controlStatus="";ready=false;errors++;publish();close();}
    private void run(String token,int width,int height){
        if(!token.matches("[0-9]{8}")){fail("请先在软件填写连接码");return;}
        try(Socket s=new Socket()){
            socket=s;if(!alive)return;s.connect(new InetSocketAddress("127.0.0.1",18767),2200);s.setSoTimeout(2500);s.setTcpNoDelay(true);
            InputStream in=new BufferedInputStream(s.getInputStream());OutputStream out=s.getOutputStream();
            JSONObject auth=new JSONObject().put("token",token).put("streamMoves",true).put("autoDisplay",true);if(ResolutionConfig.valid(width,height))auth.put("width",width).put("height",height);
            write(out,auth);JSONObject first=read(in);if(!first.optString("status").equals("ready")){fail(first.optString("message","画布未获授权，请检查连接码"));return;}
            synchronized(this){if(!alive)return;connected=first.optString("message","通道已连接 · 等待操作");lastResult="";tapSupported=first.optBoolean("tap");streamMoves=first.optBoolean("streamMoves");updateControl(first);displayWidth=first.optInt("displayWidth");displayHeight=first.optInt("displayHeight");ready=true;publish();}
            while(alive){JSONObject next;synchronized(this){if(queue.isEmpty())wait(180);if(!alive)break;next=queue.pollFirst();}
                if(next==null)next=new JSONObject().put("phase","keep").put("pressed",pressed);
                String phase=next.optString("phase");long age=SystemClock.elapsedRealtime()-next.optLong("queued");
                boolean zoom=next.optBoolean("zoom");
                if((phase.equals("move")&&age>300)||(zoom&&age>200))continue;
                next.remove("zoom");
                if((phase.equals("down")||phase.equals("tap")||phase.equals("action"))&&age>500){
                    fail("输入等待过久，已断开画布；请点重连");
                    return;
                }
                boolean edge=phase.equals("down")||phase.equals("up")||phase.equals("tap")||phase.equals("action");
                next.remove("queued");write(out,next);if(streamMoves&&phase.equals("move"))continue;synchronized(this){if(edge)sentEdges++;}JSONObject reply=read(in);String response=reply.optString("status");
                synchronized(this){updateControl(reply);if(edge&&response.equals("executed"))confirmedEdges++;if(response.equals("error")||response.equals("denied"))errors++;
                    if((edge&&!response.equals("ignored"))||response.equals("error")||response.equals("denied")){lastResult=reply.optString("message","电脑已收到事件");publish();if(!phase.equals("up"))Store.log(lastResult);}else publish();}
            }
        }catch(Exception ex){if(alive)fail(ex instanceof ConnectException?"画布端口未连接，请在 VT 工具箱点「连接已安装平板」":"画布通道已断开，请检查 USB 后点重连");}finally{synchronized(this){ready=false;alive=false;socket=null;queue.clear();}}
    }

    static void testConnection(Context context){
        String token=Store.prefs(context).getString("token","").trim();
        if(!token.matches("[0-9]{8}")){Store.connection="请先填写 8 位配对码";return;}
        Store.connection="正在测试画布连接…";
        new Thread(()->{
            try(Socket socket=new Socket()){
                socket.connect(new InetSocketAddress("127.0.0.1",18767),2200);
                socket.setSoTimeout(2500);
                OutputStream out=socket.getOutputStream();
                write(out,new JSONObject().put("token",token).put("autoDisplay",true).put("probe",true));
                JSONObject result=read(new BufferedInputStream(socket.getInputStream()));
                Store.connection=result.optString("message","电脑返回未知响应")
                    +(result.optString("status").equals("ready")&&!result.optBoolean("control")?" · 电脑仅观察":"");
            }catch(IOException ex){
                Store.connection="画布连接失败。请在 VT 工具箱点「连接已安装平板」并检查 USB 授权";
            }catch(Exception ex){
                Store.connection="画布响应异常，请查看 VT 工具箱的连接诊断";
            }
            Store.log(Store.connection);
        },"pen-canvas-test").start();
    }
    private void updateControl(JSONObject reply){
        if(reply.has("control"))controlStatus=reply.optBoolean("control")?" · 控制开启":" · 仅观察";
    }
    private static void write(OutputStream out,JSONObject obj)throws IOException{out.write((obj.toString()+"\n").getBytes("UTF-8"));out.flush();}
    private static JSONObject read(InputStream in)throws Exception{ByteArrayOutputStream b=new ByteArrayOutputStream();int c;while((c=in.read())!=-1&&c!='\n'){if(b.size()>=2048)throw new IOException("large response");b.write(c);}if(c==-1)throw new EOFException();return new JSONObject(b.toString("UTF-8"));}
    @Override public synchronized void close(){ready=false;alive=false;pressed=false;queue.clear();notifyAll();try{if(socket!=null)socket.close();}catch(IOException ignored){}}
}
