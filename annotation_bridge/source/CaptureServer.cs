using System;
using System.Collections.Generic;
using System.Drawing;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.IO;
using System.Text;
using System.Threading;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace PenBridge {
    sealed class InputRejectedException : Exception {public InputRejectedException(uint accepted,uint requested,int error):base("Windows 未接受全部输入（"+accepted+"/"+requested+"，错误 "+error+"）；请检查目标权限及桌面状态"){} }
    sealed class MonitorOption {
        public string Device;public Rectangle Bounds;public bool Spacedesk;
        public MonitorOption(string device,Rectangle bounds,bool spacedesk){Device=device;Bounds=bounds;Spacedesk=spacedesk;}
    }
    static class ScreenMapping {
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]struct DISPLAY_DEVICE {public int cb;[MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)]public string Name;[MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)]public string Description;public uint Flags;[MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)]public string Id;[MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)]public string Key;}
        [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern bool EnumDisplayDevices(string device,uint index,ref DISPLAY_DEVICE value,uint flags);
        [StructLayout(LayoutKind.Sequential)] struct NativeRect {public int Left,Top,Right,Bottom;}
        [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
        struct MonitorInfo {public int Size;public NativeRect Bounds,Work;public uint Flags;[MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)]public string Device;}
        delegate bool MonitorCallback(IntPtr monitor,IntPtr dc,IntPtr rect,IntPtr state);
        [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc,IntPtr clip,MonitorCallback callback,IntPtr state);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr monitor,ref MonitorInfo info);
        static bool IsSpacedesk(string name){for(uint i=0;i<32;i++){var d=new DISPLAY_DEVICE {cb=Marshal.SizeOf(typeof(DISPLAY_DEVICE))};if(!EnumDisplayDevices(null,i,ref d,0))break;if(d.Name!=name)continue;var child=new DISPLAY_DEVICE {cb=Marshal.SizeOf(typeof(DISPLAY_DEVICE))};EnumDisplayDevices(name,0,ref child,0);return ((d.Description??"")+" "+(child.Description??"")).IndexOf("spacedesk",StringComparison.OrdinalIgnoreCase)>=0;}return false;}
        public static List<MonitorOption> Monitors(){
            var result=new List<MonitorOption>();
            EnumDisplayMonitors(IntPtr.Zero,IntPtr.Zero,(monitor,dc,rect,state)=>{
                var info=new MonitorInfo {Size=Marshal.SizeOf(typeof(MonitorInfo))};
                if(GetMonitorInfo(monitor,ref info)){
                    var b=info.Bounds;
                    result.Add(new MonitorOption(info.Device,Rectangle.FromLTRB(b.Left,b.Top,b.Right,b.Bottom),IsSpacedesk(info.Device)));
                }
                return true;
            },IntPtr.Zero);
            return result;
        }
        public static Rectangle Resolve(int width,int height){return Choose(Monitors(),width,height,SystemInformation.VirtualScreen);}
        public static Rectangle ResolveAutomatic(string selected) {
            var monitors=Monitors();
            if(!string.IsNullOrEmpty(selected)){
                var chosen=monitors.Find(s=>s.Device==selected);
                if(chosen!=null)return chosen.Bounds;
                throw new InvalidOperationException("指定屏幕已断开，请在 VT 工具箱选择投屏屏幕。");
            }
            var remote=monitors.FindAll(s=>s.Spacedesk);
            if(remote.Count==1)return remote[0].Bounds;
            if(monitors.Count==1)return monitors[0].Bounds;
            throw new InvalidOperationException("检测到多块屏幕。请在 VT 工具箱的「目标屏幕」中选择投屏屏幕。");
        }
        public static Rectangle Choose(List<MonitorOption> screens,int width,int height,Rectangle desktop){
            if(width==0&&height==0){var remote=screens.FindAll(s=>s.Spacedesk);return remote.Count==1?remote[0].Bounds:screens.Count==1?screens[0].Bounds:desktop;}
            if(width<64||height<64||width>32768||height>32768)throw new InvalidOperationException("分辨率无效，请在平板填写电脑投屏画面的宽和高");
            var remoteScreens=screens.FindAll(s=>s.Spacedesk);
            if(remoteScreens.Count==1&&(remoteScreens[0].Bounds.Width!=width||remoteScreens[0].Bounds.Height!=height)&&!(desktop.Width==width&&desktop.Height==height))throw new InvalidOperationException("填写的分辨率与 spacedesk 不一致；请改为 "+remoteScreens[0].Bounds.Width+"×"+remoteScreens[0].Bounds.Height+"，暂停再恢复接管");
            var matches=screens.FindAll(s=>s.Bounds.Width==width&&s.Bounds.Height==height);var spacedesk=matches.FindAll(s=>s.Spacedesk);
            if(spacedesk.Count==1)return spacedesk[0].Bounds;
            if(matches.Count==1)return matches[0].Bounds;
            if(desktop.Width==width&&desktop.Height==height)return desktop;
            if(matches.Count>1)throw new InvalidOperationException("多块屏幕分辨率相同，无法唯一定位；请调整投屏分辨率后重连");
            var sizes=new List<string>();foreach(var s in screens){string size=s.Bounds.Width+"×"+s.Bounds.Height;if(!sizes.Contains(size))sizes.Add(size);}
            throw new InvalidOperationException("未找到 "+width+"×"+height+" 的屏幕；电脑可用："+string.Join("、",sizes));
        }
        public static void Print(){foreach(var s in Monitors())Console.WriteLine(s.Device+" "+s.Bounds+" spacedesk="+s.Spacedesk);Console.WriteLine("Virtual desktop: "+SystemInformation.VirtualScreen);Console.WriteLine("INPUT ABI: "+CaptureNative.InputSize());}
    }
    static class Shortcut {
        public static bool Parse(string input,out ushort[] keys){
            keys=null;if(input==null||input.Length>60)return false;string[] parts=input.ToUpperInvariant().Split('+');if(parts.Length<1||parts.Length>4)return false;
            var result=new List<ushort>();var seen=new HashSet<string>();for(int i=0;i<parts.Length-1;i++){string p=parts[i];if(!seen.Add(p))return false;ushort code=p=="CTRL"?(ushort)0x11:p=="ALT"?(ushort)0x12:p=="SHIFT"?(ushort)0x10:(ushort)0;if(code==0)return false;result.Add(code);}
            string last=parts[parts.Length-1];ushort key=0;int n;
            if(last.Length==1&&((last[0]>='A'&&last[0]<='Z')||(last[0]>='0'&&last[0]<='9')))key=(ushort)last[0];
            else if(last.StartsWith("F")&&int.TryParse(last.Substring(1),out n)&&n>=1&&n<=12)key=(ushort)(0x6f+n);
            else {string[] names={"ENTER","ESC","SPACE","DELETE","BACKSPACE","TAB","UP","DOWN","LEFT","RIGHT","HOME","END","PAGEUP","PAGEDOWN","INSERT"};ushort[] codes={13,27,32,46,8,9,38,40,37,39,36,35,33,34,45};int i=Array.IndexOf(names,last);if(i>=0)key=codes[i];}
            if(key==0)return false;result.Add(key);keys=result.ToArray();return true;
        }
        public static bool Allowed(string command){ushort[] keys;return command=="right"||command=="double"||command=="wheel_up"||command=="wheel_down"||Alias(command)!=null||(command!=null&&command.StartsWith("key:")&&Parse(command.Substring(4),out keys));}
        public static string Alias(string command){switch(command){case "key_ctrl_z":return "CTRL+Z";case "key_ctrl_y":return "CTRL+Y";case "key_escape":return "ESC";case "key_enter":return "ENTER";case "key_delete":return "DELETE";case "key_space":return "SPACE";default:return null;}}
    }
    sealed class StrokeEngine {
        readonly Func<bool> permitted;readonly Func<double,double,bool> pointAllowed;readonly Action<string,double,double,string> inject;readonly Func<long> clock;
        string held="";long last;readonly object gate=new object();
        public StrokeEngine(Func<bool> permitted,Func<double,double,bool> pointAllowed,Action<string,double,double,string> inject,Func<long> clock){this.permitted=permitted;this.pointAllowed=pointAllowed;this.inject=inject;this.clock=clock;}
        public string Input(string phase,double x,double y,string button){lock(gate){
            last=clock();if(phase=="release"){Release();return "已释放";}
            if(!permitted()){Release();return "电脑仅观察，请开启全局控制";}
            if(phase=="keep")return "画布通道已连接";
            if((phase!="down"&&phase!="move"&&phase!="up"&&phase!="tap")||double.IsNaN(x)||double.IsInfinity(x)||double.IsNaN(y)||double.IsInfinity(y)||x<0||x>1||y<0||y>1||!(button=="left"||button=="right"||button=="middle")){Release();return "无效输入，已停止本次笔画";}
            if(phase=="tap"){
                Release();if(!pointAllowed(x,y))return "屏幕定位未就绪";
                inject("tap",x,y,button);
            }else if(phase=="down"){
                Release();if(!pointAllowed(x,y))return "屏幕定位未就绪";held=button;
                try{inject("down",x,y,button);}catch{Release();throw;}
            }else if(phase=="move"){inject("move",x,y,held==""?button:held);}
            else {if(held=="")return "忽略抬起：本次没有已执行的按下";string was=held;try{inject("up",x,y,was);held="";}catch{Release();throw;}}
            return "Windows 已接受 "+phase+"（"+button+"）";
        }}
        public void Tick(){lock(gate){if(held!=""&&(!permitted()||clock()-last>800))Release();}}
        public void Release(){lock(gate){if(held=="")return;string was=held;held="";try{inject("release",0,0,was);}catch{/* Best effort on OS teardown; no down is replayed. */}}}
    }
    sealed class CaptureServer : IDisposable {
        readonly string token;readonly Func<bool> armed;readonly Func<int,int,Rectangle> resolveDisplay;readonly Action<string> log;
        readonly Func<Rectangle> resolveAutomatic;
        Rectangle sessionDisplay;
        public readonly CaptureDiagnostics Diagnostics=new CaptureDiagnostics();
        readonly Action<Rectangle,string,double,double,string> pointer;
        readonly Action<string> sendAction;
        readonly Action<Rectangle,string,double,double> positionedAction;
        readonly StrokeEngine engine;readonly Stopwatch clock=Stopwatch.StartNew();readonly System.Threading.Timer watchdog;
        TcpListener listener;TcpClient active;volatile bool running;int failures;DateTime blockedUntil=DateTime.MinValue;
        public CaptureServer(string token,Func<bool> armed,Func<int,int,Rectangle> resolveDisplay,Action<string> log,Action<Rectangle,string,double,double,string> pointer=null,Action<string> sendAction=null,Action<Rectangle,string,double,double> positionedAction=null,Func<Rectangle> resolveAutomatic=null){this.token=token;this.armed=armed;this.resolveDisplay=resolveDisplay;this.resolveAutomatic=resolveAutomatic??(()=>resolveDisplay(0,0));this.log=log;this.pointer=pointer??CaptureNative.Pointer;this.sendAction=sendAction??Native.Send;this.positionedAction=positionedAction??CaptureNative.PositionedAction;engine=new StrokeEngine(armed,(x,y)=>true,(phase,x,y,button)=>this.pointer(sessionDisplay,phase,x,y,button),()=>clock.ElapsedMilliseconds);watchdog=new System.Threading.Timer(s=>engine.Tick(),null,100,100);}
        public void Start(int port=18767){listener=new TcpListener(IPAddress.Loopback,port);listener.Start(2);running=true;new Thread(Loop){IsBackground=true}.Start();}
        public int Port{get{return ((IPEndPoint)listener.LocalEndpoint).Port;}}
        public void Release(){engine.Release();}
        public void Disconnect(){
            engine.Release();
            var connection=active;
            if(connection!=null)connection.Close();
        }
        void Loop(){
            while(running){
                try{
                    using(TcpClient client=listener.AcceptTcpClient()){
                        active=client;
                        if(!running)break;
                        client.ReceiveTimeout=1200;
                        client.SendTimeout=1000;
                        client.NoDelay=true;
                        using(var stream=client.GetStream())Serve(stream);
                    }
                }catch(Exception){
                    if(running&&Diagnostics.ActiveDisplay.HasValue)log("画布连接结束，已释放鼠标按键");
                }finally{
                    engine.Release();
                    Diagnostics.Disconnected();
                    active=null;
                }
            }
        }
        void Serve(NetworkStream stream){
            // Buffer reads only. A shared read/write BufferedStream would discard pending frames.
            var input=new BufferedStream(stream,4096);
            var json=new JavaScriptSerializer {MaxJsonLength=2048,RecursionLimit=5};
            var auth=json.Deserialize<Dictionary<string,object>>(ReadLine(input));
            object raw;
            if(DateTime.UtcNow<blockedUntil){
                Write(stream,json,"denied","配对暂时锁定，请等待 30 秒再试");
                return;
            }
            bool valid=auth!=null&&auth.TryGetValue("token",out raw)&&(raw as string)==token;
            if(!valid){
                if(++failures>=5){blockedUntil=DateTime.UtcNow.AddSeconds(30);failures=0;}
                log("平板配对失败：配对码不匹配");
                Write(stream,json,"denied","配对码不匹配，请填写 VT 工具箱本次显示的 8 位码");
                return;
            }
            failures=0;
            bool streamMoves=auth.ContainsKey("streamMoves")&&Equals(auth["streamMoves"],true);
            try{
                int width=auth.ContainsKey("width")?Convert.ToInt32(auth["width"]):0;
                int height=auth.ContainsKey("height")?Convert.ToInt32(auth["height"]):0;
                sessionDisplay=auth.ContainsKey("autoDisplay")&&Equals(auth["autoDisplay"],true)
                    ?resolveAutomatic():resolveDisplay(width,height);
            }catch(Exception ex){
                Write(stream,json,"denied",ex.Message);
                log("画布定位失败："+ex.Message);
                return;
            }
            Write(stream,json,"ready","画布已连接 · "+sessionDisplay.Width+"×"+sessionDisplay.Height,streamMoves);
            if(auth.ContainsKey("probe")&&Equals(auth["probe"],true)){
                log("平板连接测试通过："+sessionDisplay.Width+"×"+sessionDisplay.Height);
                return;
            }
            Diagnostics.Connected(sessionDisplay);
            log("画布已连接，映射 "+sessionDisplay);
            while(running){
                var data=json.Deserialize<Dictionary<string,object>>(ReadLine(input));
                if(data==null)throw new IOException();
                string phase=data.ContainsKey("phase")?data["phase"] as string:"";
                string button=data.ContainsKey("button")?data["button"] as string:"";
                string status="ack",message;
                try{
                    if(phase=="action"){
                        engine.Release();
                        string command=data.ContainsKey("command")?data["command"] as string:null;
                        if(!Shortcut.Allowed(command))throw new ArgumentException("无效按钮映射");
                        if(!armed()){
                            status="observed";message="电脑仅观察，请开启输入控制";
                        }else{
                            if(CaptureNative.IsPointerAction(command)&&(data.ContainsKey("x")||data.ContainsKey("y"))){
                                double x=Coordinate(data,"x"),y=Coordinate(data,"y");
                                positionedAction(sessionDisplay,command,x,y);
                            }else sendAction(command);
                            status="executed";message="Windows 已接受 "+command;
                        }
                    }else{
                        double x=0,y=0;
                        if(phase!="keep"&&phase!="release"){x=Coordinate(data,"x");y=Coordinate(data,"y");}
                        if(phase=="keep"&&data.ContainsKey("pressed")&&Equals(data["pressed"],false))engine.Release();
                        message=engine.Input(phase,x,y,button);
                        if(message.StartsWith("Windows 已接受"))status="executed";
                        else if(message.StartsWith("忽略抬起"))status="ignored";
                        else if(message.StartsWith("无效输入")||message.StartsWith("屏幕定位"))status="error";
                        else if(!armed())status="observed";
                    }
                }catch(Exception ex){
                    engine.Release();
                    status="error";
                    message=ex is InputRejectedException||ex is ArgumentException?ex.Message:"输入未执行，请检查电脑接收器";
                }
                Diagnostics.Record(phase,status,message);
                if(phase=="down"||phase=="up"||phase=="tap"||phase=="action"||status=="error")
                    log("收到 "+phase+" → "+message);
                if(streamMoves&&phase=="move"){
                    if(status=="error")return; // Release on disconnect; never send an unsolicited ACK.
                    continue;
                }
                Write(stream,json,status,message,streamMoves);
            }
        }
        static double Coordinate(Dictionary<string,object> data,string name){
            object raw;
            if(!data.TryGetValue(name,out raw)||!(raw is int||raw is long||raw is decimal||raw is double))
                throw new ArgumentException("输入坐标缺失或格式无效");
            double value=Convert.ToDouble(raw);
            if(double.IsNaN(value)||value<0||value>1)throw new ArgumentException("输入坐标超出画面");
            return value;
        }
        static string ReadLine(Stream stream){
            using(var bytes=new MemoryStream()){
                int value;
                while((value=stream.ReadByte())>=0&&value!=10){
                    if(bytes.Length>=2048)throw new IOException();
                    bytes.WriteByte((byte)value);
                }
                if(value<0)throw new EndOfStreamException();
                return Encoding.UTF8.GetString(bytes.ToArray());
            }
        }
        void Write(Stream stream,JavaScriptSerializer json,string status,string message,bool streamMoves=false){
            var response=new {status=status,message=message,streamMoves=streamMoves,tap=true,control=armed(),
                              displayWidth=status=="ready"?sessionDisplay.Width:0,displayHeight=status=="ready"?sessionDisplay.Height:0};
            byte[] bytes=Encoding.UTF8.GetBytes(json.Serialize(response)+"\n");
            stream.Write(bytes,0,bytes.Length);
        }
        public void Dispose(){running=false;watchdog.Dispose();engine.Release();if(active!=null)active.Close();if(listener!=null)listener.Stop();}
    }
    static class CaptureNative {
        [StructLayout(LayoutKind.Sequential)]struct INPUT{public uint type;public UNION data;}
        [StructLayout(LayoutKind.Explicit)]struct UNION{[FieldOffset(0)]public MOUSE mouse;[FieldOffset(0)]public KEY key;}
        [StructLayout(LayoutKind.Sequential)]struct MOUSE{public int x,y;public uint data,flags,time;public UIntPtr extra;}
        [StructLayout(LayoutKind.Sequential)]struct KEY{public ushort vk,scan;public uint flags,time;public UIntPtr extra;}
        [DllImport("user32.dll",SetLastError=true)]static extern uint SendInput(uint n,INPUT[] values,int size);
        [DllImport("user32.dll")]static extern IntPtr WindowFromPoint(Point p);
        [DllImport("user32.dll")]static extern IntPtr GetAncestor(IntPtr w,uint flags);
        [DllImport("user32.dll")]static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")]static extern bool GetCursorPos(out Point point);
        [DllImport("user32.dll")]public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll",SetLastError=true)]static extern bool SetProcessDpiAwarenessContext(IntPtr context);
        public static void EnableDpiAwareness(){try{if(SetProcessDpiAwarenessContext(new IntPtr(-4)))return;}catch(EntryPointNotFoundException){}SetProcessDPIAware();}
        public static int InputSize(){return Marshal.SizeOf(typeof(INPUT));}
        public static void CheckAccepted(uint accepted,uint requested,int error){if(accepted!=requested)throw new InputRejectedException(accepted,requested,error);}
        public static Point Pixel(Rectangle screen,double x,double y){return new Point(screen.Left+(int)Math.Round(x*(screen.Width-1)),screen.Top+(int)Math.Round(y*(screen.Height-1)));}
        public static string CursorSnapshot(){Point p;return GetCursorPos(out p)?p.ToString():"不可读";}
        public static bool TargetAt(Rectangle screen,double x,double y){return GetAncestor(WindowFromPoint(Pixel(screen,x,y)),2)==GetForegroundWindow();}
        static uint Flag(string button,bool down){return button=="right"?(down?8u:16u):button=="middle"?(down?32u:64u):(down?2u:4u);}
        static INPUT AbsoluteMove(Rectangle screen,double x,double y){
            Rectangle desktop=SystemInformation.VirtualScreen;
            Point pixel=Pixel(screen,x,y);
            if(!desktop.Contains(pixel))throw new ArgumentException("电脑显示布局已改变，请重连画布");
            int nx=(int)Math.Min(65535,Math.Floor((pixel.X-desktop.Left+.5)*65536.0/Math.Max(1,desktop.Width)));
            int ny=(int)Math.Min(65535,Math.Floor((pixel.Y-desktop.Top+.5)*65536.0/Math.Max(1,desktop.Height)));
            return new INPUT {type=0,data=new UNION {mouse=new MOUSE {x=nx,y=ny,flags=0xC001}}};
        }
        public static void Pointer(Rectangle screen,string phase,double x,double y,string button){
            uint up=Flag(button,false);
            if(phase=="release"){Emit(new[]{Mouse(up)});return;}
            INPUT move=AbsoluteMove(screen,x,y);
            if(phase=="move")Emit(new[]{move});
            else if(phase=="tap")EmitClick(new[]{move,Mouse(Flag(button,true)),Mouse(up)},up);
            else Emit(new[]{move,Mouse(phase=="down"?Flag(button,true):up)});
        }
        public static bool IsPointerAction(string command){
            return command=="right"||command=="double"||command=="wheel_up"||command=="wheel_down";
        }
        public static void PositionedAction(Rectangle screen,string command,double x,double y){
            var inputs=new List<INPUT>{AbsoluteMove(screen,x,y)};
            uint release=0;
            if(command=="right"){inputs.Add(Mouse(8));inputs.Add(Mouse(16));release=16;}
            else if(command=="double"){inputs.AddRange(new[]{Mouse(2),Mouse(4),Mouse(2),Mouse(4)});release=4;}
            else{
                INPUT wheel=Mouse(0x0800);
                wheel.data.mouse.data=unchecked((uint)(command=="wheel_up"?120:-120));
                inputs.Add(wheel);
            }
            EmitClick(inputs.ToArray(),release);
        }
        static void EmitClick(INPUT[] inputs,uint release){
            try{Emit(inputs);}catch{if(release!=0)try{Emit(new[]{Mouse(release)});}catch{}throw;}
        }
        public static void Action(string command){
            if(command=="double"){EmitClick(new[]{Mouse(2),Mouse(4),Mouse(2),Mouse(4)},4);return;}
            string combo=command.StartsWith("key:")?command.Substring(4):Shortcut.Alias(command);ushort[] keys;if(!Shortcut.Parse(combo,out keys))throw new ArgumentException();var values=new List<INPUT>();foreach(ushort k in keys)values.Add(Key(k,false));for(int i=keys.Length-1;i>=0;i--)values.Add(Key(keys[i],true));
            try{Emit(values.ToArray());}catch{var release=new List<INPUT>();for(int i=keys.Length-1;i>=0;i--)release.Add(Key(keys[i],true));Emit(release.ToArray());throw;}
        }
        static INPUT Mouse(uint flags){return new INPUT {type=0,data=new UNION {mouse=new MOUSE {flags=flags}}};}
        static INPUT Key(ushort k,bool up){return new INPUT {type=1,data=new UNION {key=new KEY {vk=k,flags=(up?2u:0u)|((k>=33&&k<=46)?1u:0u)}}};}
        static void Emit(INPUT[] values){uint accepted=SendInput((uint)values.Length,values,Marshal.SizeOf(typeof(INPUT)));int error=Marshal.GetLastWin32Error();CheckAccepted(accepted,(uint)values.Length,error);}
    }
    static class CaptureChecks {
        public static void Run(){var events=new List<string>();bool allowed=true;long now=0;var engine=new StrokeEngine(()=>allowed,(x,y)=>x<.9,(phase,x,y,b)=>events.Add(phase+":"+b),()=>now);
            engine.Input("down",.2,.3,"left");engine.Input("move",.4,.5,"left");engine.Input("up",.5,.6,"left");Require(string.Join(",",events)=="down:left,move:left,up:left");
            events.Clear();engine.Input("down",.2,.3,"right");allowed=false;engine.Tick();Require(events.Count==2&&events[1]=="release:right");
            allowed=true;events.Clear();engine.Input("down",.2,.3,"middle");now=900;engine.Tick();Require(events[1]=="release:middle");
            events.Clear();engine.Input("down",1,.2,"left");Require(events.Count==0);engine.Input("down",double.NaN,.2,"left");Require(events.Count==0);
            ushort[] keys;Require(Shortcut.Parse("CTRL+SHIFT+Z",out keys)&&keys.Length==3);Require(Shortcut.Parse("F12",out keys));Require(!Shortcut.Parse("CTRL+CTRL+Z",out keys));Require(!Shortcut.Parse("rm -rf",out keys));Require(!Shortcut.Allowed("key:WIN+R"));
            Require(engine.Input("up",.2,.3,"left").StartsWith("忽略抬起"));
            Require(CaptureNative.InputSize()==(IntPtr.Size==8?40:28));bool rejected=false;try{CaptureNative.CheckAccepted(0,1,5);}catch(InputRejectedException){rejected=true;}Require(rejected);
            var monitors=new List<MonitorOption>{new MonitorOption("primary",new Rectangle(0,0,1920,1080),false),new MonitorOption("remote",new Rectangle(1920,0,1920,1080),true)};Require(ScreenMapping.Choose(monitors,1920,1080,new Rectangle(0,0,3840,1080)).Left==1920);Require(ScreenMapping.Choose(monitors,3840,1080,new Rectangle(0,0,3840,1080)).Width==3840);
            var negativeScreens=new List<MonitorOption>{new MonitorOption("other",new Rectangle(3200,466,1920,1080),false),new MonitorOption("remote",new Rectangle(-2400,-854,2400,1350),true)};
            Rectangle virtualDesktop=new Rectangle(-2400,-854,7520,2400);
            bool wrongScreenRejected=false;try{ScreenMapping.Choose(negativeScreens,1920,1080,virtualDesktop);}catch(InvalidOperationException ex){wrongScreenRejected=ex.Message.Contains("2400×1350");}Require(wrongScreenRejected);
            Require(ScreenMapping.Choose(negativeScreens,2400,1350,virtualDesktop).Left==-2400);
            Require(CaptureNative.Pixel(negativeScreens[1].Bounds,0,0)==new Point(-2400,-854));Require(CaptureNative.Pixel(negativeScreens[1].Bounds,1,1)==new Point(-1,495));
            string token=BridgeServer.NewToken();using(var server=new CaptureServer(token,()=>false,(w,h)=>new Rectangle(0,0,1920,1080),s=>{})){server.Start(0);using(var client=new TcpClient("127.0.0.1",server.Port)){client.ReceiveTimeout=2000;using(var stream=client.GetStream())using(var reader=new StreamReader(stream,Encoding.UTF8)){var json=new JavaScriptSerializer();byte[] auth=Encoding.UTF8.GetBytes(json.Serialize(new {token=token,width=1920,height=1080})+"\n");stream.Write(auth,0,auth.Length);Require(reader.ReadLine().Contains("ready"));byte[] action=Encoding.UTF8.GetBytes("{\"phase\":\"action\",\"command\":\"key:CTRL+Z\"}\n");stream.Write(action,0,action.Length);Require(reader.ReadLine().Contains("仅观察"));}}}
            Console.WriteLine("PASS: stroke ordering, control-off release, timeout release, no false up success, screen resolution mapping, injection result and ABI checks (injection stubbed).");
            Console.WriteLine("PASS: real canvas TCP authentication and observation response (no input injected).");
        }
        static void Require(bool ok){if(!ok)throw new Exception("Capture validation failed");}
    }
}
