package cn.field.penbridge;

import android.app.Activity;
import android.app.AlertDialog;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.provider.Settings;
import android.view.accessibility.AccessibilityManager;

/** User-driven special-access setup. Never writes secure settings or app-ops. */
final class PermissionGuide {
    static final String SERVICE_LABEL="标注助手 · 可选按键检测";
    static AlertDialog showCanvas(Activity activity){
        AlertDialog dialog=new AlertDialog.Builder(activity).setTitle("开启悬浮画布权限")
            .setMessage("允许标注助手“显示在其他应用上层”，即可在 spacedesk 画面上显示透明输入层和工具条。\n\n不需要辅助功能或小米笔权限。手指、普通触控笔和手写笔都能输入。\n\n打开系统设置后找到“标注助手”，由你手动允许；返回这里再启动。不同机型也可能将此项称为“悬浮窗”。")
            .setPositiveButton("打开悬浮窗设置",(d,w)->{
                try{activity.startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,Uri.parse("package:"+activity.getPackageName())));}
                catch(android.content.ActivityNotFoundException|SecurityException ex){activity.startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+activity.getPackageName())));}
            }).setNegativeButton("稍后",null).create();dialog.show();return dialog;
    }
    static boolean enabled(Context context){
        AccessibilityManager manager=(AccessibilityManager)context.getSystemService(Context.ACCESSIBILITY_SERVICE);
        if(manager==null)return false;
        for(AccessibilityServiceInfo info:manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)){
            android.content.pm.ServiceInfo service=info.getResolveInfo().serviceInfo;
            if(service.packageName.equals(context.getPackageName())&&service.name.equals(PenService.class.getName()))return true;
        }
        return false;
    }
    static AlertDialog show(Activity activity){
        AlertDialog dialog=new AlertDialog.Builder(activity).setTitle("可选：后台按键检测")
            .setMessage("此服务只用于旧版笔身按键诊断和小工具条，透明画布接管不需要开启。\n\n如果确实需要后台检测，手动开启：\n“"+SERVICE_LABEL+"”。\n\n开关灰色时，部分系统可在本应用信息页右上角更多中“允许受限制的设置”；机型没有该入口时，可直接使用普通悬浮画布。\n\n不读取屏幕内容、不记录键盘文字。")
            .setPositiveButton("打开辅助功能",(d,w)->openService(activity))
            .setNeutralButton("打开应用信息",(d,w)->activity.startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+activity.getPackageName()))))
            .setNegativeButton("稍后",null).create();dialog.show();return dialog;
    }
    private static void openService(Activity activity){
        // AOSP documents this optional details action; OEMs may omit it.
        Intent detail=new Intent("android.settings.ACCESSIBILITY_DETAILS_SETTINGS")
            .putExtra(Intent.EXTRA_COMPONENT_NAME,new ComponentName(activity,PenService.class).flattenToString());
        try{activity.startActivity(detail);}catch(android.content.ActivityNotFoundException|SecurityException ex){activity.startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));}
    }
}
