using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace PenBridge {
    sealed class Reply {
        public string status;public string message;public int code;
        public Reply(string status,string message,int code){this.status=status;this.message=message;this.code=code;}
    }
    sealed class BridgeServer : IDisposable {
        readonly string token;readonly Func<bool> armed;readonly Func<string> foreground;readonly Action<string> send;readonly Action<string> log;
        TcpListener listener;Thread thread;volatile bool running;int failures;DateTime blockedUntil=DateTime.MinValue;
        readonly Stopwatch clock=Stopwatch.StartNew();long lastAction=-1000;
        readonly JavaScriptSerializer json=new JavaScriptSerializer {MaxJsonLength=2048,RecursionLimit=8};
        public BridgeServer(string token,Func<bool> armed,Func<string> foreground,Action<string> send,Action<string> log){this.token=token;this.armed=armed;this.foreground=foreground;this.send=send;this.log=log;}
        public static string NewToken(){byte[] b=new byte[4];using(var rng=RandomNumberGenerator.Create())rng.GetBytes(b);return (BitConverter.ToUInt32(b,0)%100000000).ToString("D8");}
        public void Start(int port){listener=new TcpListener(IPAddress.Loopback,port);listener.Start(4);running=true;thread=new Thread(Loop){IsBackground=true};thread.Start();}
        public int Port {get{return ((IPEndPoint)listener.LocalEndpoint).Port;}}
        void Loop(){while(running){try{using(TcpClient c=listener.AcceptTcpClient()){c.ReceiveTimeout=1200;c.SendTimeout=1200;using(NetworkStream stream=c.GetStream()){Handle(stream);}}}catch(SocketException){if(running)log("USB 连接中断，等待下一次请求");}catch(IOException){}catch(ObjectDisposedException){}catch(Exception){if(running)log("忽略了无效请求");}}}
        void Handle(NetworkStream stream){
            Reply reply;
            try {
                var bytes=new List<byte>();int a=-1,b=-1,c=-1;
                while(bytes.Count<4096){int d=stream.ReadByte();if(d<0)throw new IOException();bytes.Add((byte)d);if(a==13&&b==10&&c==13&&d==10)break;a=b;b=c;c=d;}
                string header=Encoding.ASCII.GetString(bytes.ToArray());
                if(!header.EndsWith("\r\n\r\n"))reply=new Reply("error","请求头过长",413);
                else {
                    string[] lines=header.Split(new[]{"\r\n"},StringSplitOptions.None);
                    int length=-1;bool invalid=false;
                    for(int i=1;i<lines.Length;i++) {
                        int colon=lines[i].IndexOf(':');if(colon<0)continue;
                        string name=lines[i].Substring(0,colon).Trim();string value=lines[i].Substring(colon+1).Trim();
                        if(name.Equals("Transfer-Encoding",StringComparison.OrdinalIgnoreCase))invalid=true;
                        if(name.Equals("Content-Length",StringComparison.OrdinalIgnoreCase)){if(length!=-1||!int.TryParse(value,out length))invalid=true;}
                    }
                    if(lines[0]!="POST /action HTTP/1.1"||invalid||length<0||length>2048)reply=new Reply("error","仅接受固定长度的 /action POST",400);
                    else {byte[] body=new byte[length];int pos=0;while(pos<length){int got=stream.Read(body,pos,length-pos);if(got==0)throw new IOException();pos+=got;}reply=Process(Encoding.UTF8.GetString(body));}
                }
            }catch(IOException){return;}catch(Exception){reply=new Reply("error","无效请求",400);}
            byte[] payload=Encoding.UTF8.GetBytes(json.Serialize(new {status=reply.status,message=reply.message}));
            byte[] pre=Encoding.ASCII.GetBytes("HTTP/1.1 "+reply.code+" Response\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: "+payload.Length+"\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n");
            stream.Write(pre,0,pre.Length);stream.Write(payload,0,payload.Length);
        }
        public Reply Process(string body) {
            if(DateTime.UtcNow<blockedUntil)return new Reply("denied","连接码错误次数过多，请等 30 秒",429);
            Dictionary<string,object> request;
            try{request=json.Deserialize<Dictionary<string,object>>(body);}catch{ return new Reply("error","JSON 格式无效",400);}
            if(request==null)return new Reply("error","请求不能为空",400);
            object rawToken;string supplied=request.TryGetValue("token",out rawToken)?rawToken as string:null;
            if(supplied!=token){if(++failures>=5){blockedUntil=DateTime.UtcNow.AddSeconds(30);failures=0;}return new Reply("denied","连接码不匹配，请填写电脑本次连接码",401);}
            failures=0;object rawCommand;string command=request.TryGetValue("command",out rawCommand)?rawCommand as string:null;
            if(command=="ping"){log("平板连接成功");return new Reply("connected","USB 已连接"+(armed()?"；全局控制已开启":"；电脑当前仅观察"),200);}
            if(!Shortcut.Allowed(command))return new Reply("error","不支持的操作",400);
            if(!armed()){log("观察到 "+command+"（未控制鼠标）");return new Reply("observed","已收到；电脑未开启全局控制",200);}
            long now=clock.ElapsedMilliseconds;if(now-lastAction<120)return new Reply("denied","操作过快，本次未执行",429);lastAction=now;
            // Recheck after validation. Windows may still change focus asynchronously.
            if(!armed())return new Reply("denied","全局控制已关闭",409);
            try{send(command);log("Windows 已接受 "+command);return new Reply("executed","Windows 已接受 "+command,200);}catch(Exception ex){string failure=ex is InputRejectedException?ex.Message:"Windows 未接受输入，请检查目标程序权限级别";log(failure);return new Reply("error",failure,500);}
        }
        public void Dispose(){running=false;if(listener!=null)listener.Stop();}
    }
    static class Native {
        [StructLayout(LayoutKind.Sequential)] struct INPUT {public uint type;public INPUTUNION data;}
        [StructLayout(LayoutKind.Explicit)] struct INPUTUNION {[FieldOffset(0)]public MOUSEINPUT mouse;}
        [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT {public int dx,dy;public uint mouseData,flags,time;public UIntPtr extra;}
        [DllImport("user32.dll",SetLastError=true)] static extern uint SendInput(uint n,INPUT[] inputs,int size);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out uint pid);
        public static string ForegroundName(){try{uint pid;GetWindowThreadProcessId(GetForegroundWindow(),out pid);using(Process p=Process.GetProcessById((int)pid))return p.ProcessName;}catch{return "";}}
        public static void Send(string command){
            if(command!="right"&&command!="wheel_up"&&command!="wheel_down"){CaptureNative.Action(command);return;}
            INPUT[] list;
            if(command=="right")list=new[]{Mouse(0x0008,0),Mouse(0x0010,0)};
            else list=new[]{Mouse(0x0800,unchecked((uint)(command=="wheel_up"?120:-120)))};
            uint sent=SendInput((uint)list.Length,list,Marshal.SizeOf(typeof(INPUT)));
            int error=Marshal.GetLastWin32Error();if(sent!=(uint)list.Length){if(command=="right")SendInput(1,new[]{Mouse(0x0010,0)},Marshal.SizeOf(typeof(INPUT)));CaptureNative.CheckAccepted(sent,(uint)list.Length,error);}
        }
        static INPUT Mouse(uint flags,uint data){return new INPUT {type=0,data=new INPUTUNION {mouse=new MOUSEINPUT {flags=flags,mouseData=data}}};}
        public static int InputSize(){return Marshal.SizeOf(typeof(INPUT));}
    }
}
