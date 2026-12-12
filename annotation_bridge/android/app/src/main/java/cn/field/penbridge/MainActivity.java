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
    // Desktop toolbox palette (classic navy and copper), shared through Theme.
    private static final int BG=Theme.PAGE, INK=Theme.INK, MUTED=Theme.MUTED,
            ACCENT=Theme.COPPER, SOFT=Theme.COPPER_SOFT, LINE=Theme.LINE, GREEN=Theme.OK;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable tick=new Runnable(){public void run(){refresh();handler.postDelayed(this,600);}};
    private TextView state,connection,learning,penData,logs,foregroundCount,backgroundCount,permissionState,pairState,notifyState,viewerState,readiness;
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
        // Same frame as the desktop toolbox: navy top navigation, light page, white cards.
        getWindow().setStatusBarColor(Theme.NAVY);getWindow().setNavigationBarColor(BG);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        LinearLayout shell=col();
        shell.setBackgroundColor(BG);
        LinearLayout bar=row();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(Theme.NAVY);
        bar.setPadding(dp(wide?20:12),dp(8),dp(wide?20:12),dp(8));
        shell.addView(bar,new LinearLayout.LayoutParams(-1,dp(60)));
        TextView mark=label("VT",14,Color.WHITE,true);
        mark.setGravity(Gravity.CENTER);mark.setPadding(0,0,0,0);
        mark.setBackground(shape(Theme.COPPER,8,0));
        bar.addView(mark,new LinearLayout.LayoutParams(dp(34),dp(34)));
        TextView brand=label("标注助手",wide?19:17,Color.WHITE,true);
        brand.setPadding(dp(10),0,dp(wide?18:8),0);
        bar.addView(brand);
        String[] names={"输入诊断","电脑连接","检测记录"};
        int[] order={1,0,2};
        for(int page:order){
            tabs[page]=navButton(names[page],()->select(page));
            tabs[page].setContentDescription(names[page]);
            LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(-2,dp(42));
            size.rightMargin=dp(4);
            bar.addView(tabs[page],size);
        }
        bar.addView(new View(this),new LinearLayout.LayoutParams(0,1,1));
        Button helpButton=navButton("使用帮助",this::help);
        bar.addView(helpButton,new LinearLayout.LayoutParams(-2,dp(42)));
        TextView version=label(BuildConfig.VERSION_NAME,12,Theme.NAV_MUTED,false);
        version.setPadding(dp(10),0,0,0);
        bar.addView(version);
        LinearLayout main=col();
        shell.addView(main,new LinearLayout.LayoutParams(-1,0,1));
        main.setPadding(dp(wide?28:14),dp(wide?20:12),dp(wide?28:14),0);
        FrameLayout stack=new FrameLayout(this);
        main.addView(stack,new LinearLayout.LayoutParams(-1,0,1));
        pages[0]=penPage();
        pages[1]=connectionPage();
        pages[2]=logPage();
        for(View page:pages)stack.addView(page,new FrameLayout.LayoutParams(-1,-1));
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
        start.setBackground(shape(Theme.NAVY,8,0));
        start.addView(label("开始平板标注",wide?30:24,Color.WHITE,true));
        start.addView(label("右手用笔点出轮廓，左手按侧边面板完成标注、右键或切换 VT 工具。spacedesk 负责显示电脑画面。",14,Theme.NAV_TEXT,false));
        readiness=label("",14,0xffffe3cf,false);
        addSpaced(start,readiness,-1,-2,8);
        Button capture=button("启动透明画布接管",true,this::startCapture);
        addSpaced(start,capture,wide?dp(248):-1,dp(50),12);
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
        pair.addView(label("电脑配对",20,INK,true));
        pairState=label("",14,MUTED,false);
        pair.addView(pairState);
        pair.addView(label("用数据线连接电脑，在 VT 工具箱打开「平板标注」页，配对码会通过 USB 自动下发。无法使用 USB 下发时，可在下面手动填写工具箱显示的配对码。",13,MUTED,false));
        code=new EditText(this);
        code.setSingleLine(true);code.setHint("8 位配对码（自动填写）");
        code.setContentDescription("电脑配对码");
        code.setTextSize(21);code.setTextColor(INK);code.setHintTextColor(MUTED);
        code.setPadding(dp(14),0,dp(14),0);code.setBackground(shape(BG,8,LINE));
        code.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        code.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(8)});
        code.setText(Store.prefs(this).getString("token",""));
        addSpaced(pair,code,-1,dp(54),12);
        LinearLayout checks=row();
        addSpaced(pair,checks,-1,dp(48),10);
        checks.addView(button("保存并测试",true,()->{saveCode();CaptureLink.testConnection(this);}),new LinearLayout.LayoutParams(0,-1,1));
        connection=label("",14,MUTED,false);
        addSpaced(pair,connection,-1,-2,8);
        controls.addView(label("接管设置",20,INK,true));
        permissionState=label("",13,MUTED,false);
        controls.addView(permissionState);
        notifyState=label("",13,MUTED,false);
        controls.addView(notifyState);
        viewerState=label("",13,MUTED,false);
        controls.addView(viewerState);
        addSpaced(controls,button("开启悬浮窗权限",false,()->PermissionGuide.showCanvas(this)),-1,dp(48),8);
        addSpaced(controls,button("画面显示方式",false,()->ResolutionConfig.editFit(this)),-1,dp(48),6);
        controls.addView(label("接管时长按面板按钮，可以改成其他 VT 快捷键。",12,MUTED,false));
        addSpaced(controls,button("面板按钮恢复默认",false,this::resetPanel),-1,dp(48),6);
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
    /** Top navigation item in the toolbox style: checked items get the lighter navy plate. */
    private void select(int page){selected=Math.max(0,Math.min(2,page));for(int i=0;i<3;i++){boolean active=i==selected;pages[i].setVisibility(active?View.VISIBLE:View.GONE);tabs[i].setSelected(active);tabs[i].setTextColor(active?Color.WHITE:Theme.NAV_TEXT);tabs[i].setTypeface(Typeface.create(active?"sans-serif-medium":"sans-serif",Typeface.NORMAL));tabs[i].setBackground(Theme.ripple(shape(active?Theme.NAVY_3:Color.TRANSPARENT,7,0),0x33ffffff));}}
    private Button navButton(String s,Runnable action){Button b=new Button(this);b.setText(s);b.setTextSize(14);b.setAllCaps(false);b.setTextColor(Theme.NAV_TEXT);b.setMinWidth(0);b.setMinimumWidth(0);b.setMinHeight(0);b.setMinimumHeight(0);b.setPadding(dp(12),0,dp(12),0);b.setStateListAnimator(null);b.setElevation(0);b.setBackground(Theme.ripple(shape(Color.TRANSPARENT,7,0),0x33ffffff));b.setOnClickListener(v->action.run());return b;}
    @Override protected void onSaveInstanceState(Bundle out){super.onSaveInstanceState(out);out.putInt("page",selected);}
    private void enableService(){PermissionGuide.show(this);}
    private void startCapture(){
        saveCode();if(!Store.prefs(this).getString("token","").matches("[0-9]{8}")){Toast.makeText(this,"尚未配对：用 USB 连接电脑并打开 VT 工具箱「平板标注」页，或手动填写配对码",Toast.LENGTH_LONG).show();return;}
        if(!Settings.canDrawOverlays(this)){PermissionGuide.showCanvas(this);return;}
        if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},401);return;}
        OverlayService.begin(this);
    }
    @Override public void onRequestPermissionsResult(int requestCode,String[] permissions,int[] grantResults){super.onRequestPermissionsResult(requestCode,permissions,grantResults);if(requestCode==401){if(grantResults.length==0||grantResults[0]!=android.content.pm.PackageManager.PERMISSION_GRANTED)Toast.makeText(this,"通知未允许，请用画布上的固定按钮退出接管",Toast.LENGTH_LONG).show();getWindow().getDecorView().post(()->{if(Store.activityVisible)OverlayService.begin(this);});}}
    private void help(){new AlertDialog.Builder(this).setTitle("平板标注流程").setMessage(
        "连接\n用数据线连接电脑并允许 USB 调试。电脑打开 VT 工具箱「平板标注」页后，会自动建立通道并下发配对码。点「启动透明画布接管」，在 spacedesk 连好电脑后点浮钮「恢复接管」。\n\n"
        +"双手标注\n右手用笔描轮廓，笔尖点一下就是左键单击，笔悬停时电脑光标跟着笔走。左手按侧边面板：「完成标注」在最后放下的点双击；「右键」「左键」作用在笔尖位置。VisionTrain 2.2 和 2.3 的帮助中，多边形工具左键单击加顶点、右键单击回退一步、在最后一个点双击结束。\n\n"
        +"笔尖只移动光标\n点「笔尖」切换后，笔只移动光标，由左手按「左键」或「右键」落点。\n\n"
        +"手势\n单指为左键；双指轻点为右键；双指张合缩放；双指同向移动拖动画面（VT 用右键拖动）。左手按面板时手掌可能碰到画面：点「手指」切到「仅笔」，单指不再点击，双指仍可缩放和拖动。\n\n"
        +"跟随\n先缩放到合适大小再点「跟随」。第一次会请你点出 VT 图像区的左上角和右下角，长按「跟随」可重新设定。跟随时缩放锁定，放下的点离中心较远时，画面会被拖回图像区中央。\n\n"
        +"VT 快捷键\n面板按 VisionTrain 2.2/2.3 快捷键表：移动 M、矩形 R、旋转矩形 T、圆形 C、多边形 V、画笔 B、橡皮擦 E、全选 Ctrl+A、复制 Ctrl+C、粘贴 Ctrl+V、清空 Ctrl+Shift+C、保存 Ctrl+S、保存并下一张 S、清空并下一张 D；笔刷 ± 为按住 B 或 E 滚动滚轮。两个清空按钮需要连点两次。快捷键发给电脑上当前激活的窗口，先在 VT 画面上点一下。长按按钮可改成其他快捷键。\n\n"
        +"每次点按会出现圆环：绿色已执行，黄色电脑仅观察，灰色在画面之外，红色出错。需要操作 spacedesk 时点「暂停」。").setPositiveButton("知道了",null).show();}
    private void resetPanel(){new AlertDialog.Builder(this).setTitle("面板按钮恢复默认？").setMessage("恢复为 VisionTrain 2.3 的默认快捷键，并清除跟随区域。").setPositiveButton("恢复",(d,w)->{android.content.SharedPreferences p=Store.prefs(this);android.content.SharedPreferences.Editor e=p.edit();for(String key:p.getAll().keySet())if(key.startsWith("panel_cmd_")||key.startsWith("panel_hint_"))e.remove(key);e.remove("follow_region").apply();Store.log("面板按钮已恢复默认");}).setNegativeButton("取消",null).show();}
    private void resetMappings(){new AlertDialog.Builder(this).setTitle("重置所有手势映射？").setMessage("将停止手势转发，小米系统里的笔设置不会改变。").setPositiveButton("重置",(d,w)->{Store.learning=-1;android.content.SharedPreferences.Editor e=Store.prefs(this).edit();for(int i=0;i<4;i++)e.remove("map"+i);e.putBoolean("forward",false).apply();Store.log("已清除映射并停止手势转发");refresh();}).setNegativeButton("保留",null).show();}
    /** Saves a code typed by hand. A blank or partial field never erases the code delivered over USB. */
    private void saveCode(){
        String typed=code.getText().toString().trim();
        if(typed.matches("[0-9]{8}")&&Store.saveToken(this,typed,false))Store.log("已保存手动填写的配对码");
    }
    private void refresh(){
        if(state==null)return;Store.expireLearning();boolean connected=PenService.isConnected();state.setText(connected?"● 后台服务已开启 · 手势兼容性待实测":"○ 后台服务未开启");state.setTextColor(connected?GREEN:MUTED);
        boolean canvasAllowed=Settings.canDrawOverlays(this);permissionState.setText(canvasAllowed?"✓ 悬浮窗权限已就绪":"✗ 需要允许显示在其他应用上层");permissionState.setTextColor(canvasAllowed?GREEN:MUTED);
        boolean notifications=Build.VERSION.SDK_INT<33||checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)==android.content.pm.PackageManager.PERMISSION_GRANTED;
        notifyState.setText(notifications?"✓ 通知已允许（可从通知栏停止接管）":"○ 通知未允许：可用画布上的「退出」按钮停止");notifyState.setTextColor(notifications?GREEN:MUTED);
        boolean viewer=getPackageManager().getLaunchIntentForPackage("ph.spacedesk.beta")!=null;
        viewerState.setText(viewer?"✓ 已安装 spacedesk":"✗ 未安装 spacedesk Android 客户端");viewerState.setTextColor(viewer?GREEN:MUTED);
        String token=Store.prefs(this).getString("token","");
        boolean paired=token.matches("[0-9]{8}");
        if(!code.hasFocus()&&!token.equals(code.getText().toString()))code.setText(token);
        String when=Store.tokenTime(this)>0?new java.text.SimpleDateFormat("HH:mm",Locale.ROOT).format(new java.util.Date(Store.tokenTime(this))):"";
        pairState.setText(!paired?"✗ 尚未配对":Store.tokenFromUsb(this)?"✓ 已通过 USB 自动配对 · "+when:"✓ 已手动填写配对码 · "+when);pairState.setTextColor(paired?GREEN:MUTED);
        StringBuilder missing=new StringBuilder();
        if(!paired)missing.append("电脑配对、");
        if(!canvasAllowed)missing.append("悬浮窗权限、");
        if(!viewer)missing.append("spacedesk、");
        readiness.setText(missing.length()==0?"✓ 准备就绪：点下面的按钮开始":"还需完成："+missing.substring(0,missing.length()-1));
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
    private RippleDrawable ripple(GradientDrawable shape){return new RippleDrawable(ColorStateList.valueOf(0x22b5531c),shape,null);}
    private LinearLayout card(){LinearLayout l=col();l.setPadding(dp(wide?22:18),dp(16),dp(wide?22:18),dp(16));l.setBackground(shape(Theme.CARD,8,LINE));l.setLayoutParams(new LinearLayout.LayoutParams(-1,-2));return l;}
    private TextView label(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);t.setFontFeatureSettings("kern");t.setPadding(0,dp(3),0,dp(3));if(bold)t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));return t;}
    private Button button(String s,boolean primary,Runnable action){Button b=Theme.button(this,s,primary,action);b.setTextSize(13);b.setPadding(dp(10),0,dp(10),0);return b;}
    private TextView metric(LinearLayout parent,String caption){LinearLayout c=col();parent.addView(c,new LinearLayout.LayoutParams(0,-2,1));TextView value=label("0",22,INK,true);c.addView(value);c.addView(label(caption,11,MUTED,false));return value;}
    private Switch switchRow(LinearLayout parent,String title,String hint){LinearLayout box=row();box.setGravity(Gravity.CENTER_VERTICAL);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(18);lp.bottomMargin=dp(18);parent.addView(box,lp);LinearLayout words=col();box.addView(words,new LinearLayout.LayoutParams(0,-2,1));words.addView(label(title,16,INK,true));words.addView(label(hint,12,MUTED,false));Switch sw=new Switch(this);sw.setContentDescription(title);sw.setShowText(false);sw.setThumbTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{ACCENT,0xff9CA5B8}));sw.setTrackTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{0xfff1d8c8,0xffd6dfe9}));box.addView(sw,new LinearLayout.LayoutParams(dp(56),dp(48)));return sw;}
    private final class Glyph extends View {
        final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);final int kind;Glyph(int kind){super(MainActivity.this);this.kind=kind;setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas canvas){super.onDraw(canvas);canvas.save();canvas.scale(getWidth()/40f,getHeight()/40f);p.setColor(kind==4?Color.WHITE:ACCENT);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(2);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);Path pen=new Path();pen.moveTo(13,27);pen.lineTo(25,12);pen.lineTo(29,16);pen.lineTo(17,31);pen.close();canvas.drawPath(pen,p);canvas.drawLine(13,27,12,33,p);if(kind==0){canvas.drawLine(5,19,10,21,p);canvas.drawLine(30,25,35,27,p);}else if(kind==1){canvas.drawCircle(10,11,3,p);canvas.drawCircle(33,29,2,p);}else if(kind==2||kind==3){float a=kind==2?11:30,b=kind==2?6:35;canvas.drawLine(6,a,6,b,p);canvas.drawLine(3,a,6,b,p);canvas.drawLine(9,a,6,b,p);}canvas.restore();}
    }
    private final class Pad extends View {
        final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);final Path path=new Path();int points;
        Pad(){super(MainActivity.this);setBackground(shape(Theme.CARD,8,LINE));setClipToOutline(true);setContentDescription("手写笔测试画板");}
        void clear(){path.reset();points=0;invalidate();}
        @Override protected void onDraw(Canvas c){super.onDraw(c);p.setStyle(Paint.Style.FILL);p.setColor(0xffDADEEB);for(int x=dp(20);x<getWidth();x+=dp(24))for(int y=dp(20);y<getHeight();y+=dp(24))c.drawCircle(x,y,dp(.8f),p);p.setColor(ACCENT);p.setStrokeWidth(dp(3));p.setStyle(Paint.Style.STROKE);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);c.drawPath(path,p);if(points==0){p.setStyle(Paint.Style.FILL);p.setColor(0xffA5AED0);p.setTextAlign(Paint.Align.CENTER);p.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));p.setTextSize(dp(22));c.drawText("从这里落笔",getWidth()/2f,getHeight()/2f-dp(2),p);p.setTextSize(dp(12));p.setColor(MUTED);c.drawText("让每一次输入都看得见",getWidth()/2f,getHeight()/2f+dp(26),p);p.setTextAlign(Paint.Align.LEFT);}}
        @Override public boolean onTouchEvent(MotionEvent e){observePen(e);getParent().requestDisallowInterceptTouchEvent(true);if(points>2500)clear();if(e.getActionMasked()==MotionEvent.ACTION_DOWN){path.moveTo(e.getX(),e.getY());points++;}else if(e.getActionMasked()==MotionEvent.ACTION_MOVE){path.lineTo(e.getX(),e.getY());points++;}else if(e.getActionMasked()==MotionEvent.ACTION_UP){performClick();getParent().requestDisallowInterceptTouchEvent(false);}else if(e.getActionMasked()==MotionEvent.ACTION_CANCEL)getParent().requestDisallowInterceptTouchEvent(false);invalidate();return true;}
        @Override public boolean onHoverEvent(MotionEvent e){observePen(e);return true;}
        @Override public boolean performClick(){super.performClick();return true;}
    }
}
