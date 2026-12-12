package cn.field.penbridge;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.Toast;

/** User-started ordinary overlay. No accessibility or foreground-app inspection. */
public final class OverlayService extends Service {
    private static final String STOP="cn.field.penbridge.STOP_CANVAS";
    private static java.lang.ref.WeakReference<OverlayService> instance=new java.lang.ref.WeakReference<>(null);
    private final Handler handler=new Handler(Looper.getMainLooper());
    private WindowManager wm;
    private CaptureOverlay capture;
    private ResumeOverlay bubble;
    private WindowManager.LayoutParams bubbleParams;
    private boolean captureAdded;
    private boolean registered;
    private final BroadcastReceiver screenOff=new BroadcastReceiver(){
        @Override public void onReceive(Context c,Intent i){finishCapture();}
    };
    static boolean running(){return instance.get()!=null;}
    static void stop(Context c){c.stopService(new Intent(c,OverlayService.class));}
    /** Called by PairReceiver: an active canvas reconnects with the new code right away. */
    static void tokenChanged(){
        OverlayService service=instance.get();
        if(service!=null)service.handler.post(()->{if(service.capture!=null&&service.captureAdded)service.capture.reconnectSoon();});
    }
    static void begin(Activity activity){
        if(!Settings.canDrawOverlays(activity)){PermissionGuide.showCanvas(activity);return;}
        Intent viewer=activity.getPackageManager().getLaunchIntentForPackage("ph.spacedesk.beta");
        if(viewer==null){Toast.makeText(activity,"请先安装并连接 spacedesk Android 客户端",Toast.LENGTH_LONG).show();return;}
        try{
            // Foreground-service start originates from this visible Activity.
            activity.startForegroundService(new Intent(activity,OverlayService.class));
            activity.startActivity(viewer);
        }catch(RuntimeException ex){stop(activity);Store.log("无法启动接管："+ex.getClass().getSimpleName());Toast.makeText(activity,"启动失败，请检查悬浮窗权限并重试",Toast.LENGTH_LONG).show();}
    }
    @Override public void onCreate(){
        super.onCreate();wm=(WindowManager)getSystemService(WINDOW_SERVICE);
        if(Build.VERSION.SDK_INT>=33)registerReceiver(screenOff,new IntentFilter(Intent.ACTION_SCREEN_OFF),Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(screenOff,new IntentFilter(Intent.ACTION_SCREEN_OFF));
        registered=true;
    }
    @Override public int onStartCommand(Intent intent,int flags,int startId){
        if(intent==null||STOP.equals(intent.getAction())){finishCapture();return START_NOT_STICKY;}
        if(!Settings.canDrawOverlays(this)){finishCapture();return START_NOT_STICKY;}
        try{
            NotificationManager manager=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
            manager.createNotificationChannel(new NotificationChannel("canvas","透明画布接管",NotificationManager.IMPORTANCE_LOW));
            PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,OverlayService.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            Notification notification=new Notification.Builder(this,"canvas").setSmallIcon(cn.field.penbridge.R.drawable.ic_pen)
                .setContentTitle("标注助手 · 透明画布接管")
                .setContentText("先操作 spacedesk，再点浮钮开始；接管中可暂停")
                .setContentIntent(open).setOngoing(true).addAction(new Notification.Action.Builder(null,"停止接管",stop).build()).build();
            if(Build.VERSION.SDK_INT>=34)startForeground(41,notification,ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            else startForeground(41,notification);
        }catch(RuntimeException ex){Store.log("接管服务启动失败："+ex.getClass().getSimpleName());finishCapture();return START_NOT_STICKY;}
        instance=new java.lang.ref.WeakReference<>(this);
        handler.removeCallbacksAndMessages(null);removeCapture();PenService.stopLegacyInput();
        Store.prefs(this).edit().putBoolean("forward",false).putBoolean("overlay",false).apply();
        // Give the viewer time to appear. Never place the input layer over our own setup page.
        handler.postDelayed(()->{
            if(Store.activityVisible||!Settings.canDrawOverlays(this)||((PowerManager)getSystemService(POWER_SERVICE)).isInteractive()==false){finishCapture();return;}
            capture=new CaptureOverlay(this,this::finishCapture,WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,this::pauseCapture);
            // Let the user connect/configure the viewer before the full input layer appears.
            showBubble();
        },1000);
        return START_NOT_STICKY;
    }
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private void detachCapture(){if(capture!=null){capture.shutdown();if(captureAdded){try{wm.removeViewImmediate(capture);}catch(IllegalArgumentException ignored){}captureAdded=false;}}}
    private void removeBubble(){if(bubble!=null){try{wm.removeViewImmediate(bubble);}catch(IllegalArgumentException ignored){}bubble=null;}}
    private void showBubble(){
        if(bubble!=null)return;
        bubble=new ResumeOverlay(this,this::resumeCapture,this::finishCapture,(dx,dy)->{if(bubbleParams==null||bubble==null)return;bubbleParams.x+=(int)dx;bubbleParams.y+=(int)dy;clampBubble();try{wm.updateViewLayout(bubble,bubbleParams);}catch(RuntimeException ex){finishCapture();}});
        if(bubbleParams==null){bubbleParams=new WindowManager.LayoutParams(dp(224),WindowManager.LayoutParams.WRAP_CONTENT,WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,PixelFormat.TRANSLUCENT);bubbleParams.gravity=Gravity.TOP|Gravity.START;bubbleParams.x=getResources().getDisplayMetrics().widthPixels-dp(236);bubbleParams.y=dp(80);}
        clampBubble();
        try{wm.addView(bubble,bubbleParams);Store.log("画布已暂停：可操作 spacedesk，点浮钮开始或恢复接管");}
        catch(RuntimeException ex){Store.log("暂停浮钮无法显示："+ex.getClass().getSimpleName());finishCapture();}
    }
    private void clampBubble(){int width,height;if(Build.VERSION.SDK_INT>=30){android.graphics.Rect bounds=wm.getCurrentWindowMetrics().getBounds();width=bounds.width();height=bounds.height();}else{android.util.DisplayMetrics metrics=new android.util.DisplayMetrics();wm.getDefaultDisplay().getRealMetrics(metrics);width=metrics.widthPixels;height=metrics.heightPixels;}bubbleParams.x=Math.max(0,Math.min(Math.max(0,width-bubbleParams.width),bubbleParams.x));bubbleParams.y=Math.max(0,Math.min(Math.max(0,height-Math.max(dp(68),bubble==null?0:bubble.getHeight())-dp(48)),bubbleParams.y));}
    private void pauseCapture(){if(capture==null)return;detachCapture();showBubble();}
    private void resumeCapture(){
        if(capture==null||captureAdded)return;
        if(!Settings.canDrawOverlays(this)){finishCapture();return;}
        removeBubble();
        // Cover the whole physical screen like spacedesk does, so raw touch positions match its picture.
        WindowManager.LayoutParams params=new WindowManager.LayoutParams(-1,-1,WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                |WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN|WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,PixelFormat.TRANSLUCENT);
        params.gravity=Gravity.TOP|Gravity.START;
        if(Build.VERSION.SDK_INT>=30){
            params.layoutInDisplayCutoutMode=WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
            params.setFitInsetsTypes(0);
        }else if(Build.VERSION.SDK_INT>=28)params.layoutInDisplayCutoutMode=WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        try{wm.addView(capture,params);captureAdded=true;Store.log("画布接管已恢复；暂停时的校准与映射保留");}
        catch(RuntimeException ex){Store.log("恢复接管失败："+ex.getClass().getSimpleName());finishCapture();}
    }
    private void removeCapture(){detachCapture();capture=null;removeBubble();}
    @Override public void onConfigurationChanged(android.content.res.Configuration config){super.onConfigurationChanged(config);if(bubble!=null){clampBubble();try{wm.updateViewLayout(bubble,bubbleParams);}catch(RuntimeException ex){finishCapture();}}}
    private void finishCapture(){handler.removeCallbacksAndMessages(null);removeCapture();stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();}
    @Override public void onTaskRemoved(Intent rootIntent){finishCapture();super.onTaskRemoved(rootIntent);}
    @Override public void onDestroy(){handler.removeCallbacksAndMessages(null);removeCapture();if(registered)unregisterReceiver(screenOff);if(instance.get()==this)instance.clear();stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();}
    @Override public IBinder onBind(Intent intent){return null;}
}
