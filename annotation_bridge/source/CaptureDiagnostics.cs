using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Text;

namespace PenBridge {
    // This report contains no connection code, device serial, window title or input text.
    sealed class CaptureDiagnostics {
        readonly object gate = new object();
        readonly Stopwatch clock = Stopwatch.StartNew();
        CanvasSession session;
        Rectangle display;
        bool connected;
        long taps, downs, ups, moves, actions, accepted, observed, errors, outside, sessions, denials;
        string result = "尚未收到画布输入";
        string lastPhase = "", lastStatus = "", lastMessage = "";
        int[] lastPixel;
        long lastAt = -1;
        string denialReason = "", denialMessage = "";
        long denialAt = -1;

        public void Connected(CanvasSession value) {
            lock (gate) { session = value; display = value.Display; connected = true; sessions++; }
        }
        public void Disconnected() { lock (gate) { connected = false; session = null; } }
        public void Denied(string reason, string message) {
            lock (gate) { denials++; denialReason = reason; denialMessage = message; denialAt = clock.ElapsedMilliseconds; }
        }
        public Rectangle? ActiveDisplay { get { lock (gate) { return connected ? (Rectangle?)display : null; } } }

        public string Summary {
            get {
                lock (gate) {
                    return (connected ? "画布已连接 " + display.Width + "×" + display.Height : "画布未连接")
                        + " · 点击 " + taps + " / 按下 " + downs + " / 抬起 " + ups
                        + " · 执行 " + accepted + " / 观察 " + observed + " / 错误 " + errors;
                }
            }
        }

        public void Record(string phase, string status, string message, int[] pixel) {
            lock (gate) {
                if (phase == "keep" || phase == "release") return;
                if (phase == "tap") taps++; else if (phase == "down") downs++; else if (phase == "up") ups++;
                else if (phase == "move") moves++; else if (phase == "action") actions++;
                if (status == "executed") accepted++; else if (status == "observed") observed++;
                else if (status == "error" || status == "denied") errors++; else if (status == "outside") outside++;
                // Hover events must not erase the last click/action result.
                if (phase == "move" && status != "error") return;
                result = phase + " / " + status + " / " + message;
                lastPhase = phase; lastStatus = status; lastMessage = message; lastPixel = pixel;
                lastAt = clock.ElapsedMilliseconds;
            }
        }

        public Dictionary<string, object> SessionState() {
            lock (gate) {
                if (!connected || session == null) return null;
                return new Dictionary<string, object> {
                    { "client", session.ClientVersion }, { "raw", session.Raw },
                    { "screenWidth", session.ScreenWidth }, { "screenHeight", session.ScreenHeight },
                    { "fit", session.Stretch ? "stretch" : "contain" }, { "key", session.Key },
                    { "mapping", session.Mapping }, { "reason", session.Reason }, { "device", session.Device },
                    { "displayWidth", session.Display.Width }, { "displayHeight", session.Display.Height },
                };
            }
        }

        public Dictionary<string, object> LastInput() {
            lock (gate) {
                if (lastAt < 0) return null;
                var value = new Dictionary<string, object> {
                    { "phase", lastPhase }, { "status", lastStatus }, { "message", lastMessage },
                    { "age", clock.ElapsedMilliseconds - lastAt },
                };
                if (lastPixel != null) value["px"] = lastPixel;
                return value;
            }
        }

        public Dictionary<string, object> LastDenial() {
            lock (gate) {
                if (denialAt < 0) return null;
                return new Dictionary<string, object> {
                    { "reason", denialReason }, { "message", denialMessage }, { "age", clock.ElapsedMilliseconds - denialAt }, { "count", denials },
                };
            }
        }

        public string Report() {
            lock (gate) {
                var text = new StringBuilder();
                text.AppendLine("标注助手 0.7.0 · 电脑输入诊断");
                text.AppendLine(Summary);
                text.AppendLine("会话映射：" + (display.IsEmpty ? "尚未确定" : display.ToString())
                    + (session != null ? " · " + session.Reason + " · " + MappingName(session.Mapping) : ""));
                if (session != null)
                    text.AppendLine("平板：" + (session.ClientVersion == "" ? "旧版" : session.ClientVersion)
                        + (session.Raw ? " · 屏幕 " + session.ScreenWidth + "×" + session.ScreenHeight + " · " + (session.Stretch ? "铺满" : "等比例") : " · 平板侧换算坐标"));
                text.AppendLine("收到事件：tap=" + taps + ", down=" + downs + ", up=" + ups + ", move=" + moves + ", action=" + actions + ", 画面外=" + outside + ", 会话=" + sessions);
                text.AppendLine("最近输入：" + result);
                if (denialAt >= 0) text.AppendLine("最近拒绝：" + denialReason + " / " + denialMessage + "（" + ((clock.ElapsedMilliseconds - denialAt) / 1000) + " 秒前，共 " + denials + " 次）");
                text.AppendLine("当前光标：" + CaptureNative.CursorSnapshot());
                text.AppendLine("接收器权限：" + (CaptureNative.Elevated() ? "管理员" : "标准用户"));
                text.AppendLine("Windows 输入结构：" + CaptureNative.InputSize() + " 字节");
                text.AppendLine("「执行」表示 Windows 接受了输入事件；输入测试区的计数才表示窗口实际收到。");
                return text.ToString();
            }
        }

        static string MappingName(string mapping) {
            return mapping == "calibrated" ? "已校准" : mapping == "fit" ? "按平板屏幕自动适配" : "平板侧换算";
        }
    }
}
