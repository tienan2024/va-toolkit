package cn.field.penbridge;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/**
 * Receives the session pairing code from the VT toolbox over ADB:
 * {@code am broadcast -a cn.field.penbridge.PAIR -n cn.field.penbridge/.PairReceiver --es token NNNNNNNN}.
 * The manifest requires android.permission.DUMP, which only the shell and system hold, so other apps
 * on the tablet cannot replace the code. Result code 1 tells the toolbox the code was stored.
 */
public final class PairReceiver extends BroadcastReceiver {
    static final String ACTION = "cn.field.penbridge.PAIR";

    @Override public void onReceive(Context context, Intent intent) {
        if (intent == null || !ACTION.equals(intent.getAction())) return;
        String token = intent.getStringExtra("token");
        if (token == null || !token.matches("[0-9]{8}")) {
            setResultCode(2);
            setResultData("invalid");
            return;
        }
        boolean changed = Store.saveToken(context, token, true);
        Store.connection = "已通过 USB 自动配对";
        if (changed) {
            Store.log("已通过 USB 从电脑获取新的配对码");
            OverlayService.tokenChanged();
        }
        setResultCode(1);
        setResultData("ok " + BuildConfig.VERSION_CODE);
    }
}
