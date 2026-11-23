package cn.field.penbridge;

import android.app.*;
import android.content.Context;
import android.text.InputType;
import android.widget.*;

final class ResolutionConfig {
    static int width(Context c){return Store.prefs(c).getInt("projection_width",0);}
    static int height(Context c){return Store.prefs(c).getInt("projection_height",0);}
    static boolean stretch(Context c){return Store.prefs(c).getBoolean("projection_stretch",false);}
    static boolean enabled(Context c){return valid(width(c),height(c));}
    static boolean valid(int width,int height){return width>=64&&height>=64&&width<=32768&&height<=32768;}
    static void editFit(Activity activity){
        new AlertDialog.Builder(activity).setTitle("按 spacedesk 的显示方式选择")
            .setSingleChoiceItems(new String[]{"等比例居中（保留黑边）","铺满画面（拉伸）"},stretch(activity)?1:0,(d,index)->{
                Store.prefs(activity).edit().putBoolean("projection_stretch",index==1).apply();
                d.dismiss();
            }).setNegativeButton("取消",null).show();
    }
    static AlertDialog edit(Activity activity){
        LinearLayout form=new LinearLayout(activity);form.setOrientation(LinearLayout.VERTICAL);int padding=Math.round(20*activity.getResources().getDisplayMetrics().density);form.setPadding(padding,padding,padding,padding);
        TextView help=new TextView(activity);help.setText("填写电脑投屏画面的像素分辨率；暂停并重新恢复接管后生效。");form.addView(help);
        TextView widthLabel=new TextView(activity);widthLabel.setText("画面宽度（像素）");form.addView(widthLabel);EditText w=new EditText(activity);w.setSingleLine();w.setInputType(InputType.TYPE_CLASS_NUMBER);w.setHint("例如 1920");w.setContentDescription("投屏画面宽度");if(width(activity)>0)w.setText(String.valueOf(width(activity)));form.addView(w);
        TextView heightLabel=new TextView(activity);heightLabel.setText("画面高度（像素）");form.addView(heightLabel);EditText h=new EditText(activity);h.setSingleLine();h.setInputType(InputType.TYPE_CLASS_NUMBER);h.setHint("例如 1080");h.setContentDescription("投屏画面高度");if(height(activity)>0)h.setText(String.valueOf(height(activity)));form.addView(h);
        RadioGroup fit=new RadioGroup(activity);RadioButton centered=new RadioButton(activity),filled=new RadioButton(activity);centered.setId(android.view.View.generateViewId());filled.setId(android.view.View.generateViewId());centered.setText("等比例居中（保留黑边）");filled.setText("铺满画面（拉伸）");fit.addView(centered);fit.addView(filled);fit.check(stretch(activity)?filled.getId():centered.getId());form.addView(fit);
        TextView note=new TextView(activity);note.setText("按 spacedesk 的实际显示方式选择。自动计算后位置不准，仍可用工具条手动两点校准。");form.addView(note);
        AlertDialog dialog=new AlertDialog.Builder(activity).setTitle("按分辨率自动校准").setView(form).setPositiveButton("保存",null).setNeutralButton("改用手动校准",(d,which)->Store.prefs(activity).edit().remove("projection_width").remove("projection_height").apply()).setNegativeButton("取消",null).create();dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{int rw=0,rh=0;try{rw=Integer.parseInt(w.getText().toString());rh=Integer.parseInt(h.getText().toString());}catch(NumberFormatException ignored){}if(!valid(rw,rh)){w.setError("宽和高必须是 64～32768 的整数");return;}Store.prefs(activity).edit().putInt("projection_width",rw).putInt("projection_height",rh).putBoolean("projection_stretch",fit.getCheckedRadioButtonId()==filled.getId()).apply();dialog.dismiss();});return dialog;
    }
}
