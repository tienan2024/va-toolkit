using System;
using System.Collections.Generic;
using System.Drawing;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.IO;
using System.Text;
using System.Threading;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace PenBridge {
    sealed class InputRejectedException : Exception {
        public InputRejectedException(uint accepted, uint requested, int error)
            : base("Windows 未接受全部输入（" + accepted + "/" + requested + "，错误 " + error + "）；请检查目标权限及桌面状态") { }
    }

    sealed class MonitorOption {
        public string Device; public Rectangle Bounds; public bool Spacedesk; public bool Primary;
        public MonitorOption(string device, Rectangle bounds, bool spacedesk) : this(device, bounds, spacedesk, false) { }
        public MonitorOption(string device, Rectangle bounds, bool spacedesk, bool primary) {
            Device = device; Bounds = bounds; Spacedesk = spacedesk; Primary = primary;
        }
    }

    /// <summary>The monitor a canvas session is mapped to, and why it was chosen.</summary>
    sealed class DisplayChoice {
        public readonly Rectangle Bounds; public readonly string Device; public readonly string Reason;
        public DisplayChoice(Rectangle bounds, string device, string reason) { Bounds = bounds; Device = device ?? ""; Reason = reason ?? ""; }
    }

    static class ScreenMapping {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct DISPLAY_DEVICE {
            public int cb;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string Name;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Description;
            public uint Flags;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Id;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Key;
        }
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool EnumDisplayDevices(string device, uint index, ref DISPLAY_DEVICE value, uint flags);
        [StructLayout(LayoutKind.Sequential)] struct NativeRect { public int Left, Top, Right, Bottom; }
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct MonitorInfo { public int Size; public NativeRect Bounds, Work; public uint Flags; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string Device; }
        delegate bool MonitorCallback(IntPtr monitor, IntPtr dc, IntPtr rect, IntPtr state);
        [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc, IntPtr clip, MonitorCallback callback, IntPtr state);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);

        /// <summary>
        /// Display adapter outputs in Windows order. Remote-desktop and virtual display drivers each add many
        /// entries (one test PC has 32), so the list is read to its end rather than to a fixed count.
        /// </summary>
        static List<DISPLAY_DEVICE> Adapters() {
            var result = new List<DISPLAY_DEVICE>();
            for (uint i = 0; i < 512; i++) {
                var d = new DISPLAY_DEVICE { cb = Marshal.SizeOf(typeof(DISPLAY_DEVICE)) };
                if (!EnumDisplayDevices(null, i, ref d, 0)) break;
                result.Add(d);
            }
            return result;
        }

        static bool HasMonitor(string adapter, out DISPLAY_DEVICE child) {
            child = new DISPLAY_DEVICE { cb = Marshal.SizeOf(typeof(DISPLAY_DEVICE)) };
            return EnumDisplayDevices(adapter, 0, ref child, 0);
        }

        static bool IsSpacedesk(string name) {
            foreach (var d in Adapters()) {
                if (d.Name != name) continue;
                DISPLAY_DEVICE child;
                HasMonitor(name, out child);
                return ((d.Description ?? "") + " " + (child.Description ?? "")).IndexOf("spacedesk", StringComparison.OrdinalIgnoreCase) >= 0;
            }
            return false;
        }

        /// <summary>Whether a spacedesk display adapter is installed, and whether any of its outputs has a monitor.</summary>
        public static bool SpacedeskAdapters(out bool monitorAttached) {
            bool installed = false;
            monitorAttached = false;
            foreach (var d in Adapters()) {
                if ((d.Description ?? "").IndexOf("spacedesk", StringComparison.OrdinalIgnoreCase) < 0) continue;
                installed = true;
                DISPLAY_DEVICE child;
                if (HasMonitor(d.Name, out child)) monitorAttached = true;
            }
            return installed;
        }

        public static List<MonitorOption> Monitors() {
            var result = new List<MonitorOption>();
            EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, (monitor, dc, rect, state) => {
                var info = new MonitorInfo { Size = Marshal.SizeOf(typeof(MonitorInfo)) };
                if (GetMonitorInfo(monitor, ref info)) {
                    var b = info.Bounds;
                    result.Add(new MonitorOption(info.Device, Rectangle.FromLTRB(b.Left, b.Top, b.Right, b.Bottom),
                        IsSpacedesk(info.Device), (info.Flags & 1) != 0));
                }
                return true;
            }, IntPtr.Zero);
            return result;
        }

        public static Rectangle Resolve(int width, int height) { return Choose(Monitors(), width, height, SystemInformation.VirtualScreen); }

        public static DisplayChoice ResolveAutomatic(string selected, int screenWidth, int screenHeight) {
            return ChooseAutomatic(Monitors(), selected, screenWidth, screenHeight);
        }

        /// <summary>
        /// Picks the monitor spacedesk shows. Order: explicit choice, the only spacedesk monitor, the spacedesk
        /// monitor closest to the tablet aspect, the only monitor, then the primary monitor. Windows reports a
        /// duplicated spacedesk display as part of the primary monitor, so the primary is the mirror source.
        /// </summary>
        public static DisplayChoice ChooseAutomatic(List<MonitorOption> monitors, string selected, int screenWidth, int screenHeight) {
            if (!string.IsNullOrEmpty(selected)) {
                var chosen = monitors.Find(s => s.Device == selected);
                if (chosen != null) return new DisplayChoice(chosen.Bounds, chosen.Device, "工具箱指定的屏幕");
                throw new InvalidOperationException("指定屏幕已断开，请在 VA Toolkit重新选择目标屏幕。");
            }
            if (monitors.Count == 0) throw new InvalidOperationException("未读取到 Windows 屏幕，请检查显示设置。");
            var remote = monitors.FindAll(s => s.Spacedesk);
            if (remote.Count == 1) return new DisplayChoice(remote[0].Bounds, remote[0].Device, "spacedesk 屏幕");
            if (remote.Count > 1) {
                if (screenWidth > 0 && screenHeight > 0) {
                    double aspect = Math.Log((double)screenWidth / screenHeight);
                    remote.Sort((a, b) => AspectGap(a.Bounds, aspect).CompareTo(AspectGap(b.Bounds, aspect)));
                    if (AspectGap(remote[1].Bounds, aspect) - AspectGap(remote[0].Bounds, aspect) > 0.02)
                        return new DisplayChoice(remote[0].Bounds, remote[0].Device, "与平板比例一致的 spacedesk 屏幕");
                }
                throw new InvalidOperationException("检测到多块 spacedesk 屏幕。请在 VA Toolkit的「目标屏幕」中选择。");
            }
            if (monitors.Count == 1) return new DisplayChoice(monitors[0].Bounds, monitors[0].Device, "唯一屏幕");
            var primary = monitors.Find(s => s.Primary);
            if (primary != null) return new DisplayChoice(primary.Bounds, primary.Device, "主屏幕（未检测到 spacedesk 扩展屏，按复制模式处理）");
            throw new InvalidOperationException("检测到多块屏幕。请在 VA Toolkit的「目标屏幕」中选择投屏屏幕。");
        }

        static double AspectGap(Rectangle bounds, double aspect) {
            return Math.Abs(Math.Log((double)Math.Max(1, bounds.Width) / Math.Max(1, bounds.Height)) - aspect);
        }

        // Legacy width/height handshake from clients older than 0.6.2.
        public static Rectangle Choose(List<MonitorOption> screens, int width, int height, Rectangle desktop) {
            if (width == 0 && height == 0) {
                var remote = screens.FindAll(s => s.Spacedesk);
                return remote.Count == 1 ? remote[0].Bounds : screens.Count == 1 ? screens[0].Bounds : desktop;
            }
            if (width < 64 || height < 64 || width > 32768 || height > 32768) throw new InvalidOperationException("分辨率无效，请在平板填写电脑投屏画面的宽和高");
            var remoteScreens = screens.FindAll(s => s.Spacedesk);
            if (remoteScreens.Count == 1 && (remoteScreens[0].Bounds.Width != width || remoteScreens[0].Bounds.Height != height) && !(desktop.Width == width && desktop.Height == height))
                throw new InvalidOperationException("填写的分辨率与 spacedesk 不一致；请改为 " + remoteScreens[0].Bounds.Width + "×" + remoteScreens[0].Bounds.Height + "，暂停再恢复接管");
            var matches = screens.FindAll(s => s.Bounds.Width == width && s.Bounds.Height == height);
            var spacedesk = matches.FindAll(s => s.Spacedesk);
            if (spacedesk.Count == 1) return spacedesk[0].Bounds;
            if (matches.Count == 1) return matches[0].Bounds;
            if (desktop.Width == width && desktop.Height == height) return desktop;
            if (matches.Count > 1) throw new InvalidOperationException("多块屏幕分辨率相同，无法唯一定位；请调整投屏分辨率后重连");
            var sizes = new List<string>();
            foreach (var s in screens) { string size = s.Bounds.Width + "×" + s.Bounds.Height; if (!sizes.Contains(size)) sizes.Add(size); }
            throw new InvalidOperationException("未找到 " + width + "×" + height + " 的屏幕；电脑可用：" + string.Join("、", sizes));
        }

        public static void Print() {
            foreach (var s in Monitors()) Console.WriteLine(s.Device + " " + s.Bounds + " spacedesk=" + s.Spacedesk + " primary=" + s.Primary);
            Console.WriteLine("Virtual desktop: " + SystemInformation.VirtualScreen);
            Console.WriteLine("INPUT ABI: " + CaptureNative.InputSize());
            Console.WriteLine("spacedesk viewer: " + SpacedeskProbe.Read());
        }
    }

    /// <summary>
    /// Reads whether a spacedesk viewer is connected to this PC. spacedesk keeps its graphics adapter installed,
    /// but it creates the viewer's monitor and its touch, pen, keyboard, mouse and audio devices (instance IDs
    /// containing DATRONICSOFT) only while a viewer is connected. The Android viewer keeps showing its last frame
    /// after the PC drops the session, so the tablet cannot tell on its own that its picture is stale.
    /// </summary>
    static class SpacedeskProbe {
        const uint CM_GETIDLIST_FILTER_PRESENT = 0x100;
        const int CR_SUCCESS = 0, CR_BUFFER_SMALL = 0x1A;
        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)] static extern int CM_Get_Device_ID_List_SizeW(out uint length, string filter, uint flags);
        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)] static extern int CM_Get_Device_ID_ListW(string filter, char[] buffer, uint length, uint flags);

        /// <summary>"on", "off", or "" when spacedesk is not installed or Windows could not be read.</summary>
        public static string Read() {
            try {
                bool monitor;
                if (!ScreenMapping.SpacedeskAdapters(out monitor)) return "";
                var ids = PresentDevices();
                return ids == null ? "" : Classify(ids, monitor);
            } catch (Exception) { return ""; }
        }

        public static string Classify(IEnumerable<string> presentIds, bool monitorAttached) {
            if (monitorAttached) return "on";
            foreach (var id in presentIds)
                if (id.IndexOf("DATRONICSOFT", StringComparison.OrdinalIgnoreCase) >= 0) return "on";
            return "off";
        }

        static string[] PresentDevices() {
            for (int attempt = 0; attempt < 3; attempt++) {
                uint length;
                if (CM_Get_Device_ID_List_SizeW(out length, null, CM_GETIDLIST_FILTER_PRESENT) != CR_SUCCESS || length == 0) return null;
                var buffer = new char[length];
                int result = CM_Get_Device_ID_ListW(null, buffer, length, CM_GETIDLIST_FILTER_PRESENT);
                if (result == CR_BUFFER_SMALL) continue; // A device arrived between the two calls.
                if (result != CR_SUCCESS) return null;
                return new string(buffer).Split(new[] { '\0' }, StringSplitOptions.RemoveEmptyEntries);
            }
            return null;
        }
    }

    /// <summary>
    /// Follows the spacedesk viewer across checks. "lost" means a viewer was connected during this run and has
    /// been missing for two checks in a row, so a quick re-plug does not count. Without an earlier connection a
    /// missing viewer is only reported ("off"), because some setups may not create the devices the probe reads.
    /// </summary>
    sealed class SpacedeskWatch {
        readonly object gate = new object();
        readonly Action<string> log;
        volatile string state = "";
        volatile bool lost;
        bool seen; int misses;

        public SpacedeskWatch(Action<string> log) { this.log = log ?? (message => { }); }
        public bool Lost { get { return lost; } }
        /// <summary>What the tablet and the toolbox are told: "on", "off", "lost" or "".</summary>
        public string Report { get { return lost ? "lost" : state; } }

        public void Update(string next) {
            string message = null;
            lock (gate) {
                if (next == "on") {
                    if (lost) message = "spacedesk 已重新连接，平板输入恢复执行";
                    seen = true; misses = 0; lost = false;
                } else if (next == "off") {
                    if (seen && ++misses >= 2 && !lost) {
                        lost = true;
                        message = "电脑上的 spacedesk 已断开：平板画面停在旧画面，已暂停执行平板输入";
                    }
                } else {
                    misses = 0; lost = false; // Unknown: never block on a failed check.
                }
                state = next ?? "";
            }
            if (message != null) log(message);
        }
    }

    static class ControlPolicy {
        /// <summary>
        /// auto: execute while a tablet canvas session is active and its spacedesk picture is live.
        /// observe: never execute. control: always execute.
        /// </summary>
        public static bool Armed(string mode, bool session, bool spacedeskLost) {
            return mode == "control" || (mode == "auto" && session && !spacedeskLost);
        }
    }

    static class Shortcut {
        public static bool Parse(string input, out ushort[] keys) {
            keys = null; if (input == null || input.Length > 60) return false;
            string[] parts = input.ToUpperInvariant().Split('+'); if (parts.Length < 1 || parts.Length > 4) return false;
            var result = new List<ushort>(); var seen = new HashSet<string>();
            for (int i = 0; i < parts.Length - 1; i++) {
                string p = parts[i]; if (!seen.Add(p)) return false;
                ushort code = p == "CTRL" ? (ushort)0x11 : p == "ALT" ? (ushort)0x12 : p == "SHIFT" ? (ushort)0x10 : (ushort)0;
                if (code == 0) return false; result.Add(code);
            }
            string last = parts[parts.Length - 1]; ushort key = 0; int n;
            if (last.Length == 1 && ((last[0] >= 'A' && last[0] <= 'Z') || (last[0] >= '0' && last[0] <= '9'))) key = (ushort)last[0];
            else if (last.StartsWith("F") && int.TryParse(last.Substring(1), out n) && n >= 1 && n <= 12) key = (ushort)(0x6f + n);
            else {
                string[] names = { "ENTER", "ESC", "SPACE", "DELETE", "BACKSPACE", "TAB", "UP", "DOWN", "LEFT", "RIGHT", "HOME", "END", "PAGEUP", "PAGEDOWN", "INSERT" };
                ushort[] codes = { 13, 27, 32, 46, 8, 9, 38, 40, 37, 39, 36, 35, 33, 34, 45 };
                int i = Array.IndexOf(names, last); if (i >= 0) key = codes[i];
            }
            if (key == 0) return false; result.Add(key); keys = result.ToArray(); return true;
        }
        public static bool Allowed(string command) {
            ushort[] keys; ushort held; bool up;
            return command == "right" || command == "double" || command == "wheel_up" || command == "wheel_down" || Alias(command) != null
                || (command != null && command.StartsWith("key:") && Parse(command.Substring(4), out keys))
                || Hold(command, out held, out up);
        }
        /// <summary>
        /// "hold:B:wheel_up" scrolls while one letter key is held, e.g. VisionTrain's brush size (B + wheel)
        /// and eraser size (E + wheel). Only single letters A–Z are accepted.
        /// </summary>
        public static bool Hold(string command, out ushort key, out bool up) {
            key = 0; up = false;
            if (command == null || command.Length < 15 || !command.StartsWith("hold:") || command[6] != ':') return false;
            char letter = command[5];
            string wheel = command.Substring(7);
            if (letter < 'A' || letter > 'Z' || (wheel != "wheel_up" && wheel != "wheel_down")) return false;
            key = letter; up = wheel == "wheel_up";
            return true;
        }
        public static string Alias(string command) {
            switch (command) {
                case "key_ctrl_z": return "CTRL+Z"; case "key_ctrl_y": return "CTRL+Y"; case "key_escape": return "ESC";
                case "key_enter": return "ENTER"; case "key_delete": return "DELETE"; case "key_space": return "SPACE";
                default: return null;
            }
        }
    }

    sealed class StrokeEngine {
        readonly Func<bool> permitted; readonly Func<double, double, bool> pointAllowed; readonly Action<string, double, double, string> inject; readonly Func<long> clock;
        string held = ""; long last; readonly object gate = new object();
        public StrokeEngine(Func<bool> permitted, Func<double, double, bool> pointAllowed, Action<string, double, double, string> inject, Func<long> clock) {
            this.permitted = permitted; this.pointAllowed = pointAllowed; this.inject = inject; this.clock = clock;
        }
        public bool Holding { get { lock (gate) return held != ""; } }
        public string Input(string phase, double x, double y, string button) {
            lock (gate) {
                last = clock(); if (phase == "release") { Release(); return "已释放"; }
                if (!permitted()) { Release(); return "电脑仅观察，请在工具箱开启输入控制"; }
                if (phase == "keep") return "画布通道已连接";
                if ((phase != "down" && phase != "move" && phase != "up" && phase != "tap") || double.IsNaN(x) || double.IsInfinity(x) || double.IsNaN(y) || double.IsInfinity(y)
                    || x < 0 || x > 1 || y < 0 || y > 1 || !(button == "left" || button == "right" || button == "middle")) { Release(); return "无效输入，已停止本次笔画"; }
                if (phase == "tap") {
                    Release(); if (!pointAllowed(x, y)) return "屏幕定位未就绪";
                    inject("tap", x, y, button);
                } else if (phase == "down") {
                    Release(); if (!pointAllowed(x, y)) return "屏幕定位未就绪"; held = button;
                    try { inject("down", x, y, button); } catch { Release(); throw; }
                } else if (phase == "move") { inject("move", x, y, held == "" ? button : held); }
                else {
                    if (held == "") return "忽略抬起：本次没有已执行的按下";
                    string was = held; try { inject("up", x, y, was); held = ""; } catch { Release(); throw; }
                }
                return "Windows 已接受 " + phase + "（" + button + "）";
            }
        }
        public void Tick() { lock (gate) { if (held != "" && (!permitted() || clock() - last > 800)) Release(); } }
        public void Release() {
            lock (gate) {
                if (held == "") return; string was = held; held = "";
                try { inject("release", 0, 0, was); } catch { /* Best effort on OS teardown; no down is replayed. */ }
            }
        }
    }

    /// <summary>x = A·u + B·v + C, y = D·u + E·v + F, all in normalized coordinates.</summary>
    sealed class Affine {
        public readonly double A, B, C, D, E, F;
        public Affine(double a, double b, double c, double d, double e, double f) { A = a; B = b; C = c; D = d; E = e; F = f; }
        public void Apply(double u, double v, out double x, out double y) { x = A * u + B * v + C; y = D * u + E * v + F; }
        public static bool TryParse(string[] parts, int start, out Affine value) {
            value = null;
            if (parts.Length != start + 6) return false;
            var n = new double[6];
            for (int i = 0; i < 6; i++) {
                if (!double.TryParse(parts[start + i], NumberStyles.Float, CultureInfo.InvariantCulture, out n[i])
                    || double.IsNaN(n[i]) || double.IsInfinity(n[i]) || Math.Abs(n[i]) > 100) return false;
            }
            if (Math.Abs(n[0] * n[4] - n[1] * n[3]) < 1e-4) return false;
            value = new Affine(n[0], n[1], n[2], n[3], n[4], n[5]);
            return true;
        }
        public override string ToString() {
            return string.Join(" ", new[] { A, B, C, D, E, F }.Select(v => v.ToString("0.#####", CultureInfo.InvariantCulture)));
        }
    }

    /// <summary>One authenticated tablet canvas connection and its coordinate mapping.</summary>
    sealed class CanvasSession {
        public TcpClient Client;
        public string ClientVersion = "";
        public bool Raw, Stretch, StreamMoves;
        public int ScreenWidth, ScreenHeight;
        public Rectangle Display;
        public string Device = "", Reason = "", Key = "";
        public volatile Affine Calibration;
        public string Mapping { get { return Calibration != null ? "calibrated" : Raw ? "fit" : "direct"; } }

        public static string KeyFor(bool raw, int screenWidth, int screenHeight, Rectangle display) {
            return raw ? "raw:" + screenWidth + "x" + screenHeight + ">" + display.Width + "x" + display.Height
                       : "pc:" + display.Width + "x" + display.Height;
        }

        /// <summary>Maps client coordinates to the target monitor. Returns false outside the shown desktop.</summary>
        public bool Map(double u, double v, out double x, out double y) {
            var calibration = Calibration;
            if (calibration != null) calibration.Apply(u, v, out x, out y);
            else if (Raw && !Stretch && ScreenWidth > 0 && ScreenHeight > 0 && Display.Width > 0 && Display.Height > 0) {
                double sw = ScreenWidth, sh = ScreenHeight, dw = Display.Width, dh = Display.Height;
                double scale = Math.Min(sw / dw, sh / dh), w = dw * scale, h = dh * scale;
                x = (u * sw - (sw - w) / 2) / w;
                y = (v * sh - (sh - h) / 2) / h;
            } else { x = u; y = v; }
            const double tolerance = 0.004;
            bool inside = x >= -tolerance && x <= 1 + tolerance && y >= -tolerance && y <= 1 + tolerance;
            x = Math.Max(0, Math.Min(1, x)); y = Math.Max(0, Math.Min(1, y));
            return inside;
        }
    }

    sealed class CaptureServer : IDisposable {
        sealed class EventResult {
            public string Status, Message; public int[] Pixel; public bool Silent;
            public EventResult(string status, string message) { Status = status; Message = message; }
        }

        readonly string token; readonly Func<bool> armed; readonly Func<int, int, Rectangle> resolveDisplay; readonly Action<string> log;
        readonly Func<int, int, DisplayChoice> resolveAutomatic;
        readonly Action<Rectangle, string, double, double, string> pointer;
        readonly Action<string> sendAction;
        readonly Action<Rectangle, string, double, double> positionedAction;
        readonly Func<Point?, string> inputGuard;
        public readonly CaptureDiagnostics Diagnostics = new CaptureDiagnostics();
        readonly StrokeEngine engine; readonly Stopwatch clock = Stopwatch.StartNew(); readonly System.Threading.Timer watchdog;
        readonly object sessionGate = new object(), authGate = new object();
        readonly Dictionary<string, Affine> mappings = new Dictionary<string, Affine>();
        volatile CanvasSession current;
        TcpListener listener; volatile bool running; int failures, handlers; DateTime blockedUntil = DateTime.MinValue;

        /// <summary>While set, taps are reported through CalibrationPoint and never injected.</summary>
        public volatile bool Calibrating;
        public Action<double, double, bool, string> CalibrationPoint;
        /// <summary>Control policy name reported to the tablet: auto, observe or control.</summary>
        public Func<string> Mode = () => "";
        /// <summary>spacedesk viewer state reported to the tablet: on, off, lost, or empty when unknown.</summary>
        public Func<string> Spacedesk = () => "";

        public CaptureServer(string token, Func<bool> armed, Func<int, int, Rectangle> resolveDisplay, Action<string> log,
                             Action<Rectangle, string, double, double, string> pointer = null, Action<string> sendAction = null,
                             Action<Rectangle, string, double, double> positionedAction = null,
                             Func<int, int, DisplayChoice> resolveAutomatic = null, Func<Point?, string> inputGuard = null) {
            this.token = token; this.armed = armed; this.resolveDisplay = resolveDisplay; this.log = log;
            this.resolveAutomatic = resolveAutomatic ?? ((w, h) => new DisplayChoice(resolveDisplay(0, 0), "", "自动"));
            this.pointer = pointer ?? CaptureNative.Pointer;
            this.sendAction = sendAction ?? Native.Send;
            this.positionedAction = positionedAction ?? CaptureNative.PositionedAction;
            this.inputGuard = inputGuard ?? (p => null);
            engine = new StrokeEngine(armed, (x, y) => true, (phase, x, y, button) => this.pointer(ActiveRectangle(), phase, x, y, button), () => clock.ElapsedMilliseconds);
            watchdog = new System.Threading.Timer(s => engine.Tick(), null, 100, 100);
        }

        public void Start(int port = 18767) {
            listener = new TcpListener(IPAddress.Loopback, port); listener.Start(4); running = true;
            new Thread(Loop) { IsBackground = true }.Start();
        }
        public int Port { get { return ((IPEndPoint)listener.LocalEndpoint).Port; } }
        public bool SessionActive { get { return current != null; } }
        public CanvasSession Session { get { return current; } }
        public void Release() { engine.Release(); }
        public void Unlock() { lock (authGate) { failures = 0; blockedUntil = DateTime.MinValue; } }

        /// <summary>Closes the canvas session so the tablet reconnects and resolves the screen again.</summary>
        public void Disconnect() {
            engine.Release();
            var session = current;
            if (session != null) { try { session.Client.Close(); } catch (Exception) { } }
        }

        public void SetMapping(string key, Affine value) {
            lock (mappings) { if (value == null) mappings.Remove(key); else mappings[key] = value; }
            var session = current;
            if (session != null && session.Key == key) session.Calibration = value;
        }

        Rectangle ActiveRectangle() { var session = current; return session == null ? Rectangle.Empty : session.Display; }

        void Loop() {
            while (running) {
                TcpClient client;
                try { client = listener.AcceptTcpClient(); }
                catch (Exception) { if (!running) break; Thread.Sleep(50); continue; }
                if (Interlocked.Increment(ref handlers) > 4) { Interlocked.Decrement(ref handlers); client.Close(); continue; }
                var accepted = client;
                new Thread(() => Handle(accepted)) { IsBackground = true }.Start();
            }
        }

        void Handle(TcpClient client) {
            var holder = new CanvasSession[1];
            try {
                using (client) {
                    client.ReceiveTimeout = 1200; client.SendTimeout = 1000; client.NoDelay = true;
                    using (var stream = client.GetStream()) Serve(client, stream, holder);
                }
            } catch (Exception) {
                if (running && holder[0] != null && current == holder[0]) log("画布连接结束，已释放鼠标按键");
            } finally {
                if (holder[0] != null) EndSession(holder[0]);
                Interlocked.Decrement(ref handlers);
            }
        }

        void BeginSession(CanvasSession session) {
            CanvasSession previous;
            lock (sessionGate) {
                previous = current;
                lock (mappings) { Affine value; session.Calibration = mappings.TryGetValue(session.Key, out value) ? value : null; }
                engine.Release();
                current = session;
            }
            if (previous != null) {
                try { previous.Client.Close(); } catch (Exception) { }
                log("平板重新连接，已关闭旧的画布会话");
            }
            Diagnostics.Connected(session);
        }

        void EndSession(CanvasSession session) {
            bool ended = false;
            lock (sessionGate) {
                if (current == session) { current = null; ended = true; engine.Release(); }
            }
            if (ended) Diagnostics.Disconnected();
        }

        void Serve(TcpClient client, NetworkStream stream, CanvasSession[] holder) {
            // Buffer reads only. A shared read/write BufferedStream would discard pending frames.
            var input = new BufferedStream(stream, 4096);
            var json = new JavaScriptSerializer { MaxJsonLength = 2048, RecursionLimit = 5 };
            var auth = json.Deserialize<Dictionary<string, object>>(ReadLine(input));
            if (auth == null) return;
            lock (authGate) {
                if (DateTime.UtcNow < blockedUntil) {
                    Deny(stream, json, "locked", "配对暂时锁定，请等待 30 秒再试");
                    return;
                }
                object raw;
                bool valid = auth.TryGetValue("token", out raw) && (raw as string) == token;
                if (!valid) {
                    if (++failures >= 5) { blockedUntil = DateTime.UtcNow.AddSeconds(30); failures = 0; }
                    log("平板配对失败：配对码不匹配");
                    Deny(stream, json, "token", "配对码已失效，请在 VA Toolkit点「重新配对」");
                    return;
                }
                failures = 0;
            }
            var session = new CanvasSession {
                Client = client,
                ClientVersion = Text(auth, "client"),
                StreamMoves = Flag(auth, "streamMoves"),
                ScreenWidth = Number(auth, "screenWidth"),
                ScreenHeight = Number(auth, "screenHeight"),
                Stretch = Text(auth, "fit") == "stretch",
            };
            session.Raw = Flag(auth, "raw") && session.ScreenWidth >= 64 && session.ScreenHeight >= 64
                          && session.ScreenWidth <= 32768 && session.ScreenHeight <= 32768;
            try {
                if (Flag(auth, "autoDisplay")) {
                    var choice = resolveAutomatic(session.ScreenWidth, session.ScreenHeight);
                    session.Display = choice.Bounds; session.Device = choice.Device; session.Reason = choice.Reason;
                } else {
                    session.Display = resolveDisplay(Number(auth, "width"), Number(auth, "height"));
                    session.Reason = "平板填写的分辨率";
                }
            } catch (Exception ex) {
                Deny(stream, json, "display", ex.Message);
                log("画布定位失败：" + ex.Message);
                return;
            }
            session.Key = CanvasSession.KeyFor(session.Raw, session.ScreenWidth, session.ScreenHeight, session.Display);
            bool probe = Flag(auth, "probe");
            if (probe) {
                Write(stream, json, ReadyReply(session));
                log("平板连接测试通过：" + session.Display.Width + "×" + session.Display.Height);
                return;
            }
            holder[0] = session;
            BeginSession(session);
            Write(stream, json, ReadyReply(session));
            log("画布已连接：" + session.Display.Width + "×" + session.Display.Height + " · " + session.Reason
                + (session.Raw ? " · 平板 " + session.ScreenWidth + "×" + session.ScreenHeight : "")
                + (session.Calibration != null ? " · 已应用校准" : ""));
            while (running) {
                var data = json.Deserialize<Dictionary<string, object>>(ReadLine(input));
                if (data == null) throw new IOException();
                var result = Process(session, data);
                if (result == null) return; // Superseded by a newer connection from the tablet.
                if (result.Silent) {
                    if (result.Status == "error") return; // Release on disconnect; never send an unsolicited reply.
                    continue;
                }
                var reply = Reply(session, result.Status, result.Message);
                if (result.Pixel != null) reply["px"] = result.Pixel;
                object id;
                if (data.TryGetValue("id", out id) && (id is int || id is long)) reply["id"] = id;
                Write(stream, json, reply);
            }
        }

        EventResult Process(CanvasSession session, Dictionary<string, object> data) {
            lock (sessionGate) {
                if (current != session) return null;
                string phase = Text(data, "phase"), button = Text(data, "button");
                EventResult result;
                try {
                    result = Execute(session, data, phase, button);
                } catch (Exception ex) {
                    engine.Release();
                    result = new EventResult("error", ex is InputRejectedException || ex is ArgumentException ? ex.Message : "输入未执行，请检查电脑接收器");
                }
                result.Silent = session.StreamMoves && phase == "move";
                Diagnostics.Record(phase, result.Status, result.Message, result.Pixel);
                if (phase == "down" || phase == "up" || phase == "tap" || phase == "action" || result.Status == "error")
                    log("收到 " + phase + " → " + result.Message);
                return result;
            }
        }

        EventResult Execute(CanvasSession session, Dictionary<string, object> data, string phase, string button) {
            bool calibrating = Calibrating;
            if (phase != "keep" && phase != "release" && !armed() && Spacedesk() == "lost") {
                engine.Release();
                return new EventResult("observed", "spacedesk 已断开，平板画面不是实时画面，未执行");
            }
            if (phase == "action") {
                engine.Release();
                string command = Text(data, "command");
                if (!Shortcut.Allowed(command)) throw new ArgumentException("无效按钮映射");
                if (calibrating) return new EventResult("calibration", "正在校准，未执行快捷操作");
                if (!armed()) return new EventResult("observed", "电脑仅观察，请在工具箱开启输入控制");
                if (CaptureNative.IsPointerAction(command) && (data.ContainsKey("x") || data.ContainsKey("y"))) {
                    double x, y;
                    if (!session.Map(Coordinate(data, "x"), Coordinate(data, "y"), out x, out y))
                        return new EventResult("outside", "触点在电脑画面之外，未执行");
                    Point target = CaptureNative.Pixel(session.Display, x, y);
                    string blocked = inputGuard(target);
                    if (blocked != null) return new EventResult("error", blocked);
                    positionedAction(session.Display, command, x, y);
                    return new EventResult("executed", "Windows 已接受 " + command) { Pixel = Relative(session, target) };
                }
                string denied = inputGuard(null);
                if (denied != null) return new EventResult("error", denied);
                sendAction(command);
                return new EventResult("executed", "Windows 已接受 " + command);
            }
            if (phase == "keep" || phase == "release") {
                if (phase == "keep" && data.ContainsKey("pressed") && Equals(data["pressed"], false)) engine.Release();
                if (calibrating) { engine.Release(); return new EventResult("calibration", "正在校准：点击电脑画面上的十字中心"); }
                string text = engine.Input(phase, 0, 0, button);
                return new EventResult(armed() ? "ack" : "observed", text);
            }
            double u = Coordinate(data, "x"), v = Coordinate(data, "y");
            if (calibrating) {
                engine.Release();
                if (phase == "tap" || phase == "down") {
                    var callback = CalibrationPoint;
                    if (callback != null) callback(u, v, session.Raw, session.Key);
                    return new EventResult("calibration", "已记录校准点");
                }
                return new EventResult("calibration", "正在校准");
            }
            double px, py;
            bool inside = session.Map(u, v, out px, out py);
            if (!inside && (phase == "down" || phase == "tap")) { engine.Release(); return new EventResult("outside", "触点在电脑画面之外，未执行"); }
            if (!inside && phase == "move" && !engine.Holding) return new EventResult("outside", "悬停在电脑画面之外");
            Point pixel = CaptureNative.Pixel(session.Display, px, py);
            if ((phase == "down" || phase == "tap") && armed()) {
                string blocked = inputGuard(pixel);
                if (blocked != null) { engine.Release(); return new EventResult("error", blocked); }
            }
            string message = engine.Input(phase, px, py, button);
            string status = message.StartsWith("Windows 已接受") ? "executed"
                : message.StartsWith("忽略抬起") ? "ignored"
                : message.StartsWith("无效输入") || message.StartsWith("屏幕定位") ? "error"
                : !armed() ? "observed" : "ack";
            var result = new EventResult(status, message);
            if (phase != "move") result.Pixel = Relative(session, pixel);
            return result;
        }

        static int[] Relative(CanvasSession session, Point pixel) {
            return new[] { pixel.X - session.Display.Left, pixel.Y - session.Display.Top };
        }

        Dictionary<string, object> Reply(CanvasSession session, string status, string message) {
            return new Dictionary<string, object> {
                { "status", status }, { "message", message }, { "streamMoves", session != null && session.StreamMoves },
                { "tap", true }, { "v", 2 }, { "raw", session != null && session.Raw },
                { "control", armed() && !Calibrating }, { "calibrating", Calibrating }, { "mode", Mode() },
                { "spacedesk", Spacedesk() },
            };
        }

        Dictionary<string, object> ReadyReply(CanvasSession session) {
            var reply = Reply(session, "ready", "画布已连接 · " + session.Display.Width + "×" + session.Display.Height);
            reply["displayWidth"] = session.Display.Width;
            reply["displayHeight"] = session.Display.Height;
            reply["mapping"] = session.Mapping;
            return reply;
        }

        void Deny(Stream stream, JavaScriptSerializer json, string reason, string message) {
            Diagnostics.Denied(reason, message);
            var reply = Reply(null, "denied", message);
            reply["reason"] = reason;
            reply["control"] = false;
            Write(stream, json, reply);
        }

        static string Text(Dictionary<string, object> data, string name) {
            object raw; return data.TryGetValue(name, out raw) ? raw as string ?? "" : "";
        }
        static bool Flag(Dictionary<string, object> data, string name) {
            object raw; return data.TryGetValue(name, out raw) && Equals(raw, true);
        }
        static int Number(Dictionary<string, object> data, string name) {
            object raw;
            if (!data.TryGetValue(name, out raw) || !(raw is int || raw is long || raw is decimal || raw is double)) return 0;
            double value = Convert.ToDouble(raw);
            return value >= 0 && value <= 100000 ? (int)Math.Round(value) : 0;
        }
        static double Coordinate(Dictionary<string, object> data, string name) {
            object raw;
            if (!data.TryGetValue(name, out raw) || !(raw is int || raw is long || raw is decimal || raw is double))
                throw new ArgumentException("输入坐标缺失或格式无效");
            double value = Convert.ToDouble(raw);
            if (double.IsNaN(value) || value < 0 || value > 1) throw new ArgumentException("输入坐标超出画面");
            return value;
        }
        static string ReadLine(Stream stream) {
            using (var bytes = new MemoryStream()) {
                int value;
                while ((value = stream.ReadByte()) >= 0 && value != 10) {
                    if (bytes.Length >= 2048) throw new IOException();
                    bytes.WriteByte((byte)value);
                }
                if (value < 0) throw new EndOfStreamException();
                return Encoding.UTF8.GetString(bytes.ToArray());
            }
        }
        static void Write(Stream stream, JavaScriptSerializer json, Dictionary<string, object> reply) {
            byte[] bytes = Encoding.UTF8.GetBytes(json.Serialize(reply) + "\n");
            stream.Write(bytes, 0, bytes.Length);
        }
        public void Dispose() {
            running = false; watchdog.Dispose(); engine.Release();
            var session = current;
            if (session != null) { try { session.Client.Close(); } catch (Exception) { } }
            if (listener != null) listener.Stop();
        }
    }

    static class CaptureNative {
        [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint type; public UNION data; }
        [StructLayout(LayoutKind.Explicit)] struct UNION { [FieldOffset(0)] public MOUSE mouse; [FieldOffset(0)] public KEY key; }
        [StructLayout(LayoutKind.Sequential)] struct MOUSE { public int x, y; public uint data, flags, time; public UIntPtr extra; }
        [StructLayout(LayoutKind.Sequential)] struct KEY { public ushort vk, scan; public uint flags, time; public UIntPtr extra; }
        [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, INPUT[] values, int size);
        [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
        [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr w, uint flags);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
        [DllImport("user32.dll")] static extern bool GetCursorPos(out Point point);
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll", SetLastError = true)] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
        [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
        [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
        [DllImport("advapi32.dll", SetLastError = true)] static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
        [DllImport("advapi32.dll", SetLastError = true)] static extern bool GetTokenInformation(IntPtr token, int infoClass, IntPtr info, int length, out int returned);
        [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthority(IntPtr sid, uint index);
        [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthorityCount(IntPtr sid);

        public static void EnableDpiAwareness() { try { if (SetProcessDpiAwarenessContext(new IntPtr(-4))) return; } catch (EntryPointNotFoundException) { } SetProcessDPIAware(); }
        public static int InputSize() { return Marshal.SizeOf(typeof(INPUT)); }
        public static void CheckAccepted(uint accepted, uint requested, int error) { if (accepted != requested) throw new InputRejectedException(accepted, requested, error); }
        public static Point Pixel(Rectangle screen, double x, double y) {
            return new Point(screen.Left + (int)Math.Round(x * (screen.Width - 1)), screen.Top + (int)Math.Round(y * (screen.Height - 1)));
        }
        public static string CursorSnapshot() { Point p; return GetCursorPos(out p) ? p.ToString() : "不可读"; }
        public static bool TargetAt(Rectangle screen, double x, double y) { return GetAncestor(WindowFromPoint(Pixel(screen, x, y)), 2) == GetForegroundWindow(); }

        // Integrity levels: 0x2000 medium, 0x3000 high, 0x4000 system. -1 = unreadable.
        static int ownIntegrity = int.MinValue;
        static readonly uint OwnPid = (uint)Process.GetCurrentProcess().Id;
        static readonly Dictionary<uint, KeyValuePair<long, int>> integrityCache = new Dictionary<uint, KeyValuePair<long, int>>();
        static readonly Stopwatch integrityClock = Stopwatch.StartNew();

        static int TokenIntegrity(IntPtr process) {
            IntPtr token;
            if (!OpenProcessToken(process, 0x0008, out token)) return -1;
            try {
                int length;
                GetTokenInformation(token, 25, IntPtr.Zero, 0, out length);
                if (length <= 0) return -1;
                IntPtr buffer = Marshal.AllocHGlobal(length);
                try {
                    if (!GetTokenInformation(token, 25, buffer, length, out length)) return -1;
                    IntPtr sid = Marshal.ReadIntPtr(buffer);
                    int count = Marshal.ReadByte(GetSidSubAuthorityCount(sid));
                    return Marshal.ReadInt32(GetSidSubAuthority(sid, (uint)(count - 1)));
                } finally { Marshal.FreeHGlobal(buffer); }
            } finally { CloseHandle(token); }
        }

        public static int OwnIntegrity() {
            if (ownIntegrity == int.MinValue) ownIntegrity = TokenIntegrity(GetCurrentProcess());
            return ownIntegrity;
        }

        public static bool Elevated() { return OwnIntegrity() >= 0x3000; }

        static int ProcessIntegrity(uint pid) {
            lock (integrityCache) {
                KeyValuePair<long, int> cached;
                if (integrityCache.TryGetValue(pid, out cached) && integrityClock.ElapsedMilliseconds - cached.Key < 3000) return cached.Value;
            }
            int level = -1;
            IntPtr process = OpenProcess(0x1000, false, pid);
            if (process != IntPtr.Zero) { try { level = TokenIntegrity(process); } finally { CloseHandle(process); } }
            lock (integrityCache) {
                if (integrityCache.Count > 64) integrityCache.Clear();
                integrityCache[pid] = new KeyValuePair<long, int>(integrityClock.ElapsedMilliseconds, level);
            }
            return level;
        }

        /// <summary>
        /// Windows silently drops SendInput aimed at a window with a higher integrity level (UIPI), and
        /// SendInput still reports success. Returns a user-facing reason when the target window is known to
        /// run at a higher level than this receiver, otherwise null. Unreadable targets are not blocked.
        /// </summary>
        public static string UipiBlock(Point? point) {
            int own = OwnIntegrity();
            if (own < 0 || own >= 0x3000) return null;
            IntPtr window = point.HasValue ? WindowFromPoint(point.Value) : GetForegroundWindow();
            if (window == IntPtr.Zero) return null;
            uint pid;
            GetWindowThreadProcessId(window, out pid);
            if (pid == 0 || pid == OwnPid) return null;
            if (ProcessIntegrity(pid) > own)
                return "目标窗口以管理员身份运行，Windows 拦截了平板输入。请右键 VA Toolkit选择「以管理员身份运行」后重试。";
            return null;
        }

        static uint Flag(string button, bool down) { return button == "right" ? (down ? 8u : 16u) : button == "middle" ? (down ? 32u : 64u) : (down ? 2u : 4u); }
        static INPUT AbsoluteMove(Rectangle screen, double x, double y) {
            Rectangle desktop = SystemInformation.VirtualScreen;
            Point pixel = Pixel(screen, x, y);
            if (!desktop.Contains(pixel)) throw new ArgumentException("电脑显示布局已改变，请在平板点「重连」");
            int nx = (int)Math.Min(65535, Math.Floor((pixel.X - desktop.Left + .5) * 65536.0 / Math.Max(1, desktop.Width)));
            int ny = (int)Math.Min(65535, Math.Floor((pixel.Y - desktop.Top + .5) * 65536.0 / Math.Max(1, desktop.Height)));
            return new INPUT { type = 0, data = new UNION { mouse = new MOUSE { x = nx, y = ny, flags = 0xC001 } } };
        }
        public static void Pointer(Rectangle screen, string phase, double x, double y, string button) {
            uint up = Flag(button, false);
            if (phase == "release") { Emit(new[] { Mouse(up) }); return; }
            INPUT move = AbsoluteMove(screen, x, y);
            if (phase == "move") Emit(new[] { move });
            else if (phase == "tap") EmitClick(new[] { move, Mouse(Flag(button, true)), Mouse(up) }, up);
            else Emit(new[] { move, Mouse(phase == "down" ? Flag(button, true) : up) });
        }
        public static bool IsPointerAction(string command) {
            return command == "right" || command == "double" || command == "wheel_up" || command == "wheel_down"
                || (command != null && command.StartsWith("hold:"));
        }
        static INPUT Wheel(bool up) {
            INPUT wheel = Mouse(0x0800);
            wheel.data.mouse.data = unchecked((uint)(up ? 120 : -120));
            return wheel;
        }
        /// <summary>Key down, one wheel step, key up in a single SendInput; the key is released if that fails.</summary>
        static void HoldWheel(INPUT[] prefix, ushort key, bool up) {
            var inputs = new List<INPUT>(prefix) { Key(key, false), Wheel(up), Key(key, true) };
            try { Emit(inputs.ToArray()); }
            catch { try { Emit(new[] { Key(key, true) }); } catch { } throw; }
        }
        public static void PositionedAction(Rectangle screen, string command, double x, double y) {
            ushort held; bool holdUp;
            if (Shortcut.Hold(command, out held, out holdUp)) { HoldWheel(new[] { AbsoluteMove(screen, x, y) }, held, holdUp); return; }
            var inputs = new List<INPUT> { AbsoluteMove(screen, x, y) };
            uint release = 0;
            if (command == "right") { inputs.Add(Mouse(8)); inputs.Add(Mouse(16)); release = 16; }
            else if (command == "double") { inputs.AddRange(new[] { Mouse(2), Mouse(4), Mouse(2), Mouse(4) }); release = 4; }
            else {
                INPUT wheel = Mouse(0x0800);
                wheel.data.mouse.data = unchecked((uint)(command == "wheel_up" ? 120 : -120));
                inputs.Add(wheel);
            }
            EmitClick(inputs.ToArray(), release);
        }
        static void EmitClick(INPUT[] inputs, uint release) {
            try { Emit(inputs); } catch { if (release != 0) try { Emit(new[] { Mouse(release) }); } catch { } throw; }
        }
        public static void Action(string command) {
            if (command == "double") { EmitClick(new[] { Mouse(2), Mouse(4), Mouse(2), Mouse(4) }, 4); return; }
            ushort held; bool holdUp;
            if (Shortcut.Hold(command, out held, out holdUp)) { HoldWheel(new INPUT[0], held, holdUp); return; }
            string combo = command.StartsWith("key:") ? command.Substring(4) : Shortcut.Alias(command); ushort[] keys;
            if (!Shortcut.Parse(combo, out keys)) throw new ArgumentException();
            var values = new List<INPUT>();
            foreach (ushort k in keys) values.Add(Key(k, false));
            for (int i = keys.Length - 1; i >= 0; i--) values.Add(Key(keys[i], true));
            try { Emit(values.ToArray()); }
            catch { var release = new List<INPUT>(); for (int i = keys.Length - 1; i >= 0; i--) release.Add(Key(keys[i], true)); Emit(release.ToArray()); throw; }
        }
        static INPUT Mouse(uint flags) { return new INPUT { type = 0, data = new UNION { mouse = new MOUSE { flags = flags } } }; }
        static INPUT Key(ushort k, bool up) { return new INPUT { type = 1, data = new UNION { key = new KEY { vk = k, flags = (up ? 2u : 0u) | ((k >= 33 && k <= 46) ? 1u : 0u) } } }; }
        static void Emit(INPUT[] values) {
            uint accepted = SendInput((uint)values.Length, values, Marshal.SizeOf(typeof(INPUT)));
            int error = Marshal.GetLastWin32Error(); CheckAccepted(accepted, (uint)values.Length, error);
        }
    }
}
