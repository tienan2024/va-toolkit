package cn.field.penbridge;

import android.content.Context;
import android.os.SystemClock;
import org.json.JSONObject;
import java.net.HttpURLConnection;
import java.net.URL;
import java.io.InputStream;
import java.io.ByteArrayOutputStream;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.RejectedExecutionException;

final class Bridge {
    private static final ThreadPoolExecutor WORK = new ThreadPoolExecutor(1,1,0,TimeUnit.SECONDS,new ArrayBlockingQueue<>(2));
    static void send(Context c, String command) {
        final String token = Store.prefs(c).getString("token", "").trim();
        if (!token.matches("[0-9]{8}")) { Store.connection="先填写电脑显示的 8 位连接码"; Store.log(Store.connection); return; }
        final long queued = SystemClock.elapsedRealtime();
        try { WORK.execute(() -> {
            if (SystemClock.elapsedRealtime()-queued > 500) { Store.log("已丢弃过期操作，请重试"); return; }
            HttpURLConnection conn = null;
            try {
                conn=(HttpURLConnection)new URL("http://127.0.0.1:18765/action").openConnection(java.net.Proxy.NO_PROXY);
                conn.setConnectTimeout(900); conn.setReadTimeout(1200);
                conn.setRequestMethod("POST"); conn.setDoOutput(true); conn.setInstanceFollowRedirects(false);
                conn.setRequestProperty("Content-Type","application/json; charset=utf-8");
                byte[] data=new JSONObject().put("token",token).put("command",command).toString().getBytes("UTF-8");
                conn.setFixedLengthStreamingMode(data.length);
                try(java.io.OutputStream out=conn.getOutputStream()){ out.write(data); }
                int code=conn.getResponseCode();
                InputStream source=code>=400?conn.getErrorStream():conn.getInputStream();
                if(source==null) throw new java.io.IOException("empty response");
                String response;
                try(InputStream in=source; ByteArrayOutputStream b=new ByteArrayOutputStream()) {
                    byte[] buf=new byte[512]; int n;
                    while((n=in.read(buf))!=-1){ if(b.size()+n>4096) throw new java.io.IOException("large response"); b.write(buf,0,n); }
                    response=b.toString("UTF-8");
                }
                JSONObject result=new JSONObject(response);
                Store.connection=result.optString("message","电脑返回未知响应");
                Store.log(command+" → "+result.optString("status","unknown")+" / "+Store.connection);
            } catch(Exception ex) {
                Store.connection=ex instanceof java.net.ConnectException?"无法连接电脑：查看接收器底部 USB 状态，确认调试已授权且转发已建立":ex instanceof java.net.SocketTimeoutException?"连接电脑超时：检查 USB 线与接收器状态":"通信失败：查看检测记录及电脑接收器 USB 状态";
                Store.log("发送失败（"+ex.getClass().getSimpleName()+"），未重试");
            } finally { if(conn!=null) conn.disconnect(); }
        }); } catch(RejectedExecutionException ex) { Store.log("操作过快：本次已丢弃"); }
    }
}
