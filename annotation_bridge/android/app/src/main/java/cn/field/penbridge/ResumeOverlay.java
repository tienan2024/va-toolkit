package cn.field.penbridge;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;

/** Compact pause controls. Only this window intercepts touches while the canvas is paused. */
final class ResumeOverlay extends LinearLayout {
    interface Drag { void move(float dx,float dy); }

    ResumeOverlay(Context context,Runnable resume,Runnable exit,Drag drag){
        super(context);
        setOrientation(HORIZONTAL);
        setGravity(Gravity.CENTER_VERTICAL);
        setPadding(dp(7),dp(8),dp(7),dp(8));
        setBackground(background(0xff232926,14));
        setElevation(dp(4));

        ImageView grip=new ImageView(context){
            @Override public boolean performClick(){super.performClick();return true;}
        };
        grip.setImageResource(R.drawable.ic_pen);
        grip.setPadding(dp(10),dp(10),dp(10),dp(10));
        grip.setContentDescription("已暂停，拖动浮钮");
        addView(grip,new LayoutParams(dp(48),dp(48)));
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
        Button start=button("恢复接管",0xffc9e997,0xff152b20,resume);
        start.setContentDescription("开始 / 恢复接管");
        addView(start,new LayoutParams(0,dp(48),1));
        Button stop=button("退出",0xff39443c,Color.WHITE,exit);
        LayoutParams size=new LayoutParams(dp(48),dp(48));
        size.leftMargin=dp(6);
        addView(stop,size);
    }

    private Button button(String title,int color,int ink,Runnable action){
        Button button=new Button(getContext());
        button.setText(title);button.setAllCaps(false);button.setTextSize(13);
        button.setTextColor(ink);button.setStateListAnimator(null);
        button.setMinHeight(0);button.setMinimumHeight(0);button.setMinWidth(0);button.setMinimumWidth(0);
        button.setPadding(0,0,0,0);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x35000000),background(color,8),null));
        button.setOnClickListener(view->action.run());
        return button;
    }
    private GradientDrawable background(int color,int radius){
        GradientDrawable drawable=new GradientDrawable();
        drawable.setColor(color);drawable.setCornerRadius(dp(radius));
        return drawable;
    }
    private int dp(int value){return Math.round(value*getResources().getDisplayMetrics().density);}
}
