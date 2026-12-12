package cn.field.penbridge;

import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.*;
import android.os.*;
import android.text.InputType;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.AbsoluteSizeSpan;
import android.text.style.ForegroundColorSpan;
import android.view.*;
import android.widget.*;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;

/**
 * Transparent full-screen input layer over spacedesk with a full-height VT tool panel at the side.
 *
 * Two-hand workflow: the right hand points and taps with the pen (a tap is a left click), the left hand
 * presses panel buttons that act at the pen's position (right click; finish = double-click on the last
 * placed point, which VisionTrain 2.3 documents as ending a polygon) or send VisionTrain shortcuts. Fingers: one finger is the
 * left button, a two-finger tap is a right click, two fingers moving apart zoom, two fingers moving together
 * drag the picture (VisionTrain pans with the right button). "Follow" locks the zoom and drags the picture
 * so the point just placed returns to the centre of the image area.
 */
final class CaptureOverlay extends FrameLayout {
    // Legacy six-slot mapping titles, still used by ButtonMaps and its editor.
    static final String[] TITLES={"右键","双击","滚轮 ↑","滚轮 ↓","Ctrl+Z","Ctrl+Y","Esc","Enter","Delete","空格","左键拖动","右键拖动","中键拖动","自定义快捷键"};
    static final String[] ACTIONS={"right","double","wheel_up","wheel_down","key_ctrl_z","key_ctrl_y","key_escape","key_enter","key_delete","key_space","mode_left","mode_right","mode_middle"};

    private static final long MARK_LIFE=1400;
    /** Windows' default double-click time is 500 ms; a finish right after a pen tap waits until this gap. */
    private static final long DOUBLE_GAP=600;
    private static final int POINT=1,KEY=2,VIEW=3,LOCAL=4;
    private static final int PRIMARY=2,TOOL=4,CONFIRM=8,REMAP=16,FOOT=32;

    /** One panel button. The command may be replaced by a long-press, except for local switches. */
    private static final class Spec {
        final String id,name,hint,command;final int kind,flags;
        Spec(String id,String name,String hint,String command,int kind,int flags){this.id=id;this.name=name;this.hint=hint;this.command=command;this.kind=kind;this.flags=flags;}
        boolean has(int flag){return (flags&flag)!=0;}
    }
    /** Section titles and rows of three. Shortcuts follow the VisionTrain 2.2/2.3 shortcut tables (帮助 → 快捷键). */
    private static final Object[] LAYOUT={
        "标注",
        new Spec[]{new Spec("finish","完成标注","在最后放下的点双击","double",POINT,PRIMARY|REMAP)},
        new Spec[]{new Spec("left","左键","单击","tap_left",POINT,REMAP),new Spec("right","右键","单击","right",POINT,REMAP),new Spec("esc","Esc","取消","key_escape",KEY,REMAP)},
        new Spec[]{new Spec("undo","撤销","Ctrl+Z","key_ctrl_z",KEY,REMAP),new Spec("redo","重做","Ctrl+Y","key_ctrl_y",KEY,REMAP),new Spec("delete","删除","Delete","key_delete",KEY,REMAP)},
        "VT 工具",
        new Spec[]{new Spec("move","移动","M","key:M",KEY,TOOL|REMAP),new Spec("rect","矩形","R","key:R",KEY,TOOL|REMAP),new Spec("rotate","旋转矩形","T","key:T",KEY,TOOL|REMAP)},
        new Spec[]{new Spec("circle","圆形","C","key:C",KEY,TOOL|REMAP),new Spec("polygon","多边形","V","key:V",KEY,TOOL|REMAP),new Spec("brush","画笔","B","key:B",KEY,TOOL|REMAP)},
        new Spec[]{new Spec("eraser","橡皮擦","E","key:E",KEY,TOOL|REMAP),new Spec("enter","Enter","确认","key_enter",KEY,REMAP),new Spec("all","全选","Ctrl+A","key:CTRL+A",KEY,REMAP)},
        "编辑与图片",
        new Spec[]{new Spec("copy","复制","Ctrl+C","key:CTRL+C",KEY,REMAP),new Spec("paste","粘贴","Ctrl+V","key:CTRL+V",KEY,REMAP),new Spec("wipe","清空","点两次确认","key:CTRL+SHIFT+C",KEY,CONFIRM|REMAP)},
        new Spec[]{new Spec("save","保存","Ctrl+S","key:CTRL+S",KEY,REMAP),new Spec("next","保存下一张","S","key:S",KEY,REMAP),new Spec("clear","清空下一张","D · 点两次","key:D",KEY,CONFIRM|REMAP)},
        "视图与输入",
        new Spec[]{new Spec("zoomin","放大","滚轮","wheel_up",VIEW,REMAP),new Spec("zoomout","缩小","滚轮","wheel_down",VIEW,REMAP),new Spec("follow","跟随","锁定缩放","follow",LOCAL,0)},
        new Spec[]{new Spec("sizedown","笔刷 −","B/E+滚轮","size_down",VIEW,0),new Spec("sizeup","笔刷 +","B/E+滚轮","size_up",VIEW,0),new Spec("tip","笔尖","点击","tip",LOCAL,0)},
    };
    /** Footer switches; pause and exit follow them. */
    private static final Spec[] FOOTER={new Spec("finger","手指","","finger",LOCAL,FOOT),new Spec("side","换侧","","side",LOCAL,FOOT)};
    private static final String[][] PRESETS={
        {"左键单击","tap_left"},{"右键单击","right"},{"双击","double"},{"滚轮向上","wheel_up"},{"滚轮向下","wheel_down"},
        {"Ctrl+Z","key_ctrl_z"},{"Ctrl+Y","key_ctrl_y"},{"Esc","key_escape"},{"Enter","key_enter"},{"Delete","key_delete"},{"空格","key_space"}};

    /** Touch feedback ring; status is filled in when Windows answers. */
    private static final class Mark {
        final float x,y;volatile String status="";volatile long answered;
        final long born=SystemClock.uptimeMillis();
        Mark(float x,float y){this.x=x;this.y=y;}
    }

    private final Handler handler=new Handler(Looper.getMainLooper());
    private final CanvasTransform transform=new CanvasTransform();
    private final Surface surface;
    private final TextView hint,statusLine,statusDetail;
    private final View statusDot;
    private final LinearLayout panel;
    private final Map<String,Button> buttons=new HashMap<>();
    private final ArrayList<Mark> marks=new ArrayList<>();
    private final int[] origin=new int[2];
    private final int windowType,touchSlop,panelWidth;
    private final SharedPreferences prefs;
    private int[] screen={0,0};
    private CaptureLink link;
    private AlertDialog dialog;
    private int active=-1,calibration=1,attempts,regionStep;
    private long reconnectAt,armedUntil;
    private String armedId="",activeTool="";
    private float cornerX,cornerY,lastX,lastY,startX,startY;
    private double regionU,regionV;
    private boolean dragStarted,hasTarget,activeFinger,rawReady,attached,fingers,moveOnly,follow,rightSide;
    /** A lone finger in pen-only mode: tracked so two-finger gestures still work, but it never clicks. */
    private boolean silent,twoSilent;
    /** Last vertex placed by a tap; "完成标注" double-clicks there, not at the hover position. */
    private float pointX,pointY;
    private boolean hasPoint;
    private long pointerDownAt,lastTapAt;
    private int resolvedWidth,resolvedHeight;
    // Two-finger gesture state.
    private int twoFirst=-1,twoSecond=-1,twoMode=Gestures.UNDECIDED;
    private boolean twoActive,panHeld;
    private double twoStartSpan;
    private float twoStartX,twoStartY,twoLastX,twoLastY;
    private long twoStartTime;
    private final PinchScroll pinch=new PinchScroll();
    private final Runnable startHeldStroke=this::beginStroke;
    private final CaptureLink.Listener results=(tag,result,message)->{
        if(tag instanceof Mark){Mark mark=(Mark)tag;mark.status=result;mark.answered=SystemClock.uptimeMillis();}
    };
    private final Runnable pauseAction;
    private final Runnable refresh=new Runnable(){public void run(){
        supervise();
        if(pauseForLostViewer())return;
        refreshTransform();updateHint();updateStatus();
        if(!marks.isEmpty())surface.invalidate();
        if(!armedId.isEmpty()&&SystemClock.uptimeMillis()>armedUntil){armedId="";styleButtons();}
        if(attached)handler.postDelayed(this,150);
    }};

    CaptureOverlay(Context c,Runnable exit){this(c,exit,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY);}
    CaptureOverlay(Context c,Runnable exit,int type){this(c,exit,type,null);}
    CaptureOverlay(Context c,Runnable exit,int type,Runnable pause){
        super(c);setBackgroundColor(Color.TRANSPARENT);setMotionEventSplittingEnabled(true);
        windowType=type;touchSlop=ViewConfiguration.get(c).getScaledTouchSlop();
        pauseAction=pause;
        prefs=Store.prefs(c);
        fingers=prefs.getBoolean("canvas_finger",true);
        moveOnly=prefs.getBoolean("canvas_move_only",false);
        rightSide=prefs.getBoolean("panel_right",true);
        // Three 72 dp buttons per row: five-character names such as 保存下一张 stay on one line.
        panelWidth=Theme.dp(c,248);
        surface=new Surface(c);addView(surface,new LayoutParams(-1,-1));

        hint=Theme.text(c,"",15,Color.WHITE,true);
        hint.setGravity(Gravity.CENTER);hint.setPadding(dp(14),dp(10),dp(14),dp(10));
        hint.setBackground(Theme.rect(c,0xe6172332,8,0));
        addView(hint,new LayoutParams(-2,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL));

        panel=new LinearLayout(c);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackgroundColor(Theme.NAVY);
        panel.setPadding(dp(10),dp(10),dp(10),dp(10));
        panel.setClickable(true); // Gaps between buttons must not fall through to the canvas.
        panel.setContentDescription("标注工具面板");
        addView(panel,new LayoutParams(panelWidth,-1,Gravity.TOP|(rightSide?Gravity.RIGHT:Gravity.LEFT)));

        LinearLayout header=new LinearLayout(c);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView badge=Theme.text(c,"VT",13,Color.WHITE,true);
        badge.setGravity(Gravity.CENTER);
        badge.setBackground(Theme.rect(c,Theme.COPPER,7,0));
        header.addView(badge,new LinearLayout.LayoutParams(dp(30),dp(30)));
        TextView title=Theme.text(c,"平板标注",16,Color.WHITE,true);
        title.setPadding(dp(9),0,0,0);
        header.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        statusDot=new View(c);
        statusDot.setBackground(Theme.rect(c,Theme.OFF,5,0));
        header.addView(statusDot,new LinearLayout.LayoutParams(dp(10),dp(10)));
        panel.addView(header);
        statusLine=Theme.text(c,"正在连接",13,Theme.NAV_TEXT,true);
        statusLine.setPadding(0,dp(8),0,0);
        panel.addView(statusLine);
        statusDetail=Theme.text(c,"",11,Theme.NAV_MUTED,false);
        statusDetail.setMaxLines(2);statusDetail.setEllipsize(android.text.TextUtils.TruncateAt.END);
        panel.addView(statusDetail);

        ScrollView scroll=new ScrollView(c);
        scroll.setVerticalScrollBarEnabled(false);
        LinearLayout body=new LinearLayout(c);
        body.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(body);
        panel.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        for(Object item:LAYOUT){
            if(item instanceof String){
                TextView section=Theme.text(c,(String)item,11,Theme.NAV_MUTED,true);
                section.setPadding(dp(2),dp(8),0,dp(2));
                body.addView(section);
                continue;
            }
            LinearLayout row=new LinearLayout(c);
            row.setBaselineAligned(false); // Buttons with different line counts must stay on one row.
            for(Spec spec:(Spec[])item){
                Button button=makeButton(spec);
                // Sized so every button fits an 800 dp landscape screen without scrolling.
                LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(0,dp(spec.has(PRIMARY)?50:44),1);
                size.setMargins(dp(2),dp(2),dp(2),dp(2));
                row.addView(button,size);
                buttons.put(spec.id,button);
            }
            body.addView(row);
        }
        LinearLayout footer=new LinearLayout(c);
        footer.setBaselineAligned(false);
        footer.setPadding(0,dp(8),0,0);
        for(Spec spec:FOOTER){
            Button button=makeButton(spec);
            footer.addView(button,footerSize(footer.getChildCount()));
            buttons.put(spec.id,button);
        }
        if(pause!=null){
            Button stop=footerButton("暂停",()->{release();pause.run();});
            stop.setContentDescription("暂停接管并操作 spacedesk");
            footer.addView(stop,footerSize(footer.getChildCount()));
        }
        Button close=footerButton("退出",()->{release();exit.run();});
        close.setContentDescription("立即退出透明画布接管");
        footer.addView(close,footerSize(footer.getChildCount()));
        panel.addView(footer);
        placeHint();
        styleButtons();
        updateHint();
    }

    // Panel ---------------------------------------------------------------------------------------------
    private int dp(float n){return Theme.dp(getContext(),n);}

    private String commandOf(Spec spec){return spec.has(REMAP)?prefs.getString("panel_cmd_"+spec.id,spec.command):spec.command;}
    private String hintOf(Spec spec){
        if(!spec.has(REMAP)||!prefs.contains("panel_cmd_"+spec.id))return spec.hint;
        return prefs.getString("panel_hint_"+spec.id,"自定义");
    }

    private Button makeButton(Spec spec){
        Button button=new Button(getContext());
        button.setAllCaps(false);button.setStateListAnimator(null);button.setElevation(0);
        button.setMinHeight(0);button.setMinimumHeight(0);button.setMinWidth(0);button.setMinimumWidth(0);
        button.setPadding(dp(2),0,dp(2),0);button.setGravity(Gravity.CENTER);
        button.setLineSpacing(0,0.95f);
        button.setContentDescription(spec.name);
        button.setTag(spec);
        button.setOnClickListener(v->perform(spec));
        if(spec.has(REMAP))button.setOnLongClickListener(v->{remap(spec);return true;});
        else if(spec.id.equals("follow"))button.setOnLongClickListener(v->{startRegion();return true;});
        return button;
    }

    private LinearLayout.LayoutParams footerSize(int index){
        LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(0,dp(44),1);
        if(index>0)size.leftMargin=dp(4);
        return size;
    }

    private Button footerButton(String name,Runnable action){
        Button button=Theme.button(getContext(),name,false,action);
        // Four buttons share the footer: no side padding, one line, same size as 手指 and 换侧.
        button.setPadding(0,0,0,0);
        button.setSingleLine(true);
        button.setTextSize(13);
        button.setTextColor(Theme.NAV_TEXT);
        button.setBackground(Theme.ripple(Theme.rect(getContext(),Theme.NAVY_3,6,0),0x33ffffff));
        return button;
    }

    private CharSequence label(String name,String detail,int detailColor){
        SpannableString text=new SpannableString(name+"\n"+detail);
        text.setSpan(new AbsoluteSizeSpan(13,true),0,name.length(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        text.setSpan(new AbsoluteSizeSpan(10,true),name.length()+1,text.length(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        text.setSpan(new ForegroundColorSpan(detailColor),name.length()+1,text.length(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return text;
    }

    /** Colours follow the toolbox: navy buttons, copper for the primary action and for switches that are on. */
    private void styleButtons(){
        for(Button button:buttons.values()){
            Spec spec=(Spec)button.getTag();
            if(spec.has(FOOT)){
                boolean penOnly=spec.id.equals("finger")&&!fingers;
                button.setText(spec.id.equals("finger")?(fingers?"手指":"仅笔"):"换侧");
                button.setSingleLine(true);button.setTextSize(13);button.setTextColor(Color.WHITE);
                button.setBackground(Theme.ripple(Theme.rect(getContext(),penOnly?Theme.COPPER:Theme.NAVY_3,6,0),0x33ffffff));
                continue;
            }
            boolean on=false;String detail=hintOf(spec);
            switch(spec.id){
                case "follow":on=follow;detail=follow?"已锁定":followRegion()==null?"先设区域":"锁定缩放";break;
                case "tip":on=moveOnly;detail=moveOnly?"只移光标":"点击";break;
                default:on=spec.has(TOOL)&&spec.id.equals(activeTool);
            }
            boolean armed=spec.id.equals(armedId);
            boolean locked=follow&&(spec.id.equals("zoomin")||spec.id.equals("zoomout"));
            int fill=armed?Theme.ERROR:spec.has(PRIMARY)?Theme.COPPER:on?Theme.COPPER:Theme.NAVY_2;
            button.setBackground(Theme.ripple(Theme.rect(getContext(),fill,6,on&&!spec.has(PRIMARY)?0xffe5aa7d:0),0x33ffffff));
            button.setTextColor(locked?Theme.NAV_MUTED:Color.WHITE);
            button.setText(label(armed?"再点确认":spec.name,detail,spec.has(PRIMARY)||on||armed?0xffffe3cf:Theme.NAV_MUTED));
        }
    }

    private void placeHint(){
        LayoutParams params=(LayoutParams)hint.getLayoutParams();
        params.topMargin=dp(12);
        params.leftMargin=rightSide?dp(16):panelWidth+dp(16);
        params.rightMargin=rightSide?panelWidth+dp(16):dp(16);
        hint.setLayoutParams(params);
    }

    private void perform(Spec spec){
        String command=commandOf(spec);
        if(spec.kind==LOCAL){local(spec.id);return;}
        if(spec.has(CONFIRM)&&!spec.id.equals(armedId)){
            armedId=spec.id;armedUntil=SystemClock.uptimeMillis()+2200;styleButtons();return;
        }
        armedId="";
        if(follow&&(spec.id.equals("zoomin")||spec.id.equals("zoomout"))){feedback("跟随中缩放已锁定，先关闭「跟随」再缩放");styleButtons();return;}
        if(link==null||!link.ready()){feedback("电脑未连接，操作未发送");styleButtons();return;}
        // A held left-button drag must end before another button acts; a hovering or tracing pen keeps its place.
        if(dragStarted)release();
        if(spec.has(TOOL)){
            activeTool=spec.id;hasPoint=false;
            // Rectangles, circles, brush and eraser are drawn by dragging, so the pen must press the left button.
            if(!spec.id.equals("polygon")&&moveOnly){moveOnly=false;prefs.edit().putBoolean("canvas_move_only",false).apply();}
        }
        if(command.equals("key_escape"))hasPoint=false;
        styleButtons();
        if(spec.kind==KEY){link.action(command);return;}
        if(command.equals("size_down")||command.equals("size_up")){
            String key=activeTool.equals("eraser")?"E":"B";
            command="hold:"+key+":"+(command.equals("size_up")?"wheel_up":"wheel_down");
        }
        // VT finishes a polygon with a double-click on its last point; clicking elsewhere would add a vertex.
        boolean finish=command.equals("double")&&hasPoint;
        float x=finish?pointX:lastX,y=finish?pointY:lastY;
        double[] point=(hasTarget||finish)&&positionReady()?new double[]{mapX(x),mapY(y)}:null;
        if(point==null&&spec.kind==VIEW&&rawReady){double[] r=followRegion();if(r!=null)point=Gestures.center(r);}
        if(point==null){feedback(spec.kind==POINT?"先用笔或手指指向要操作的位置":"先在画面上点一下，确定操作位置");return;}
        if(spec.kind==VIEW){link.action(command,point[0],point[1]);return;}
        final double u=point[0],v=point[1];
        final Mark mark=addMark(x,y);
        if(command.equals("double")){
            hasPoint=false;
            // A pen tap plus this double-click inside the double-click time would make a triple click.
            long wait=DOUBLE_GAP-(SystemClock.uptimeMillis()-lastTapAt);
            Runnable send=()->{if(link!=null)link.action("double",u,v,mark);};
            if(wait>0)handler.postDelayed(send,wait);else send.run();
        }else if(command.equals("tap_left")){link.send("tap",u,v,"left",mark);placed(x,y);}
        else{link.action(command,u,v,mark);if(command.equals("right"))afterPoint(x,y);}
    }

    private void local(String id){
        switch(id){
            case "follow":
                if(!follow&&!rawReady){feedback("跟随需要电脑端 7.20 及以上的接收服务");return;}
                if(!follow&&followRegion()==null){startRegion();return;}
                follow=!follow;
                feedback(follow?"已锁定缩放：放下的点会自动拉回图像区中央":"已解除跟随，可以缩放");
                break;
            case "region":startRegion();break;
            case "tip":
                moveOnly=!moveOnly;prefs.edit().putBoolean("canvas_move_only",moveOnly).apply();release();
                feedback(moveOnly?"笔尖只移动光标：用左手按「左键」「右键」落点":"笔尖点按即左键单击，拖动即左键拖动");
                break;
            case "finger":toggleFinger();break;
            case "side":
                rightSide=!rightSide;prefs.edit().putBoolean("panel_right",rightSide).apply();
                LayoutParams params=(LayoutParams)panel.getLayoutParams();
                params.gravity=Gravity.TOP|(rightSide?Gravity.RIGHT:Gravity.LEFT);
                panel.setLayoutParams(params);placeHint();
                break;
            default:break;
        }
        styleButtons();
        surface.invalidate();
    }

    private void toggleFinger(){
        release();fingers=!fingers;prefs.edit().putBoolean("canvas_finger",fingers).apply();
        feedback(fingers?"手指与笔都可输入":"仅手写笔：手掌和手指不会误触");
    }

    private void remap(Spec spec){
        release();
        String[] names=new String[PRESETS.length+2];
        names[0]="恢复默认（"+spec.hint+"）";names[1]="自定义快捷键…";
        for(int i=0;i<PRESETS.length;i++)names[i+2]=PRESETS[i][0];
        dialog=new AlertDialog.Builder(getContext()).setTitle("「"+spec.name+"」按钮").setItems(names,(d,which)->{
            if(which==0)prefs.edit().remove("panel_cmd_"+spec.id).remove("panel_hint_"+spec.id).apply();
            else if(which==1)customKey(spec);
            else prefs.edit().putString("panel_cmd_"+spec.id,PRESETS[which-2][1]).putString("panel_hint_"+spec.id,PRESETS[which-2][0]).apply();
            styleButtons();
        }).setNegativeButton("取消",null).create();
        showDialog(dialog);
    }

    private void customKey(Spec spec){
        EditText input=new EditText(getContext());
        input.setSingleLine(true);input.setHint("例如 Ctrl+S、F2、V");input.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        AlertDialog editor=new AlertDialog.Builder(getContext()).setTitle("「"+spec.name+"」快捷键").setView(input)
            .setPositiveButton("保存",null).setNegativeButton("取消",null).create();
        editor.setOnShowListener(d->editor.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String key=ButtonMaps.normalize(input.getText().toString());
            if(!ButtonMaps.valid(key)){input.setError("格式如 Ctrl+Z、Shift+A、F2、Esc；修饰键不能重复");return;}
            prefs.edit().putString("panel_cmd_"+spec.id,"key:"+key).putString("panel_hint_"+spec.id,key).apply();
            styleButtons();editor.dismiss();
        }));
        showDialog(editor);
    }

    private void showDialog(AlertDialog value){
        dialog=value;
        if(value.getWindow()!=null&&windowType!=0)value.getWindow().setType(windowType);
        try{value.show();}catch(RuntimeException ex){Toast.makeText(getContext(),"无法显示设置窗口",Toast.LENGTH_SHORT).show();}
    }

    private void feedback(String message){if(link!=null)link.localFeedback(message);Toast.makeText(getContext(),message,Toast.LENGTH_SHORT).show();}

    // Follow focus ------------------------------------------------------------------------------------
    private double[] followRegion(){return Gestures.decode(prefs.getString("follow_region",null));}

    private void startRegion(){
        if(!rawReady){feedback("设定跟随区域需要电脑端 7.20 及以上的接收服务");return;}
        release();regionStep=1;updateHint();
    }

    private void regionTap(float x,float y){
        double u=rawU(x),v=rawV(y);
        if(regionStep==1){regionU=u;regionV=v;regionStep=2;updateHint();return;}
        double[] region=Gestures.region(regionU,regionV,u,v);
        regionStep=0;
        if(region==null){feedback("区域太小，请重新设定");startRegion();return;}
        prefs.edit().putString("follow_region",Gestures.encode(region)).apply();
        follow=true;
        feedback("已设定 VT 图像区域并开启跟随；长按「跟随」可重新设定");
        styleButtons();updateHint();surface.invalidate();
    }

    /** A vertex was placed by a left tap at surface position (x, y). */
    private void placed(float x,float y){
        pointX=x;pointY=y;hasPoint=true;
        lastTapAt=SystemClock.uptimeMillis();
        afterPoint(x,y);
    }

    /**
     * After a point is placed, drag the picture with the right button (VisionTrain's pan) from that point
     * to the centre of the image area, so the work stays in the middle at the locked zoom.
     */
    private void afterPoint(float x,float y){
        if(!follow||!rawReady||link==null)return;
        double[] region=followRegion();
        double u=rawU(x),v=rawV(y);
        if(!Gestures.needsPan(region,u,v))return;
        double[] centre=Gestures.center(region);
        link.send("down",u,v,"right");
        link.send("move",centre[0],centre[1],"right");
        link.send("up",centre[0],centre[1],"right");
        // The picture moved with the drag, so the point just placed is now shown at the centre.
        float cx=(float)(centre[0]*(screen[0]-1)-origin[0]),cy=(float)(centre[1]*(screen[1]-1)-origin[1]);
        if(hasPoint&&pointX==x&&pointY==y){pointX=cx;pointY=cy;}
        lastX=cx;lastY=cy;
    }

    // Coordinates ---------------------------------------------------------------------------------------
    private boolean positionReady(){return rawReady||transform.ready;}
    private boolean inPicture(float x,float y){return rawReady||transform.contains(x,y);}
    private double rawU(float x){return ScreenInfo.normalize(origin[0]+x,screen[0]);}
    private double rawV(float y){return ScreenInfo.normalize(origin[1]+y,screen[1]);}
    private double mapX(float x){return rawReady?rawU(x):transform.x(x);}
    private double mapY(float y){return rawReady?rawV(y):transform.y(y);}

    // Status --------------------------------------------------------------------------------------------
    private void updateStatus(){
        String compact=CaptureLink.compactStatus;
        if(!compact.contentEquals(statusLine.getText()))statusLine.setText(compact);
        String[] lines=CaptureLink.status.split("\n");
        String detail=(lines.length>0?lines[0]:"")+(attempts>1&&(link==null||!link.ready())?" · 已重连 "+(attempts-1)+" 次":"");
        boolean viewerMissing=link!=null&&link.spacedeskMissing();
        if(viewerMissing)detail="电脑未检测到 spacedesk 连接；画面不动时请暂停并在 spacedesk 重连";
        if(!detail.contentEquals(statusDetail.getText()))statusDetail.setText(detail);
        int color;
        if(link!=null&&link.ready())color=link.spacedeskLost()?Theme.ERROR:viewerMissing||link.calibrating()?Theme.WAIT:Boolean.FALSE.equals(link.control())?Theme.WAIT:Theme.OK;
        else color=link!=null&&link.failure()!=CaptureLink.Failure.NONE?Theme.ERROR:Theme.OFF;
        if(!Integer.valueOf(color).equals(statusDot.getTag())){statusDot.setTag(color);statusDot.setBackground(Theme.rect(getContext(),color,5,0));}
    }

    private void updateHint(){
        String text;
        if(link==null||!link.ready())text=CaptureLink.hint;
        else if(link.spacedeskLost())text="spacedesk 已断开，画面停在旧画面：请在 spacedesk 中重新连接";
        else if(link.calibrating())text="电脑正在校准：依次点击电脑画面上的十字中心";
        else if(regionStep==1)text="跟随区域 1/2：点 VT 图像区域的左上角";
        else if(regionStep==2)text="跟随区域 2/2：点 VT 图像区域的右下角";
        else if(calibration==1)text="校准 1/2：点 Windows 画面的左上角";
        else if(calibration==2)text="校准 2/2：点 Windows 画面的右下角";
        else if(Boolean.FALSE.equals(link.control())&&!link.mode().equals("auto"))text="电脑仅观察：在 VT 工具箱把「输入控制」改为自动";
        else text="";
        if(!text.contentEquals(hint.getText()))hint.setText(text);
        int visibility=text.isEmpty()?GONE:VISIBLE;
        if(hint.getVisibility()!=visibility)hint.setVisibility(visibility);
    }

    // Link lifecycle ------------------------------------------------------------------------------------
    private void release(){
        handler.removeCallbacks(startHeldStroke);
        if(dragStarted&&link!=null)link.send("release",0,0,"left");
        if(panHeld&&link!=null)link.send("release",0,0,"right");
        active=-1;dragStarted=false;panHeld=false;
        endTwo(true);
    }

    private Mark addMark(float x,float y){
        Mark mark=new Mark(x,y);
        marks.add(mark);
        if(marks.size()>24)marks.remove(0);
        surface.invalidate();
        return mark;
    }

    private void beginStroke(){
        if(active<0||dragStarted||link==null)return;
        dragStarted=link.send("down",mapX(startX),mapY(startY),"left",addMark(startX,startY));
        if(!dragStarted)active=-1;
    }

    boolean inputReady(){return link!=null&&link.ready();}
    void shutdown(){release();if(link!=null)link.close();if(dialog!=null)dialog.dismiss();dialog=null;attached=false;handler.removeCallbacks(refresh);}
    /** A new pairing code arrived over USB: reconnect at once instead of waiting for the retry delay. */
    void reconnectSoon(){if(attached){attempts=0;reconnect();}}
    private void reconnect(){
        release();hasTarget=false;
        if(link!=null)link.close();
        screen=ScreenInfo.size(getContext());
        surface.post(()->surface.getLocationOnScreen(origin));
        link=new CaptureLink(getContext(),results);
        reconnectAt=0;
        resolvedWidth=resolvedHeight=0;
        transform.ready=false;rawReady=false;
        calibration=1;
        updateHint();
    }
    /**
     * The PC dropped the spacedesk viewer, so the picture under the canvas is frozen and Windows ignores
     * tablet input. Step aside so the user can reconnect in spacedesk, and say why on the pause bubble.
     */
    private boolean pauseForLostViewer(){
        if(pauseAction==null||link==null||!link.spacedeskLost())return false;
        ResumeOverlay.note="spacedesk 已断开，画面停在旧画面。请在 spacedesk 中重新连接，再点「恢复接管」";
        Store.log("电脑上的 spacedesk 已断开，接管已自动暂停");
        release();
        pauseAction.run();
        return true;
    }
    /** Reconnects with back-off while the layer is shown; deliberate closes are left alone. */
    private void supervise(){
        if(link==null||link.alive()){
            if(link!=null&&link.ready())attempts=0;
            return;
        }
        long wait=Reconnect.delay(link.failure(),attempts);
        if(wait<0)return;
        long now=SystemClock.uptimeMillis();
        if(reconnectAt==0){reconnectAt=now+wait;return;}
        if(now>=reconnectAt){attempts++;reconnect();}
    }
    private void refreshTransform(){
        if(link==null||!link.ready()){
            if(transform.ready||rawReady){release();hasTarget=false;transform.ready=false;rawReady=false;calibration=1;}
            return;
        }
        if(link.rawSupported()){
            if(!rawReady){release();hasTarget=false;rawReady=true;calibration=0;}
            return;
        }
        if(follow){follow=false;styleButtons();}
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
    }
    @Override protected void onAttachedToWindow(){super.onAttachedToWindow();attached=true;attempts=0;reconnect();handler.post(refresh);}
    @Override protected void onDetachedFromWindow(){shutdown();super.onDetachedFromWindow();}
    @Override protected void onSizeChanged(int w,int h,int oldw,int oldh){
        super.onSizeChanged(w,h,oldw,oldh);
        release();hasTarget=false;transform.ready=false;calibration=1;
        // A rotation changes the tablet screen size; the receiver maps per session, so start a new one.
        if(attached&&oldw>0&&oldh>0&&(w!=oldw||h!=oldh))handler.post(()->{attempts=0;reconnect();});
        else handler.post(this::refreshTransform);
    }

    static int markColor(String status){
        switch(status){
            case "executed":return 0xff43c06a;
            case "observed":return 0xffffb300;
            case "calibration":return 0xff4aa3ff;
            case "outside":case "ignored":return 0xffb0b8c0;
            case "":return 0xffffffff;
            default:return 0xffef5350;
        }
    }

    // Two-finger gestures -------------------------------------------------------------------------------
    private void beginTwo(MotionEvent event,int first,int second){
        handler.removeCallbacks(startHeldStroke);
        active=-1;
        twoFirst=event.getPointerId(first);twoSecond=event.getPointerId(second);
        twoStartSpan=span(event,first,second);
        twoStartX=twoLastX=(event.getX(first)+event.getX(second))/2f;
        twoStartY=twoLastY=(event.getY(first)+event.getY(second))/2f;
        twoStartTime=event.getEventTime();
        twoMode=Gestures.UNDECIDED;twoActive=true;
        twoSilent=silent;
    }

    private void moveTwo(MotionEvent event){
        int first=event.findPointerIndex(twoFirst),second=event.findPointerIndex(twoSecond);
        if(first<0||second<0||link==null)return;
        float x=(event.getX(first)+event.getX(second))/2f,y=(event.getY(first)+event.getY(second))/2f;
        double spread=span(event,first,second);
        twoLastX=x;twoLastY=y;
        if(twoMode==Gestures.UNDECIDED){
            twoMode=Gestures.classify(twoStartSpan,spread,twoStartX,twoStartY,x,y,touchSlop);
            if(twoMode==Gestures.PINCH){
                if(follow){twoMode=Gestures.PAN;feedback("跟随中已锁定缩放");}
                // Measured from the first contact, so the spread that decided the pinch still zooms.
                else pinch.begin(twoStartSpan,twoStartTime);
            }
            if(twoMode==Gestures.PAN&&inPicture(twoStartX,twoStartY)){
                panHeld=link.send("down",mapX(twoStartX),mapY(twoStartY),"right");
            }
        }
        if(twoMode==Gestures.PINCH){
            int direction=pinch.sample(spread,event.getEventTime());
            if(direction!=0&&inPicture(x,y)&&link.zoom(direction,mapX(x),mapY(y))){
                pinch.dispatched(direction,event.getEventTime());
                lastX=x;lastY=y;hasTarget=true;
            }
        }else if(twoMode==Gestures.PAN&&panHeld){
            link.send("move",mapX(x),mapY(y),"right");
        }
    }

    private void endTwo(boolean cancelled){
        if(!twoActive)return;
        if(panHeld&&link!=null){
            if(cancelled)link.send("release",0,0,"right");
            else link.send("up",mapX(twoLastX),mapY(twoLastY),"right");
        }
        if(cancelled&&twoMode==Gestures.PINCH&&link!=null)link.discardQueuedZoom();
        panHeld=false;twoActive=false;twoFirst=twoSecond=-1;twoMode=Gestures.UNDECIDED;
    }

    private void finishTwo(MotionEvent event){
        if(!twoActive)return;
        long duration=event.getEventTime()-twoStartTime;
        double travel=Math.hypot(twoLastX-twoStartX,twoLastY-twoStartY);
        int first=event.findPointerIndex(twoFirst),second=event.findPointerIndex(twoSecond);
        double spread=first>=0&&second>=0?Math.abs(span(event,first,second)-twoStartSpan):0;
        // Pen-only mode keeps zoom and drag but no two-finger right click: a resting palm must not undo a point.
        boolean tap=!twoSilent&&twoMode==Gestures.UNDECIDED&&Gestures.isTwoFingerTap(duration,travel,spread,touchSlop);
        endTwo(false);
        // Two-finger tap is a right click; in a VisionTrain polygon it takes back the last point.
        if(tap&&link!=null&&inPicture(twoStartX,twoStartY)){
            lastX=twoStartX;lastY=twoStartY;hasTarget=true;
            link.action("right",mapX(twoStartX),mapY(twoStartY),addMark(twoStartX,twoStartY));
        }
    }

    private double span(MotionEvent event,int first,int second){
        return Math.max(touchSlop,Math.hypot(event.getX(first)-event.getX(second),event.getY(first)-event.getY(second)));
    }

    private final class Surface extends View {
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        Surface(Context c){super(c);setContentDescription("透明触摸输入画布");}
        @Override protected void onDraw(Canvas c){
            if(calibration==2&&!rawReady){paint.setStyle(Paint.Style.FILL);paint.setColor(0xffb5531c);paint.setStrokeWidth(dp(2));c.drawLine(cornerX-dp(12),cornerY,cornerX+dp(12),cornerY,paint);c.drawLine(cornerX,cornerY-dp(12),cornerX,cornerY+dp(12),paint);}
            if(regionStep>0||(follow&&rawReady)){
                double[] r=regionStep==0?followRegion():null;
                if(r!=null){
                    paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(dp(1));paint.setColor(0x66e5aa7d);
                    float l=(float)(r[0]*(screen[0]-1)-origin[0]),t=(float)(r[1]*(screen[1]-1)-origin[1]);
                    float rr=(float)(r[2]*(screen[0]-1)-origin[0]),b=(float)(r[3]*(screen[1]-1)-origin[1]);
                    float cx=(l+rr)/2,cy=(t+b)/2;
                    c.drawLine(cx-dp(10),cy,cx+dp(10),cy,paint);c.drawLine(cx,cy-dp(10),cx,cy+dp(10),paint);
                }
            }
            long now=SystemClock.uptimeMillis();
            paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(dp(3));
            Iterator<Mark> items=marks.iterator();
            while(items.hasNext()){
                Mark mark=items.next();
                long since=mark.answered>0?now-mark.answered:now-mark.born;
                long life=mark.answered>0?MARK_LIFE:MARK_LIFE*2;
                if(since>life){items.remove();continue;}
                int alpha=(int)(255*(1-(double)since/life));
                paint.setColor((markColor(mark.status)&0x00ffffff)|(alpha<<24));
                c.drawCircle(mark.x,mark.y,dp(14),paint);
            }
        }
        @Override public boolean onTouchEvent(MotionEvent event){
            int action=event.getActionMasked(),index=event.getActionIndex();
            if(action==MotionEvent.ACTION_DOWN){getLocationOnScreen(origin);refreshTransform();}
            if(action==MotionEvent.ACTION_CANCEL){release();return true;}
            if(link==null||!link.ready())return true;
            int tool=event.getToolType(index);
            boolean stylus=tool==MotionEvent.TOOL_TYPE_STYLUS||tool==MotionEvent.TOOL_TYPE_ERASER;
            if(regionStep>0){
                if(action==MotionEvent.ACTION_UP)regionTap(event.getX(),event.getY());
                return true;
            }
            if(calibration!=0){
                if(action==MotionEvent.ACTION_UP&&event.getPointerCount()==1)calibrate(event.getX(),event.getY());
                return true;
            }
            if(twoActive){
                if(action==MotionEvent.ACTION_MOVE)moveTwo(event);
                else if(action==MotionEvent.ACTION_POINTER_UP||action==MotionEvent.ACTION_UP)finishTwo(event);
                return true;
            }
            if(action==MotionEvent.ACTION_DOWN){startPointer(event,index,stylus);return true;}
            if(action==MotionEvent.ACTION_POINTER_DOWN){
                // The pen always wins over a resting finger or palm that has not started a stroke.
                if(stylus&&!dragStarted){handler.removeCallbacks(startHeldStroke);startPointer(event,index,true);return true;}
                // An uncommitted finger plus a second finger is a two-finger gesture; a running stroke keeps its pointer.
                int first=event.findPointerIndex(active);
                if(activeFinger&&first>=0&&!dragStarted&&event.getPointerCount()==2
                        &&tool==MotionEvent.TOOL_TYPE_FINGER)beginTwo(event,first,index);
                return true;
            }
            int pointer=event.findPointerIndex(active);
            if(pointer<0)return true;
            boolean lifted=(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_POINTER_UP)&&index==pointer;
            // A silent finger never moves the pen's target, so panel buttons keep acting where the pen was.
            if(silent){if(lifted){active=-1;silent=false;}return true;}
            lastX=event.getX(pointer);lastY=event.getY(pointer);
            if(moveOnly){
                if(action==MotionEvent.ACTION_MOVE)link.send("move",mapX(lastX),mapY(lastY),"left");
                else if(lifted){active=-1;performClick();}
                return true;
            }
            boolean moved=Math.hypot(lastX-startX,lastY-startY)>=touchSlop;
            if(action==MotionEvent.ACTION_MOVE){
                if(!dragStarted&&moved&&(!activeFinger||event.getEventTime()-pointerDownAt>=80))beginStroke();
                if(dragStarted)link.send("move",mapX(lastX),mapY(lastY),"left");
            }else if((action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_POINTER_UP)&&index==pointer){
                handler.removeCallbacks(startHeldStroke);
                if(!dragStarted&&(moved||!link.supportsTap())){
                    beginStroke();
                    if(dragStarted&&moved)link.send("move",mapX(lastX),mapY(lastY),"left");
                }
                if(dragStarted)link.send("up",mapX(lastX),mapY(lastY),"left");
                else if(active!=-1){
                    lastX=startX;lastY=startY;
                    link.send("tap",mapX(startX),mapY(startY),"left",addMark(startX,startY));
                    placed(startX,startY);
                }
                active=-1;dragStarted=false;performClick();
            }
            return true;
        }
        private void startPointer(MotionEvent event,int index,boolean stylus){
            float x=event.getX(index),y=event.getY(index);
            active=event.getPointerId(index);
            activeFinger=!stylus&&event.getToolType(index)==MotionEvent.TOOL_TYPE_FINGER;
            silent=!fingers&&!stylus;
            dragStarted=false;
            if(silent)return;
            if(!inPicture(x,y)){active=-1;link.localFeedback("触点在校准范围外，请检查画面范围");return;}
            pointerDownAt=event.getEventTime();
            startX=lastX=x;startY=lastY=y;hasTarget=true;
            if(moveOnly){link.send("move",mapX(x),mapY(y),"left");return;}
            if(!link.supportsTap()&&!activeFinger)beginStroke();
            else if(!activeFinger)handler.postDelayed(startHeldStroke,85);
        }
        private void calibrate(float x,float y){
            if(calibration==1){cornerX=x;cornerY=y;calibration=2;}
            else if(transform.set(cornerX,cornerY,x,y))calibration=0;
            else{
                calibration=1;
                Toast.makeText(getContext(),"范围太小或方向错误，请重新校准",Toast.LENGTH_SHORT).show();
            }
            updateHint();invalidate();performClick();
        }
        @Override public boolean onHoverEvent(MotionEvent e){
            if((active==-1||silent)&&!twoActive&&link!=null&&calibration==0&&regionStep==0&&inPicture(e.getX(),e.getY())&&e.getToolType(0)==MotionEvent.TOOL_TYPE_STYLUS){
                if(e.getActionMasked()==MotionEvent.ACTION_HOVER_ENTER)getLocationOnScreen(origin);
                lastX=e.getX();lastY=e.getY();hasTarget=true;
                link.send("move",mapX(lastX),mapY(lastY),"left");
            }
            return true;
        }
        @Override public boolean performClick(){super.performClick();return true;}
    }

}
