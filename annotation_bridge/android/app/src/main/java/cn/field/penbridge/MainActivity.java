package cn.field.penbridge;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.*;
import android.provider.Settings;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.util.Locale;

public final class MainActivity extends Activity {
    private static final int BG=0xffF3F4EC, INK=0xff202A24, MUTED=0xff506157,
            ACCENT=0xff275D45, SOFT=0xffDEE9DB, LINE=0xffD0D9CD, GREEN=0xff275D45;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable tick=new Runnable(){public void run(){refresh();handler.postDelayed(this,600);}};
    private TextView state,connection,learning,penData,logs,foregroundCount,backgroundCount,permissionState;
    private EditText code;
    private Switch forwarding,overlay;
    private final TextView[] gestureStatus=new TextView[4];
    private final LinearLayout[] gestureTiles=new LinearLayout[4];
    private final Button[] tabs=new Button[3];
    private final View[] pages=new View[3];
    private boolean updating,wide;
    private int selected;
    private Pad pad;

    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);
        wide=getResources().getConfiguration().screenWidthDp>=820;
        getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|(Build.VERSION.SDK_INT>=26?View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR:0));
        LinearLayout shell=wide?row():col();
        shell.setBackgroundColor(BG);
        LinearLayout navigation=wide?col():row();
        navigation.setPadding(dp(14),dp(10),dp(14),dp(10));
        navigation.setBackgroundColor(0xffe5ebe0);
        if(wide)shell.addView(navigation,new LinearLayout.LayoutParams(dp(176),-1));
        LinearLayout main=col();
        shell.addView(main,wide?new LinearLayout.LayoutParams(0,-1,1):new LinearLayout.LayoutParams(-1,0,1));
        main.setPadding(dp(wide?28:16),0,dp(wide?28:16),0);
        LinearLayout header=row();header.setGravity(Gravity.CENTER_VERTICAL);
        main.addView(header,new LinearLayout.LayoutParams(-1,dp(64)));
        ImageView mark=new ImageView(this);mark.setImageResource(R.drawable.ic_pen);mark.setContentDescription(null);
        header.addView(mark,new LinearLayout.LayoutParams(dp(38),dp(38)));
        TextView brand=label("标注助手",21,INK,true);
        brand.setPadding(dp(10),0,0,0);
        header.addView(brand,new LinearLayout.LayoutParams(0,-2,1));
        header.addView(button("使用帮助",false,this::help),new LinearLayout.LayoutParams(dp(90),dp(48)));
        String[] names={"输入诊断","电脑连接","检测记录"};
        int[] order={1,0,2};
        if(wide){
            TextView railTitle=label("工作台",19,INK,true);
            railTitle.setPadding(dp(8),dp(13),0,dp(24));
            navigation.addView(railTitle);
        }
        for(int page:order){
            tabs[page]=button(names[page],false,()->select(page));
            tabs[page].setContentDescription(names[page]);
            if(wide){
                tabs[page].setGravity(Gravity.CENTER_VERTICAL|Gravity.START);
                tabs[page].setPadding(dp(13),0,dp(4),0);
                LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(-1,dp(50));
                size.bottomMargin=dp(6);
                navigation.addView(tabs[page],size);
            }else navigation.addView(tabs[page],new LinearLayout.LayoutParams(0,dp(48),1));
        }
        FrameLayout stack=new FrameLayout(this);
        main.addView(stack,new LinearLayout.LayoutParams(-1,0,1));
        pages[0]=penPage();
        pages[1]=connectionPage();
        pages[2]=logPage();
        for(View page:pages)stack.addView(page,new FrameLayout.LayoutParams(-1,-1));
        if(!wide)shell.addView(navigation,new LinearLayout.LayoutParams(-1,-2));
        setContentView(shell);
        select(saved==null?1:saved.getInt("page",1));
    }
    private View penPage(){
        LinearLayout body=wide?row():col();body.setBaselineAligned(false);
        LinearLayout canvasCard=card();LinearLayout gestureCard=card();
        if(wide){body.addView(canvasCard,new LinearLayout.LayoutParams(0,-2,1.4f));LinearLayout.LayoutParams right=new LinearLayout.LayoutParams(0,-2,1);right.leftMargin=dp(20);body.addView(gestureCard,right);}
        else {body.addView(canvasCard);LinearLayout.LayoutParams next=new LinearLayout.LayoutParams(-1,-2);next.topMargin=dp(16);body.addView(gestureCard,next);}
        LinearLayout canvasTitle=row();canvasTitle.setGravity(Gravity.CENTER_VERTICAL);canvasCard.addView(canvasTitle);
        canvasTitle.addView(label("输入测试",20,INK,true),new LinearLayout.LayoutParams(0,-2,1));
        canvasTitle.addView(button("清空",false,()->pad.clear()),new LinearLayout.LayoutParams(dp(70),dp(38)));
        canvasCard.addView(label("用手指或笔画线；手写笔还可查看压力与悬浮数据。",12,MUTED,false));
        pad=new Pad();LinearLayout.LayoutParams padLp=new LinearLayout.LayoutParams(-1,dp(wide?180:190));padLp.topMargin=dp(14);padLp.bottomMargin=dp(12);canvasCard.addView(pad,padLp);
        penData=label("等待手写笔输入",12,MUTED,false);canvasCard.addView(penData);
        View divider=new View(this);divider.setBackgroundColor(LINE);LinearLayout.LayoutParams d=new LinearLayout.LayoutParams(-1,dp(1));d.topMargin=dp(12);d.bottomMargin=dp(10);canvasCard.addView(divider,d);
        LinearLayout counts=row();canvasCard.addView(counts);
        foregroundCount=metric(counts,"前台按键");backgroundCount=metric(counts,"后台按键");
        state=label("",12,MUTED,false);canvasCard.addView(state);

        gestureCard.addView(label("可选：笔身手势",20,INK,true));gestureCard.addView(label("透明画布无需此功能。仅在需要笔身按键诊断时学习。",12,MUTED,false));
        for(int r=0;r<2;r++){LinearLayout tiles=row();LinearLayout.LayoutParams rowLp=new LinearLayout.LayoutParams(-1,-2);rowLp.topMargin=dp(12);gestureCard.addView(tiles,rowLp);
            for(int c=0;c<2;c++){int slot=r*2+c;final int index=slot;LinearLayout tile=col();tile.setPadding(dp(14),dp(12),dp(14),dp(10));tile.setBackground(ripple(shape(BG,16,LINE)));tile.setClickable(true);tile.setFocusable(true);tile.setContentDescription("学习"+Store.NAMES[slot]);tile.setOnClickListener(v->{Store.learn(index);refresh();});gestureTiles[slot]=tile;
                LinearLayout.LayoutParams tileLp=new LinearLayout.LayoutParams(0,-2,1);if(c==1)tileLp.leftMargin=dp(10);tiles.addView(tile,tileLp);
                Glyph glyph=new Glyph(slot);tile.addView(glyph,new LinearLayout.LayoutParams(dp(30),dp(30)));
                tile.addView(label(Store.NAMES[slot],15,INK,true));gestureStatus[slot]=label("未学习  ·  "+(slot<2?"右键":slot==2?"滚轮上":"滚轮下"),11,MUTED,false);tile.addView(gestureStatus[slot]);
            }
        }
        learning=label("",12,MUTED,false);learning.setMinHeight(dp(34));learning.setPadding(0,dp(12),0,dp(6));gestureCard.addView(learning);
        Button enable=button("启用后台检测",true,this::enableService);gestureCard.addView(enable,new LinearLayout.LayoutParams(-1,dp(46)));
        LinearLayout manage=row();LinearLayout.LayoutParams mlp=new LinearLayout.LayoutParams(-1,dp(42));mlp.topMargin=dp(8);gestureCard.addView(manage,mlp);
        manage.addView(button("取消学习",false,()->{Store.learning=-1;refresh();}),new LinearLayout.LayoutParams(0,-1,1));
        manage.addView(button("重置映射",false,this::resetMappings),new LinearLayout.LayoutParams(0,-1,1));
        legacyControls(gestureCard);
        return scroll(body);
    }
    private View connectionPage(){
        LinearLayout body=col();
        LinearLayout start=col();
        int inset=dp(wide?26:20);
        start.setPadding(inset,inset,inset,inset);
        start.setBackground(shape(0xff202e26,16,0));
        start.addView(label("开始平板标注",wide?32:26,0xffeff5ec,true));
        start.addView(label("spacedesk 显示电脑画面。用手指或笔点击、拖动和调用快捷键。",14,0xffc0d2c3,false));
        Button capture=button("启动透明画布接管",true,this::startCapture);
        capture.setTextColor(0xff152b20);
        capture.setBackground(ripple(shape(0xffc9e997,10,0)));
        addSpaced(start,capture,wide?dp(248):-1,dp(52),16);
        body.addView(start);

        LinearLayout work=wide?row():col();work.setBaselineAligned(false);
        addSpaced(body,work,-1,-2,20);
        LinearLayout pair=card(),controls=card();
        if(wide){
            work.addView(pair,new LinearLayout.LayoutParams(0,-2,1.12f));
            LinearLayout.LayoutParams side=new LinearLayout.LayoutParams(0,-2,1);
            side.leftMargin=dp(16);
            work.addView(controls,side);
        }else{
            work.addView(pair);
            addSpaced(work,controls,-1,-2,12);
        }
        pair.addView(label("USB 连接",20,INK,true));
        pair.addView(label("从电脑接收器获取本次 8 位连接码。",14,MUTED,false));
        code=new EditText(this);
        code.setSingleLine(true);code.setHint("8 位连接码");
        code.setContentDescription("电脑连接码");
        code.setTextSize(21);code.setTextColor(INK);code.setHintTextColor(MUTED);
        code.setPadding(dp(14),0,dp(14),0);code.setBackground(shape(BG,8,LINE));
        code.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        code.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(8)});
        code.setText(Store.prefs(this).getString("token",""));
        addSpaced(pair,code,-1,dp(54),12);
        LinearLayout checks=row();
        addSpaced(pair,checks,-1,dp(48),10);
        checks.addView(button("保存并测试",true,()->{saveCode();CaptureLink.testConnection(this);}),new LinearLayout.LayoutParams(0,-1,1));
        Button test=button("测试右键",false,()->{saveCode();Bridge.send(this,"right");});
        LinearLayout.LayoutParams testSize=new LinearLayout.LayoutParams(0,-1,1);testSize.leftMargin=dp(8);
        checks.addView(test,testSize);
        connection=label("",14,MUTED,false);
        addSpaced(pair,connection,-1,-2,8);
        controls.addView(label("接管设置",20,INK,true));
        permissionState=label("",13,MUTED,false);
        controls.addView(permissionState);
        addSpaced(controls,button("开启悬浮窗权限",false,()->PermissionGuide.showCanvas(this)),-1,dp(48),8);
        addSpaced(controls,button("画面显示方式",false,()->ResolutionConfig.editFit(this)),-1,dp(48),6);
        addSpaced(controls,button("自定义工具条按键",false,()->ButtonMaps.edit(this)),-1,dp(48),6);
        LinearLayout actions=row();
        addSpaced(controls,actions,-1,dp(48),6);
        actions.addView(button("测试滚轮上",false,()->{saveCode();Bridge.send(this,"wheel_up");}),new LinearLayout.LayoutParams(0,-1,1));
        actions.addView(button("测试滚轮下",false,()->{saveCode();Bridge.send(this,"wheel_down");}),new LinearLayout.LayoutParams(0,-1,1));
        return scroll(body);
    }
    private void addSpaced(LinearLayout parent,View child,int width,int height,int margin){
        LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(width,height);
        size.topMargin=dp(margin);
        parent.addView(child,size);
    }
    private void legacyControls(LinearLayout controls){
        overlay=switchRow(controls,"悬浮工具条","在 spacedesk 上轻点右键或滚轮");
        overlay.setOnCheckedChangeListener((v,on)->{if(updating)return;if(on&&!PenService.isConnected()){overlay.setChecked(false);enableService();return;}saveCode();Store.prefs(this).edit().putBoolean("overlay",on).apply();PenService.updateOverlay();});
        forwarding=switchRow(controls,"笔手势转发","仅转发已经学习并能被捕获的手势");
        forwarding.setOnCheckedChangeListener((v,on)->{if(updating)return;saveCode();Store.prefs(this).edit().putBoolean("forward",on).apply();Store.log(on?"手势转发已开启；请在 spacedesk 前台实测":"手势转发已暂停");});
    }
    private View logPage(){
        LinearLayout card=card();LinearLayout title=row();title.setGravity(Gravity.CENTER_VERTICAL);card.addView(title);title.addView(label("检测记录",22,INK,true),new LinearLayout.LayoutParams(0,-2,1));
        title.addView(button("清空",false,()->{Store.clear();refresh();}),new LinearLayout.LayoutParams(dp(72),dp(42)));
        title.addView(button("导出报告",true,()->{Intent send=new Intent(Intent.ACTION_SEND);send.setType("text/plain");send.putExtra(Intent.EXTRA_TEXT,Store.report(this));startActivity(Intent.createChooser(send,"分享检测报告"));}),new LinearLayout.LayoutParams(dp(110),dp(42)));
        card.addView(label("查看 USB、画布接管和可选输入诊断的真实记录。",13,MUTED,false));
        logs=label("",13,INK,false);logs.setTypeface(Typeface.MONOSPACE);logs.setLineSpacing(dp(8),1);logs.setTextIsSelectable(true);logs.setPadding(dp(20),dp(20),dp(20),dp(20));logs.setMinHeight(dp(280));logs.setBackground(shape(BG,16,LINE));LinearLayout.LayoutParams llp=new LinearLayout.LayoutParams(-1,-2);llp.topMargin=dp(20);card.addView(logs,llp);
        return scroll(card);
    }
    private void select(int page){selected=Math.max(0,Math.min(2,page));for(int i=0;i<3;i++){boolean active=i==selected;pages[i].setVisibility(active?View.VISIBLE:View.GONE);tabs[i].setSelected(active);tabs[i].setTextColor(active?INK:MUTED);tabs[i].setBackground(ripple(shape(active?0xffc5dbc9:Color.TRANSPARENT,10,0)));}}
    @Override protected void onSaveInstanceState(Bundle out){super.onSaveInstanceState(out);out.putInt("page",selected);}
    private void enableService(){PermissionGuide.show(this);}
    private void startCapture(){
        saveCode();if(!Store.prefs(this).getString("token","").matches("[0-9]{8}")){Toast.makeText(this,"请先填写 8 位连接码并测试 USB 连接",Toast.LENGTH_LONG).show();return;}
        if(!Settings.canDrawOverlays(this)){PermissionGuide.showCanvas(this);return;}
        if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},401);return;}
        OverlayService.begin(this);
    }
    @Override public void onRequestPermissionsResult(int requestCode,String[] permissions,int[] grantResults){super.onRequestPermissionsResult(requestCode,permissions,grantResults);if(requestCode==401){if(grantResults.length==0||grantResults[0]!=android.content.pm.PackageManager.PERMISSION_GRANTED)Toast.makeText(this,"通知未允许，请用画布上的固定按钮退出接管",Toast.LENGTH_LONG).show();getWindow().getDecorView().post(()->{if(Store.activityVisible)OverlayService.begin(this);});}}
    private void help(){new AlertDialog.Builder(this).setTitle("平板标注流程").setMessage("用 USB 连接电脑。在 VT 工具箱的「平板标注」页连接平板，并填写本次配对码。\n\n允许本应用显示在其他应用上层。启动接管后先在 spacedesk 连接电脑，再点浮钮「开始 / 恢复接管」。画布会自动读取电脑画面的宽高。电脑有多块屏幕时，可以在工具箱指定目标屏幕。\n\n需要操作 spacedesk 时点「暂停接管」。需要时从「画面显示方式」选择等比例或铺满。手指与笔模式下，两指张合可在手势中点滚动。").setPositiveButton("知道了",null).show();}
    private void resetMappings(){new AlertDialog.Builder(this).setTitle("重置所有手势映射？").setMessage("将停止手势转发，小米系统里的笔设置不会改变。").setPositiveButton("重置",(d,w)->{Store.learning=-1;android.content.SharedPreferences.Editor e=Store.prefs(this).edit();for(int i=0;i<4;i++)e.remove("map"+i);e.putBoolean("forward",false).apply();Store.log("已清除映射并停止手势转发");refresh();}).setNegativeButton("保留",null).show();}
    private void saveCode(){Store.prefs(this).edit().putString("token",code.getText().toString().trim()).apply();}
    private void refresh(){
        if(state==null)return;Store.expireLearning();boolean connected=PenService.isConnected();state.setText(connected?"● 后台服务已开启 · 手势兼容性待实测":"○ 后台服务未开启");state.setTextColor(connected?GREEN:MUTED);
        boolean canvasAllowed=Settings.canDrawOverlays(this);permissionState.setText(canvasAllowed?"悬浮窗权限已就绪":"需要允许显示在其他应用上层");permissionState.setTextColor(canvasAllowed?GREEN:MUTED);
        foregroundCount.setText(String.valueOf(Store.foregroundKeys));backgroundCount.setText(String.valueOf(Store.backgroundKeys));
        learning.setText(Store.learning>=0?"正在学习“"+Store.NAMES[Store.learning]+"”…请在 15 秒内做一次手势":"无记录？系统可能未向应用分发该手势。");learning.setTextColor(Store.learning>=0?ACCENT:MUTED);
        for(int i=0;i<4;i++){boolean learned=Store.prefs(this).contains("map"+i),active=Store.learning==i;gestureStatus[i].setText((active?"等待输入":learned?"已学习":"未学习")+"  ·  "+(i<2?"右键":i==2?"滚轮上":"滚轮下"));gestureStatus[i].setTextColor(active?ACCENT:learned?GREEN:MUTED);String tag=active?"active":learned?"learned":"idle";if(!tag.equals(gestureTiles[i].getTag())){gestureTiles[i].setTag(tag);gestureTiles[i].setBackground(ripple(shape(active?SOFT:BG,16,active?ACCENT:LINE)));}}
        penData.setText(Store.lastPen.startsWith("请在")?"等待手写笔输入 · 支持压力与悬浮检测":Store.lastPen);connection.setText(Store.connection);
        String[] lines=Store.logs().split("\n");StringBuilder tail=new StringBuilder();for(int i=Math.max(0,lines.length-12);i<lines.length;i++)if(!lines[i].isEmpty())tail.append(lines[i]).append('\n');logs.setText(tail.length()==0?"还没有检测记录\n\n试一次笔手势，或在“电脑连接”页测试通路。":tail.toString());
        updating=true;overlay.setChecked(Store.prefs(this).getBoolean("overlay",false));forwarding.setChecked(Store.prefs(this).getBoolean("forward",false));updating=false;
    }
    @Override protected void onResume(){super.onResume();Store.activityVisible=true;OverlayService.stop(this);handler.post(tick);}
    @Override protected void onPause(){Store.activityVisible=false;handler.removeCallbacks(tick);super.onPause();}
    @Override public boolean dispatchKeyEvent(KeyEvent e){Store.key(this,e,false);return super.dispatchKeyEvent(e);}
    @Override public boolean dispatchGenericMotionEvent(MotionEvent e){observePen(e);return super.dispatchGenericMotionEvent(e);}
    private void observePen(MotionEvent e){if(e.getPointerCount()==0)return;int tool=e.getToolType(0);if(tool==MotionEvent.TOOL_TYPE_STYLUS||tool==MotionEvent.TOOL_TYPE_ERASER){String action;switch(e.getActionMasked()){case MotionEvent.ACTION_DOWN:action="落笔";break;case MotionEvent.ACTION_UP:action="抬笔";break;case MotionEvent.ACTION_MOVE:action="书写";break;default:action="悬浮 / 其他";}Store.lastPen=String.format(Locale.ROOT,"%s   ·   压力 %.3f   ·   按钮 0x%X",action,e.getPressure(),e.getButtonState());if(penData!=null)penData.setText(Store.lastPen);}}
    private int dp(float n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private LinearLayout col(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
    private LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.HORIZONTAL);return l;}
    private View scroll(View content){ScrollView s=new ScrollView(this);s.setClipToPadding(false);s.setPadding(0,0,0,dp(12));s.setVerticalScrollBarEnabled(false);s.addView(content);return s;}
    private GradientDrawable shape(int color,int radius,int border){GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(radius));if(border!=0)g.setStroke(dp(1),border);return g;}
    private RippleDrawable ripple(GradientDrawable shape){return new RippleDrawable(ColorStateList.valueOf(0x30275d45),shape,null);}
    private LinearLayout card(){LinearLayout l=col();l.setPadding(dp(wide?24:20),dp(16),dp(wide?24:20),dp(16));l.setBackground(shape(0xfffcfdf7,14,LINE));l.setLayoutParams(new LinearLayout.LayoutParams(-1,-2));return l;}
    private TextView label(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);t.setFontFeatureSettings("kern");t.setPadding(0,dp(3),0,dp(3));if(bold)t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));return t;}
    private Button button(String s,boolean primary,Runnable action){Button b=new Button(this);b.setText(s);b.setTextSize(13);b.setAllCaps(false);b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));b.setTextColor(primary?Color.WHITE:ACCENT);b.setMinWidth(0);b.setMinimumWidth(0);b.setMinHeight(0);b.setMinimumHeight(0);b.setPadding(dp(8),0,dp(8),0);b.setStateListAnimator(null);b.setElevation(0);b.setBackground(ripple(shape(primary?ACCENT:SOFT,9,0)));b.setOnClickListener(v->action.run());return b;}
    private TextView metric(LinearLayout parent,String caption){LinearLayout c=col();parent.addView(c,new LinearLayout.LayoutParams(0,-2,1));TextView value=label("0",22,INK,true);c.addView(value);c.addView(label(caption,11,MUTED,false));return value;}
    private Switch switchRow(LinearLayout parent,String title,String hint){LinearLayout box=row();box.setGravity(Gravity.CENTER_VERTICAL);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(18);lp.bottomMargin=dp(18);parent.addView(box,lp);LinearLayout words=col();box.addView(words,new LinearLayout.LayoutParams(0,-2,1));words.addView(label(title,16,INK,true));words.addView(label(hint,12,MUTED,false));Switch sw=new Switch(this);sw.setContentDescription(title);sw.setShowText(false);sw.setThumbTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{ACCENT,0xff9CA5B8}));sw.setTrackTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{0xffB5D5BA,0xffD6DFD3}));box.addView(sw,new LinearLayout.LayoutParams(dp(56),dp(48)));return sw;}
    private final class Glyph extends View {
        final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);final int kind;Glyph(int kind){super(MainActivity.this);this.kind=kind;setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas canvas){super.onDraw(canvas);canvas.save();canvas.scale(getWidth()/40f,getHeight()/40f);p.setColor(kind==4?Color.WHITE:ACCENT);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(2);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);Path pen=new Path();pen.moveTo(13,27);pen.lineTo(25,12);pen.lineTo(29,16);pen.lineTo(17,31);pen.close();canvas.drawPath(pen,p);canvas.drawLine(13,27,12,33,p);if(kind==0){canvas.drawLine(5,19,10,21,p);canvas.drawLine(30,25,35,27,p);}else if(kind==1){canvas.drawCircle(10,11,3,p);canvas.drawCircle(33,29,2,p);}else if(kind==2||kind==3){float a=kind==2?11:30,b=kind==2?6:35;canvas.drawLine(6,a,6,b,p);canvas.drawLine(3,a,6,b,p);canvas.drawLine(9,a,6,b,p);}canvas.restore();}
    }
    private final class Pad extends View {
        final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);final Path path=new Path();int points;
        Pad(){super(MainActivity.this);setBackground(shape(0xffF8F9FD,17,LINE));setClipToOutline(true);setContentDescription("手写笔测试画板");}
        void clear(){path.reset();points=0;invalidate();}
        @Override protected void onDraw(Canvas c){super.onDraw(c);p.setStyle(Paint.Style.FILL);p.setColor(0xffDADEEB);for(int x=dp(20);x<getWidth();x+=dp(24))for(int y=dp(20);y<getHeight();y+=dp(24))c.drawCircle(x,y,dp(.8f),p);p.setColor(ACCENT);p.setStrokeWidth(dp(3));p.setStyle(Paint.Style.STROKE);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);c.drawPath(path,p);if(points==0){p.setStyle(Paint.Style.FILL);p.setColor(0xffA5AED0);p.setTextAlign(Paint.Align.CENTER);p.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));p.setTextSize(dp(22));c.drawText("从这里落笔",getWidth()/2f,getHeight()/2f-dp(2),p);p.setTextSize(dp(12));p.setColor(MUTED);c.drawText("让每一次输入都看得见",getWidth()/2f,getHeight()/2f+dp(26),p);p.setTextAlign(Paint.Align.LEFT);}}
        @Override public boolean onTouchEvent(MotionEvent e){observePen(e);getParent().requestDisallowInterceptTouchEvent(true);if(points>2500)clear();if(e.getActionMasked()==MotionEvent.ACTION_DOWN){path.moveTo(e.getX(),e.getY());points++;}else if(e.getActionMasked()==MotionEvent.ACTION_MOVE){path.lineTo(e.getX(),e.getY());points++;}else if(e.getActionMasked()==MotionEvent.ACTION_UP){performClick();getParent().requestDisallowInterceptTouchEvent(false);}else if(e.getActionMasked()==MotionEvent.ACTION_CANCEL)getParent().requestDisallowInterceptTouchEvent(false);invalidate();return true;}
        @Override public boolean onHoverEvent(MotionEvent e){observePen(e);return true;}
        @Override public boolean performClick(){super.performClick();return true;}
    }
}
