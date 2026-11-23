package cn.field.penbridge;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.widget.*;
import java.util.Locale;

final class ButtonMaps {
    static final int CUSTOM=13;
    static final int[] DEFAULTS={0,1,2,3,4,6};
    static int selection(Context c,int slot){return Math.max(0,Math.min(CUSTOM,Store.prefs(c).getInt("canvas_button_"+slot,DEFAULTS[slot])));}
    static String name(Context c,int slot){int index=selection(c,slot);return index==CUSTOM?Store.prefs(c).getString("canvas_key_"+slot,"未设置快捷键"):CaptureOverlay.TITLES[index];}
    static String command(Context c,int slot){int index=selection(c,slot);return index==CUSTOM?"key:"+Store.prefs(c).getString("canvas_key_"+slot,""):CaptureOverlay.ACTIONS[index];}
    static String normalize(String value){return value.trim().toUpperCase(Locale.ROOT).replace(" ","");}
    static boolean valid(String value){String[] parts=value.split("\\+",-1);if(parts.length>4||parts.length<1)return false;java.util.HashSet<String> modifiers=new java.util.HashSet<>();for(int i=0;i<parts.length-1;i++)if(!(parts[i].equals("CTRL")||parts[i].equals("ALT")||parts[i].equals("SHIFT"))||!modifiers.add(parts[i]))return false;return parts[parts.length-1].matches("[A-Z0-9]|F([1-9]|1[0-2])|ENTER|ESC|SPACE|DELETE|BACKSPACE|TAB|UP|DOWN|LEFT|RIGHT|HOME|END|PAGEUP|PAGEDOWN|INSERT");}
    static AlertDialog edit(Activity activity){
        LinearLayout body=new LinearLayout(activity);body.setOrientation(LinearLayout.VERTICAL);int pad=(int)(20*activity.getResources().getDisplayMetrics().density);body.setPadding(pad,pad,pad,pad);
        TextView intro=new TextView(activity);intro.setText("六个工具条按钮分别配置。自定义键格式：Ctrl+Z、Shift+A、F2、Delete。支持 Ctrl / Alt / Shift + 字母、数字、F1–F12 或常用功能键。\n");body.addView(intro);
        Spinner[] choices=new Spinner[6];EditText[] values=new EditText[6];
        for(int i=0;i<6;i++){TextView title=new TextView(activity);title.setText("按钮 "+(i+1));body.addView(title);LinearLayout row=new LinearLayout(activity);body.addView(row);choices[i]=new Spinner(activity);choices[i].setAdapter(new ArrayAdapter<>(activity,android.R.layout.simple_spinner_dropdown_item,CaptureOverlay.TITLES));choices[i].setSelection(selection(activity,i));row.addView(choices[i],new LinearLayout.LayoutParams(0,-2,1));values[i]=new EditText(activity);values[i].setSingleLine(true);values[i].setText(Store.prefs(activity).getString("canvas_key_"+i,""));values[i].setHint("Ctrl+Z");values[i].setTextSize(14);row.addView(values[i],new LinearLayout.LayoutParams(0,-2,1));}
        ScrollView scroll=new ScrollView(activity);scroll.addView(body);
        AlertDialog dialog=new AlertDialog.Builder(activity).setTitle("自定义工具条按键").setView(scroll).setPositiveButton("保存",null).setNegativeButton("取消",null).create();dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            SharedPreferences.Editor editor=Store.prefs(activity).edit();for(int i=0;i<6;i++){String key=normalize(values[i].getText().toString());int index=choices[i].getSelectedItemPosition();if(index==CUSTOM&&!valid(key)){values[i].setError("例如 Ctrl+Z、F2、Esc；修饰键不能重复");return;}editor.putInt("canvas_button_"+i,index).putString("canvas_key_"+i,key);}editor.apply();Store.log("已保存六个画布按钮映射");dialog.dismiss();}));dialog.show();return dialog;
    }
}
