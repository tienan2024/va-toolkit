package cn.field.penbridge;

import android.accessibilityservice.AccessibilityService;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class PenService extends AccessibilityService {
    private static java.lang.ref.WeakReference<PenService> instance=new java.lang.ref.WeakReference<>(null);
    private WindowManager wm;
    private LinearLayout panel;
    private WindowManager.LayoutParams layout;
    private CaptureOverlay capture;
    private int captureGeneration;
    private String foregroundPackage="";
    private final android.os.Handler captureHandler=new android.os.Handler(android.os.Looper.getMainLooper());
    static boolean isConnected(){return instance.get()!=null;}
    static void stopLegacyInput(){PenService s=instance.get();if(s!=null){s.stopCapture();s.removePanel();}}
    static void updateOverlay(){PenService service=instance.get();if(service!=null)service.syncOverlay();}
    static void beginCapture(){PenService service=instance.get();if(service!=null)service.scheduleCapture();}
    private void scheduleCapture(){
        stopCapture();final int generation=++captureGeneration;
        android.widget.Toast.makeText(this,"5 秒内切到 spacedesk；接管后点“退出接管”返回",android.widget.Toast.LENGTH_LONG).show();
        captureHandler.postDelayed(()->{if(generation!=captureGeneration)return;if(!foregroundPackage.equals("ph.spacedesk.beta")){android.widget.Toast.makeText(this,"未检测到 spacedesk 前台，请切到 spacedesk 后重新启动",android.widget.Toast.LENGTH_LONG).show();return;}
            Store.prefs(this).edit().putBoolean("forward",false).putBoolean("overlay",false).apply();removePanel();capture=new CaptureOverlay(this,this::stopCapture);
            WindowManager.LayoutParams p=new WindowManager.LayoutParams(-1,-1,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,PixelFormat.TRANSLUCENT);
            p.gravity=Gravity.TOP|Gravity.START;try{wm.addView(capture,p);}catch(RuntimeException ex){capture.shutdown();capture=null;Store.log("画布覆盖层启动失败："+ex.getClass().getSimpleName());}
        },5000);
    }
    private void stopCapture(){captureGeneration++;if(capture!=null){capture.shutdown();try{wm.removeView(capture);}catch(IllegalArgumentException ignored){}capture=null;}}
    @Override protected void onServiceConnected(){instance=new java.lang.ref.WeakReference<>(this);wm=(WindowManager)getSystemService(WINDOW_SERVICE);Store.log("辅助服务已连接；是否支持笔手势仍需实测");syncOverlay();}
    @Override public void onAccessibilityEvent(AccessibilityEvent event){
        if(event.getEventType()!=AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED||event.getPackageName()==null)return;
        String pkg=event.getPackageName().toString();if(pkg.equals(getPackageName())&&capture!=null&&!"cn.field.penbridge.MainActivity".contentEquals(event.getClassName()==null?"":event.getClassName()))return;
        foregroundPackage=pkg;if(capture!=null&&!pkg.equals("ph.spacedesk.beta"))stopCapture();
    }
    @Override public void onInterrupt(){stopCapture();Store.log("辅助服务被中断");Store.prefs(this).edit().putBoolean("forward",false).apply();}
    @Override protected boolean onKeyEvent(KeyEvent event){Store.key(this,event,true);return false;}
    @Override public void onDestroy(){stopCapture();captureHandler.removeCallbacksAndMessages(null);removePanel();if(instance.get()==this)instance.clear();Store.prefs(this).edit().putBoolean("forward",false).apply();Store.log("辅助服务已断开，手势转发已暂停");super.onDestroy();}
    private int dp(int n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    private void removePanel(){if(panel!=null){try{wm.removeView(panel);}catch(IllegalArgumentException ignored){}panel=null;}}
    private void syncOverlay(){
        if(capture!=null){removePanel();return;}
        if(!Store.prefs(this).getBoolean("overlay",false)){removePanel();return;}
        if(panel!=null)return;
        panel=new LinearLayout(this);panel.setOrientation(LinearLayout.VERTICAL);panel.setPadding(dp(7),dp(4),dp(7),dp(7));
        GradientDrawable bg=new GradientDrawable();bg.setColor(0xff1C2540);bg.setCornerRadius(dp(19));panel.setBackground(bg);panel.setElevation(dp(8));
        layout=new WindowManager.LayoutParams(dp(88),-2,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,PixelFormat.TRANSLUCENT);
        layout.gravity=Gravity.TOP|Gravity.START;layout.x=dp(8);layout.y=dp(160);
        TextView drag=new TextView(this){@Override public boolean performClick(){super.performClick();return true;}};drag.setText("•••");drag.setContentDescription("拖动悬浮工具条");drag.setTextColor(0xffA9B1C7);drag.setTextSize(18);drag.setGravity(Gravity.CENTER);panel.addView(drag,new LinearLayout.LayoutParams(-1,dp(32)));
        drag.setOnTouchListener(new View.OnTouchListener(){float startX,startY;int x,y;public boolean onTouch(View v,MotionEvent e){
            if(e.getActionMasked()==MotionEvent.ACTION_DOWN){startX=e.getRawX();startY=e.getRawY();x=layout.x;y=layout.y;return true;}
            if(e.getActionMasked()==MotionEvent.ACTION_MOVE){android.util.DisplayMetrics m=getResources().getDisplayMetrics();layout.x=Math.max(0,Math.min(m.widthPixels-panel.getWidth(),x+(int)(e.getRawX()-startX)));layout.y=Math.max(0,Math.min(m.heightPixels-panel.getHeight()-dp(28),y+(int)(e.getRawY()-startY)));wm.updateViewLayout(panel,layout);return true;}if(e.getActionMasked()==MotionEvent.ACTION_UP)v.performClick();return true;}});
        add("右键",()->Bridge.send(this,"right"));add("滚轮 ↑",()->Bridge.send(this,"wheel_up"));add("滚轮 ↓",()->Bridge.send(this,"wheel_down"));
        add("收起",()->{Store.prefs(this).edit().putBoolean("overlay",false).apply();removePanel();});
        try{wm.addView(panel,layout);}catch(RuntimeException ex){panel=null;Store.prefs(this).edit().putBoolean("overlay",false).apply();Store.log("浮窗无法显示："+ex.getClass().getSimpleName());}
    }
    private void add(String name,Runnable task){Button b=new Button(this);b.setText(name);b.setTextSize(13);b.setAllCaps(false);b.setTextColor(Color.WHITE);b.setPadding(0,0,0,0);b.setStateListAnimator(null);GradientDrawable bg=new GradientDrawable();bg.setColor(name.equals("右键")?0xff5965E9:0xff2B3552);bg.setCornerRadius(dp(12));b.setBackground(new android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x30FFFFFF),bg,null));b.setOnClickListener(v->task.run());LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,dp(48));lp.topMargin=dp(6);panel.addView(b,lp);}
}
