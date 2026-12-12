package cn.field.penbridge;

import android.content.Context;
import android.graphics.Color;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Compact pause controls in the toolbox palette. Only this window intercepts touches while paused. */
final class ResumeOverlay extends LinearLayout {
    interface Drag { void move(float dx,float dy); }
    /** Why the canvas paused itself; shown once by the next bubble instead of the general hint. */
    static volatile String note="";

    ResumeOverlay(Context context,Runnable resume,Runnable exit,Drag drag){
        super(context);
        setOrientation(VERTICAL);
        setPadding(dp(8),dp(8),dp(8),dp(6));
        LinearLayout row=new LinearLayout(context);
        row.setOrientation(HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBaselineAligned(false);
        addView(row);
        setBackground(Theme.rect(context,Theme.NAVY,10,Theme.NAVY_3));
        setElevation(dp(6));

        TextView grip=new TextView(context){
            @Override public boolean performClick(){super.performClick();return true;}
        };
        grip.setText("VT");
        grip.setTextColor(Color.WHITE);
        grip.setTextSize(13);
        grip.setGravity(Gravity.CENTER);
        grip.setBackground(Theme.rect(context,Theme.COPPER,7,0));
        grip.setContentDescription("已暂停，拖动浮钮");
        row.addView(grip,new LayoutParams(dp(40),dp(40)));
        grip.setOnTouchListener(new OnTouchListener(){
            float x,y;
            public boolean onTouch(View view,MotionEvent event){
                switch(event.getActionMasked()){
                    case MotionEvent.ACTION_DOWN:
                        x=event.getRawX();y=event.getRawY();
                        break;
                    case MotionEvent.ACTION_MOVE:
                        float nx=event.getRawX(),ny=event.getRawY();
                        drag.move(nx-x,ny-y);x=nx;y=ny;
                        break;
                    case MotionEvent.ACTION_UP:
                        view.performClick();
                        break;
                    default:break;
                }
                return true;
            }
        });
        Button start=Theme.button(context,"恢复接管",true,resume);
        start.setContentDescription("开始 / 恢复接管");
        LayoutParams startSize=new LayoutParams(0,dp(44),1);
        startSize.leftMargin=dp(8);
        row.addView(start,startSize);
        Button stop=Theme.button(context,"退出",false,exit);
        stop.setTextColor(Theme.NAV_TEXT);
        stop.setBackground(Theme.ripple(Theme.rect(context,Theme.NAVY_3,6,0),0x33ffffff));
        stop.setPadding(0,0,0,0);
        LayoutParams size=new LayoutParams(dp(56),dp(44));
        size.leftMargin=dp(6);
        row.addView(stop,size);
        // spacedesk keeps showing its last frame after it loses the stream, which looks connected.
        String reason=note;
        note="";
        boolean paused=!reason.isEmpty();
        TextView hint=Theme.text(context,paused?reason:"画面时钟不走时，先在 spacedesk 重连",paused?12:11,paused?Theme.COPPER_SOFT:Theme.NAV_MUTED,paused);
        hint.setPadding(dp(2),dp(5),0,0);
        hint.setMaxLines(paused?4:2);
        addView(hint);
    }

    private int dp(int value){return Theme.dp(getContext(),value);}
}
