using System;
using System.Drawing;
using System.Text;

namespace PenBridge {
    // This report contains no connection code, device serial, window title or input text.
    sealed class CaptureDiagnostics {
        readonly object gate=new object();
        Rectangle display;
        bool connected;
        long taps,downs,ups,moves,actions,accepted,observed,errors;
        string result="尚未收到画布输入";
        public void Connected(Rectangle bounds){lock(gate){display=bounds;connected=true;}}
        public void Disconnected(){lock(gate){connected=false;}}
        public Rectangle? ActiveDisplay {get{lock(gate){return connected?(Rectangle?)display:null;}}}
        public string Summary {get{lock(gate){return (connected?"画布已连接 "+display.Width+"×"+display.Height:"画布未连接")+" · 点击 "+taps+" / 按下 "+downs+" / 抬起 "+ups+" · 接受 "+accepted+" / 观察 "+observed+" / 错误 "+errors;}}}
        public void Record(string phase,string status,string message){lock(gate){
            if(phase=="keep"||phase=="release")return;
            if(phase=="tap")taps++;else if(phase=="down")downs++;else if(phase=="up")ups++;else if(phase=="move")moves++;else if(phase=="action")actions++;
            if(status=="executed")accepted++;else if(status=="observed")observed++;else if(status=="error"||status=="denied")errors++;
            // Hover events must not erase the last click/action result.
            if(phase!="move"||status=="error")result=phase+" / "+status+" / "+message;
        }}
        public string Report(){lock(gate){var text=new StringBuilder();text.AppendLine("标注助手 0.6.1 · 电脑输入诊断");text.AppendLine(Summary);
            text.AppendLine("会话映射："+(display.IsEmpty?"尚未确定":display.ToString()));
            text.AppendLine("收到事件：tap="+taps+", down="+downs+", up="+ups+", move="+moves+", action="+actions);
            text.AppendLine("最近输入："+result);text.AppendLine("当前光标："+CaptureNative.CursorSnapshot());
            text.AppendLine("Windows 输入结构："+CaptureNative.InputSize()+" 字节");
            text.AppendLine("Windows 接受仅代表事件进入输入流，测试区计数才代表测试窗口收到。");return text.ToString();}}
    }
}
