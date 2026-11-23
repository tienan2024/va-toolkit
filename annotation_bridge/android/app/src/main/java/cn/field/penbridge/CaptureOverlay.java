package cn.field.penbridge;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.view.*;
import android.widget.*;

final class CaptureOverlay extends FrameLayout {
    static final String[] TITLES={"右键","双击","滚轮 ↑","滚轮 ↓","Ctrl+Z","Ctrl+Y","Esc","Enter","Delete","空格","左键拖动","右键拖动","中键拖动","自定义快捷键"};
    static final String[] ACTIONS={"right","double","wheel_up","wheel_down","key_ctrl_z","key_ctrl_y","key_escape","key_enter","key_delete","key_space","mode_left","mode_right","mode_middle"};
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final CanvasTransform transform=new CanvasTransform();
    private final Surface surface;
    private final TextView status,hint;
    private final Button mode,finger;
    private final ScrollView tools;
    private CaptureLink link;
    private AlertDialog mappingDialog;
    private String mouseButton="left";
    private int active=-1,calibration=1;
    private float cornerX,cornerY,lastX,lastY,startX,startY;
    private boolean dragStarted,hasTarget,activeFinger,gestureConsumed;
    private int pinchFirst=-1,pinchSecond=-1;
    private long pointerDownAt;
    private final PinchScroll pinch=new PinchScroll();
    private final Runnable startHeldStroke=this::beginStroke;
    private final int touchSlop;
    private boolean fingers,attached,minimized;
    private int resolvedWidth,resolvedHeight;
    private final int windowType;
    private final Runnable refresh=new Runnable(){public void run(){refreshTransform();status.setText(minimized?CaptureLink.compactStatus:CaptureLink.status);if(attached)handler.postDelayed(this,150);}};

    CaptureOverlay(Context c,Runnable exit){
        this(c,exit,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY);
    }
    CaptureOverlay(Context c,Runnable exit,int type){
        this(c,exit,type,null);
    }
    CaptureOverlay(Context c,Runnable exit,int type,Runnable pause){
        super(c);setBackgroundColor(Color.TRANSPARENT);setMotionEventSplittingEnabled(true);
        windowType=type;touchSlop=ViewConfiguration.get(c).getScaledTouchSlop();fingers=Store.prefs(c).getBoolean("canvas_finger",true);
        surface=new Surface(c);addView(surface,new LayoutParams(-1,-1));
        hint=new TextView(c);hint.setTextColor(Color.WHITE);hint.setTextSize(15);hint.setGravity(Gravity.CENTER);hint.setPadding(dp(12),dp(10),dp(12),dp(10));hint.setBackground(bg(0xdd1c2540,12));
        LayoutParams hp=new LayoutParams(-2,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL);hp.topMargin=dp(8);hp.leftMargin=dp(12);hp.rightMargin=dp(138);addView(hint,hp);
        LinearLayout dock=new LinearLayout(c);
        dock.setOrientation(LinearLayout.VERTICAL);
        dock.setPadding(dp(8),dp(6),dp(8),dp(8));
        dock.setBackground(bg(0xf2232926,14));
        LayoutParams dockParams=new LayoutParams(dp(164),-2,Gravity.TOP|Gravity.RIGHT);
        dockParams.topMargin=dp(8);
        dockParams.rightMargin=dp(10);
        addView(dock,dockParams);
        dock.addOnLayoutChangeListener((view,left,top,right,bottom,oldLeft,oldTop,oldRight,oldBottom)->{
            view.setTranslationX(Math.max(-left,Math.min(getWidth()-right,view.getTranslationX())));
            view.setTranslationY(Math.max(-top,Math.min(getHeight()-bottom,view.getTranslationY())));
        });

        LinearLayout heading=new LinearLayout(c);
        dock.addView(heading);
        TextView grip=new TextView(c){@Override public boolean performClick(){super.performClick();return true;}};
        grip.setText("拖动");
        grip.setTextColor(0xffe9eee7);
        grip.setGravity(Gravity.CENTER);
        grip.setContentDescription("拖动标注工具条");
        heading.addView(grip,new LinearLayout.LayoutParams(0,dp(48),1));
        grip.setOnTouchListener(new OnTouchListener(){
            float x,y,tx,ty;
            public boolean onTouch(View view,MotionEvent event){
                switch(event.getActionMasked()){
                    case MotionEvent.ACTION_DOWN:x=event.getRawX();y=event.getRawY();tx=dock.getTranslationX();ty=dock.getTranslationY();return true;
                    case MotionEvent.ACTION_MOVE:
                        dock.setTranslationX(Math.max(-dock.getLeft(),Math.min(getWidth()-dock.getRight(),tx+event.getRawX()-x)));
                        dock.setTranslationY(Math.max(-dock.getTop(),Math.min(getHeight()-dock.getBottom(),ty+event.getRawY()-y)));
                        return true;
                    case MotionEvent.ACTION_UP:view.performClick();return true;
                    default:return true;
                }
            }
        });
        LinearLayout bar=new LinearLayout(c);
        bar.setOrientation(LinearLayout.VERTICAL);
        status=new TextView(c);
        Button collapse=makeButton("收起",()->{});
        heading.addView(collapse,new LinearLayout.LayoutParams(0,dp(48),1));
        collapse.setOnClickListener(v->{
            boolean open=bar.getVisibility()!=VISIBLE;
            minimized=!open;
            bar.setVisibility(open?VISIBLE:GONE);
            status.setText(open?CaptureLink.status:CaptureLink.compactStatus);
            status.setMaxLines(open?4:1);
            collapse.setText(open?"收起":"展开");
            dock.post(()->dock.setTranslationY(Math.min(dock.getTranslationY(),Math.max(0,getHeight()-dock.getBottom()))));
        });

        status.setTextColor(0xffe0ecd8);status.setMaxLines(4);status.setEllipsize(android.text.TextUtils.TruncateAt.END);
        status.setTextSize(13);
        status.setPadding(dp(5),dp(5),dp(5),dp(5));
        dock.addView(status);
        tools=new ScrollView(c);
        tools.setFillViewport(false);
        bar.addView(tools,new LinearLayout.LayoutParams(-1,dp(224)));
        LinearLayout commands=new LinearLayout(c);
        commands.setOrientation(LinearLayout.VERTICAL);
        tools.addView(commands);
        dock.addView(bar);
        mode=addButton(commands,"当前：左键",()->{release();mouseButton=mouseButton.equals("left")?"right":mouseButton.equals("right")?"middle":"left";updateMode();});
        LinearLayout buttonRow=null;
        for(int i=0;i<6;i++){final int slot=i;
            if(i%2==0){buttonRow=new LinearLayout(c);commands.addView(buttonRow);}
            Button b=makeButton("",()->performSlot(slot));
            LinearLayout.LayoutParams slotParams=new LinearLayout.LayoutParams(0,dp(48),1);
            slotParams.setMargins(dp(2),dp(4),dp(2),0);
            buttonRow.addView(b,slotParams);b.setText(ButtonMaps.name(c,slot));b.setContentDescription("映射按钮"+(slot+1)+"，长按修改");b.setOnLongClickListener(v->{release();AlertDialog dialog=new AlertDialog.Builder(getContext()).setTitle("按钮 "+(slot+1)+" 映射").setItems(TITLES,(d,which)->{if(which==ButtonMaps.CUSTOM&&!ButtonMaps.valid(Store.prefs(getContext()).getString("canvas_key_"+slot,""))){Toast.makeText(getContext(),"请先在主界面“自定义工具条按键”中填写快捷键",Toast.LENGTH_LONG).show();return;}Store.prefs(getContext()).edit().putInt("canvas_button_"+slot,which).apply();b.setText(ButtonMaps.name(getContext(),slot));}).setNegativeButton("取消",null).create();mappingDialog=dialog;dialog.getWindow().setType(windowType);dialog.show();return true;});}
        finger=addButton(commands,fingers?"输入：手指与笔":"输入：仅手写笔",this::toggleFinger);
        addButton(commands,"重连并读取画面",this::reconnect);
        LinearLayout controls=new LinearLayout(c);
        dock.addView(controls);
        if(pause!=null){
            Button stop=makeButton("暂停",()->{release();pause.run();});
            stop.setContentDescription("暂停接管并操作 spacedesk");
            controls.addView(stop,new LinearLayout.LayoutParams(0,dp(48),1));
        }
        Button close=makeButton("退出",()->{release();exit.run();});
        close.setContentDescription("立即退出透明画布接管");
        LinearLayout.LayoutParams exitParams=new LinearLayout.LayoutParams(0,dp(48),1);
        exitParams.leftMargin=dp(5);
        controls.addView(close,exitParams);
        updateHint();
    }
    private void performSlot(int slot){
        release();
        String command=ButtonMaps.command(getContext(),slot);
        if(command.startsWith("mode_")){mouseButton=command.substring(5);updateMode();return;}
        if(link==null)return;
        if(hasTarget&&transform.ready&&(command.equals("right")||command.equals("double")||command.startsWith("wheel_")))
            link.action(command,transform.x(lastX),transform.y(lastY));
        else link.action(command);
    }
    private void toggleFinger(){release();fingers=!fingers;Store.prefs(getContext()).edit().putBoolean("canvas_finger",fingers).apply();finger.setText(fingers?"输入：手指与笔":"输入：仅手写笔");}
    private void updateMode(){mode.setText("当前："+(mouseButton.equals("left")?"左键":mouseButton.equals("right")?"右键":"中键"));}
    private void updateHint(){hint.setText(link==null||!link.ready()?"等待电脑画面信息，连接状态见工具条":calibration==1?"校准 1/2：点 Windows 画面的左上角":calibration==2?"校准 2/2：点 Windows 画面的右下角":"");hint.setVisibility(calibration==0?GONE:VISIBLE);surface.invalidate();}
    private void release(){
        handler.removeCallbacks(startHeldStroke);
        if(dragStarted&&link!=null)link.send("release",0,0,mouseButton);
        active=-1;dragStarted=false;
        stopPinch(true);
    }
    private void stopPinch(boolean cancelled){
        if(cancelled&&pinchFirst!=-1&&link!=null)link.discardQueuedZoom();
        pinchFirst=pinchSecond=-1;
    }
    private void beginStroke(){
        if(active<0||dragStarted||link==null)return;
        dragStarted=link.send("down",transform.x(startX),transform.y(startY),mouseButton);
        if(!dragStarted)active=-1;
    }
    boolean inputReady(){return link!=null&&link.ready();}
    void shutdown(){release();if(link!=null)link.close();if(mappingDialog!=null)mappingDialog.dismiss();mappingDialog=null;attached=false;handler.removeCallbacks(refresh);}
    private void reconnect(){
        release();hasTarget=false;
        if(link!=null)link.close();
        link=new CaptureLink(getContext());
        resolvedWidth=resolvedHeight=0;
        transform.ready=false;
        calibration=1;
        updateHint();
    }
    private void refreshTransform(){
        if(link==null||!link.ready()){
            if(transform.ready){release();hasTarget=false;transform.ready=false;calibration=1;updateHint();}
            return;
        }
        int width=link.displayWidth(),height=link.displayHeight();
        if(!ResolutionConfig.valid(width,height)){
            width=ResolutionConfig.width(getContext());
            height=ResolutionConfig.height(getContext());
        }
        if(width==resolvedWidth&&height==resolvedHeight&&transform.ready)return;
        if(ResolutionConfig.valid(width,height)&&transform.automatic(surface.getWidth(),surface.getHeight(),width,height,ResolutionConfig.stretch(getContext()))){
            release();hasTarget=false;
            resolvedWidth=width;resolvedHeight=height;
            calibration=0;
        }
        updateHint();
    }
    @Override protected void onAttachedToWindow(){super.onAttachedToWindow();attached=true;reconnect();handler.post(refresh);}
    @Override protected void onDetachedFromWindow(){shutdown();super.onDetachedFromWindow();}
    @Override protected void onSizeChanged(int w,int h,int oldw,int oldh){super.onSizeChanged(w,h,oldw,oldh);tools.getLayoutParams().height=Math.max(dp(48),Math.min(dp(224),h-dp(190)));tools.requestLayout();release();hasTarget=false;transform.ready=false;calibration=1;handler.post(this::refreshTransform);}
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable bg(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
    private Button makeButton(String name,Runnable action){
        Button button=new Button(getContext());
        button.setText(name);button.setTextColor(0xffeef3eb);button.setTextSize(13);button.setAllCaps(false);
        button.setStateListAnimator(null);button.setMinHeight(0);button.setMinimumHeight(0);
        button.setPadding(dp(2),0,dp(2),0);
        button.setBackground(new android.graphics.drawable.RippleDrawable(
            android.content.res.ColorStateList.valueOf(0x36bce4a7),bg(0xff39443c,8),null));
        button.setOnClickListener(v->action.run());
        return button;
    }
    private Button addButton(LinearLayout panel,String name,Runnable action){
        Button button=makeButton(name,action);
        LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(-1,dp(48));
        size.topMargin=dp(4);
        panel.addView(button,size);
        return button;
    }
    private final class Surface extends View {
        final Paint paint=new Paint(3);Surface(Context c){super(c);setContentDescription("透明触摸输入画布");}
        @Override protected void onDraw(Canvas c){if(calibration==2){paint.setColor(0xff5965e9);paint.setStrokeWidth(dp(2));c.drawLine(cornerX-dp(12),cornerY,cornerX+dp(12),cornerY,paint);c.drawLine(cornerX,cornerY-dp(12),cornerX,cornerY+dp(12),paint);}}
        @Override public boolean onTouchEvent(MotionEvent event){
            int action=event.getActionMasked(),index=event.getActionIndex();
            if(action==MotionEvent.ACTION_DOWN)gestureConsumed=false;
            if(action==MotionEvent.ACTION_CANCEL){release();gestureConsumed=false;return true;}
            if(action==MotionEvent.ACTION_DOWN)refreshTransform();
            if(link==null||!link.ready())return true;
            if(calibration!=0){
                if(action==MotionEvent.ACTION_POINTER_DOWN)gestureConsumed=true;
                if(action==MotionEvent.ACTION_UP&&!gestureConsumed)calibrate(event.getX(),event.getY());
                return true;
            }
            if(gestureConsumed){
                if(action==MotionEvent.ACTION_MOVE)zoom(event);
                else if(action==MotionEvent.ACTION_POINTER_DOWN)stopPinch(true);
                else if(action==MotionEvent.ACTION_POINTER_UP)stopPinch(false);
                else if(action==MotionEvent.ACTION_UP){stopPinch(false);gestureConsumed=false;}
                return true;
            }
            if(action==MotionEvent.ACTION_POINTER_DOWN){
                // Only an uncommitted finger can become a pinch. A running stroke stays owned by its first pointer.
                if(fingers&&activeFinger&&active!=-1&&!dragStarted&&event.getPointerCount()==2
                        &&event.getToolType(index)==MotionEvent.TOOL_TYPE_FINGER){
                    int first=event.findPointerIndex(active);
                    if(first>=0&&transform.contains(event.getX(first),event.getY(first))
                            &&transform.contains(event.getX(index),event.getY(index))){
                        double span=span(event,first,index);
                        int firstId=active;
                        release();
                        pinchFirst=firstId;pinchSecond=event.getPointerId(index);
                        pinch.begin(span,event.getEventTime());
                        gestureConsumed=true;
                    }
                }
                return true;
            }
            if(action==MotionEvent.ACTION_DOWN){
                int tool=event.getToolType(index);
                boolean stylus=tool==MotionEvent.TOOL_TYPE_STYLUS||tool==MotionEvent.TOOL_TYPE_ERASER;
                float x=event.getX(index),y=event.getY(index);
                if(link==null)return true;
                if(!fingers&&!stylus){link.localFeedback("仅手写笔模式，请使用笔或切换输入模式");return true;}
                if(!transform.contains(x,y)){link.localFeedback("触点在校准范围外，请检查画面范围");return true;}
                if(!link.ready()){link.localFeedback("等待画布连接后重新落笔");return true;}
                active=event.getPointerId(index);
                activeFinger=tool==MotionEvent.TOOL_TYPE_FINGER;
                pointerDownAt=event.getEventTime();
                startX=lastX=x;startY=lastY=y;hasTarget=true;
                if(!link.supportsTap()&&!activeFinger)beginStroke();
                else if(!activeFinger)handler.postDelayed(startHeldStroke,85);
                return true;
            }
            int pointer=event.findPointerIndex(active);
            if(pointer<0)return true;
            lastX=event.getX(pointer);lastY=event.getY(pointer);
            boolean moved=Math.hypot(lastX-startX,lastY-startY)>=touchSlop;
            if(action==MotionEvent.ACTION_MOVE){
                if(!dragStarted&&moved&&(!activeFinger||event.getEventTime()-pointerDownAt>=80))beginStroke();
                if(dragStarted)link.send("move",transform.x(lastX),transform.y(lastY),mouseButton);
            }else if((action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_POINTER_UP)&&index==pointer){
                handler.removeCallbacks(startHeldStroke);
                if(!dragStarted&&(moved||!link.supportsTap())){
                    beginStroke();
                    if(dragStarted&&moved)link.send("move",transform.x(lastX),transform.y(lastY),mouseButton);
                }
                if(dragStarted)link.send("up",transform.x(lastX),transform.y(lastY),mouseButton);
                else if(active!=-1)link.send("tap",transform.x(startX),transform.y(startY),mouseButton);
                active=-1;dragStarted=false;performClick();
            }
            return true;
        }
        private void calibrate(float x,float y){
            if(calibration==1){cornerX=x;cornerY=y;calibration=2;}
            else if(transform.set(cornerX,cornerY,x,y))calibration=0;
            else{
                calibration=1;
                Toast.makeText(getContext(),"范围太小或方向错误，请重新校准",Toast.LENGTH_SHORT).show();
            }
            updateHint();performClick();
        }
        private double span(MotionEvent event,int first,int second){
            return Math.max(touchSlop,Math.hypot(event.getX(first)-event.getX(second),event.getY(first)-event.getY(second)));
        }
        private void zoom(MotionEvent event){
            int first=event.findPointerIndex(pinchFirst),second=event.findPointerIndex(pinchSecond);
            if(first<0||second<0||link==null)return;
            float x=(event.getX(first)+event.getX(second))/2f;
            float y=(event.getY(first)+event.getY(second))/2f;
            long time=event.getEventTime();
            int direction=pinch.sample(span(event,first,second),time);
            if(direction!=0&&transform.contains(x,y)&&link.zoom(direction,transform.x(x),transform.y(y))){
                pinch.dispatched(direction,time);
                lastX=x;lastY=y;hasTarget=true;
            }
        }
        @Override public boolean onHoverEvent(MotionEvent e){
            if(active==-1&&!gestureConsumed&&link!=null&&calibration==0&&transform.contains(e.getX(),e.getY())&&e.getToolType(0)==MotionEvent.TOOL_TYPE_STYLUS){
                lastX=e.getX();lastY=e.getY();hasTarget=true;
                link.send("move",transform.x(lastX),transform.y(lastY),mouseButton);
            }
            return true;
        }
        @Override public boolean performClick(){super.performClick();return true;}
    }
}
