using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Web.Script.Serialization;

namespace PenBridge {
    /// <summary>
    /// Self-test for AnnotationHost.exe --selftest. Injection is replaced by recorders, so no mouse or
    /// keyboard input reaches Windows. TCP checks use a real loopback listener on a free port.
    /// </summary>
    static class ReceiverChecks {
        public static int Run() {
            try {
                Strokes();
                Shortcuts();
                Screens();
                Mapping();
                Spacedesk();
                Canvas();
                Console.WriteLine("PASS: stroke ordering, release rules, shortcuts, input ABI.");
                Console.WriteLine("PASS: spacedesk viewer probe, lost/reconnect tracking, control policy.");
                Console.WriteLine("PASS: screen choice (selected, spacedesk, aspect, duplicate/primary fallback) and coordinate mapping.");
                Console.WriteLine("PASS: loopback canvas protocol: probe, token denial, observe/auto/control, raw mapping, calibration capture, outside taps, takeover.");
                return 0;
            } catch (Exception ex) {
                Console.WriteLine("FAIL: " + ex.Message);
                Console.WriteLine(ex.StackTrace);
                return 1;
            }
        }

        static void Require(bool ok, string what) { if (!ok) throw new Exception(what); }

        static void Strokes() {
            var events = new List<string>(); bool allowed = true; long now = 0;
            var engine = new StrokeEngine(() => allowed, (x, y) => x < .9, (phase, x, y, b) => events.Add(phase + ":" + b), () => now);
            engine.Input("down", .2, .3, "left"); engine.Input("move", .4, .5, "left"); engine.Input("up", .5, .6, "left");
            Require(string.Join(",", events) == "down:left,move:left,up:left", "stroke order");
            events.Clear(); engine.Input("down", .2, .3, "right"); allowed = false; engine.Tick();
            Require(events.Count == 2 && events[1] == "release:right", "release when control turns off");
            allowed = true; events.Clear(); engine.Input("down", .2, .3, "middle"); now = 900; engine.Tick();
            Require(events[1] == "release:middle", "release after 800 ms without input");
            events.Clear(); engine.Input("down", 1, .2, "left"); Require(events.Count == 0, "point guard");
            engine.Input("down", double.NaN, .2, "left"); Require(events.Count == 0, "NaN rejected");
            Require(engine.Input("up", .2, .3, "left").StartsWith("忽略抬起"), "orphan up ignored");
            Require(CaptureNative.InputSize() == (IntPtr.Size == 8 ? 40 : 28), "INPUT size");
            bool rejected = false; try { CaptureNative.CheckAccepted(0, 1, 5); } catch (InputRejectedException) { rejected = true; }
            Require(rejected, "partial SendInput reported");
        }

        static void Shortcuts() {
            ushort[] keys;
            Require(Shortcut.Parse("CTRL+SHIFT+Z", out keys) && keys.Length == 3, "Ctrl+Shift+Z");
            Require(Shortcut.Parse("F12", out keys), "F12");
            Require(!Shortcut.Parse("CTRL+CTRL+Z", out keys), "duplicate modifier");
            Require(!Shortcut.Parse("rm -rf", out keys), "text rejected");
            Require(!Shortcut.Allowed("key:WIN+R"), "Win key rejected");
            ushort held; bool up;
            Require(Shortcut.Hold("hold:B:wheel_up", out held, out up) && held == 'B' && up, "brush size: B + wheel up");
            Require(Shortcut.Hold("hold:E:wheel_down", out held, out up) && held == 'E' && !up, "eraser size: E + wheel down");
            Require(!Shortcut.Allowed("hold:b:wheel_up") && !Shortcut.Allowed("hold:B:click") && !Shortcut.Allowed("hold:BB:wheel_up"), "hold rejects other forms");
            Require(CaptureNative.IsPointerAction("hold:B:wheel_up"), "hold is positioned");
        }

        static void Screens() {
            var desktop = new Rectangle(0, 0, 3840, 1080);
            var pair = new List<MonitorOption> {
                new MonitorOption("primary", new Rectangle(0, 0, 1920, 1080), false, true),
                new MonitorOption("remote", new Rectangle(1920, 0, 1920, 1080), true, false),
            };
            Require(ScreenMapping.Choose(pair, 1920, 1080, desktop).Left == 1920, "legacy spacedesk match");
            Require(ScreenMapping.Choose(pair, 3840, 1080, desktop).Width == 3840, "legacy desktop match");
            var negative = new List<MonitorOption> {
                new MonitorOption("other", new Rectangle(3200, 466, 1920, 1080), false),
                new MonitorOption("remote", new Rectangle(-2400, -854, 2400, 1350), true),
            };
            bool wrong = false;
            try { ScreenMapping.Choose(negative, 1920, 1080, new Rectangle(-2400, -854, 7520, 2400)); }
            catch (InvalidOperationException ex) { wrong = ex.Message.Contains("2400×1350"); }
            Require(wrong, "legacy wrong size names spacedesk size");
            Require(CaptureNative.Pixel(negative[1].Bounds, 0, 0) == new Point(-2400, -854), "pixel origin");
            Require(CaptureNative.Pixel(negative[1].Bounds, 1, 1) == new Point(-1, 495), "pixel corner");

            Require(ScreenMapping.ChooseAutomatic(pair, "", 0, 0).Device == "remote", "auto picks spacedesk");
            Require(ScreenMapping.ChooseAutomatic(pair, "primary", 0, 0).Device == "primary", "explicit choice wins");
            Require(Throws(() => ScreenMapping.ChooseAutomatic(pair, "gone", 0, 0)), "missing choice reported");
            var mirrored = new List<MonitorOption> {
                new MonitorOption("main", new Rectangle(0, 0, 2560, 1440), false, true),
                new MonitorOption("virtual", new Rectangle(-1920, 0, 1920, 1080), false, false),
            };
            var duplicate = ScreenMapping.ChooseAutomatic(mirrored, "", 3200, 2000);
            Require(duplicate.Device == "main" && duplicate.Reason.Contains("主屏幕"), "duplicate mode uses primary");
            var tablets = new List<MonitorOption> {
                new MonitorOption("wide", new Rectangle(0, 0, 1920, 1080), true),
                new MonitorOption("tall", new Rectangle(1920, 0, 2560, 1600), true),
            };
            Require(ScreenMapping.ChooseAutomatic(tablets, "", 3200, 2000).Device == "tall", "aspect picks matching spacedesk");
            Require(Throws(() => ScreenMapping.ChooseAutomatic(tablets, "", 0, 0)), "ambiguous spacedesk reported");
            var noPrimary = new List<MonitorOption> {
                new MonitorOption("a", new Rectangle(0, 0, 1920, 1080), false),
                new MonitorOption("b", new Rectangle(1920, 0, 1920, 1080), false),
            };
            Require(Throws(() => ScreenMapping.ChooseAutomatic(noPrimary, "", 0, 0)), "no primary reported");
        }

        static bool Throws(Action action) {
            try { action(); } catch (InvalidOperationException) { return true; }
            return false;
        }

        static void Mapping() {
            double x, y;
            var fit = new CanvasSession { Raw = true, ScreenWidth = 3200, ScreenHeight = 2000, Display = new Rectangle(0, 0, 1920, 1080) };
            // 16:9 desktop letterboxed on a 16:10 tablet: 100 px bars at top and bottom.
            Require(fit.Map(.5, .5, out x, out y) && Near(x, .5) && Near(y, .5), "centre maps to centre");
            Require(fit.Map(.25, .05, out x, out y) && Near(x, .25) && Near(y, 0), "top of picture");
            Require(!fit.Map(.5, .02, out x, out y), "letterbox bar is outside");
            var stretch = new CanvasSession { Raw = true, Stretch = true, ScreenWidth = 3200, ScreenHeight = 2000, Display = new Rectangle(0, 0, 1920, 1080) };
            Require(stretch.Map(.3, .02, out x, out y) && Near(x, .3) && Near(y, .02), "stretch keeps coordinates");
            var direct = new CanvasSession { Display = new Rectangle(0, 0, 1920, 1080) };
            Require(direct.Map(.7, .8, out x, out y) && Near(x, .7) && Near(y, .8), "legacy clients send desktop coordinates");
            Affine shift;
            Require(Affine.TryParse("m k 1 0 0.1 0 1 -0.05".Split(' '), 2, out shift), "affine parse");
            fit.Calibration = shift;
            Require(fit.Map(.5, .5, out x, out y) && Near(x, .6) && Near(y, .45), "calibration replaces fit");
            Affine bad;
            Require(!Affine.TryParse("m k 0 0 0 0 0 0".Split(' '), 2, out bad), "degenerate rejected");
            Require(!Affine.TryParse("m k 1 0 NaN 0 1 0".Split(' '), 2, out bad), "NaN rejected");
            Require(!Affine.TryParse("m k 1 0 0".Split(' '), 2, out bad), "short rejected");
            Require(CanvasSession.KeyFor(true, 3200, 2000, new Rectangle(5, 5, 1920, 1080)) == "raw:3200x2000>1920x1080", "raw key");
            Require(CanvasSession.KeyFor(false, 0, 0, new Rectangle(0, 0, 1920, 1080)) == "pc:1920x1080", "legacy key");
        }

        static bool Near(double a, double b) { return Math.Abs(a - b) < 1e-3; }

        static void Spacedesk() {
            // Device lists recorded on the test PC: transport only (viewer gone) and a connected viewer.
            var transport = new[] { @"ROOT\SPACEDESK_VIRTUAL_BUS\0000", @"ROOT\SPACEDESK_ANDROID_CONTROL\0000", @"USB\VID_18D1&PID_2D01\HA2B4QM0" };
            var viewer = new List<string>(transport) { @"HID\VID_DATRONICSOFT_PID_SPACEDESK_DRIVER_HID_0001\2&20eb7222&0&0000" };
            Require(SpacedeskProbe.Classify(transport, false) == "off", "transport without viewer devices is off");
            Require(SpacedeskProbe.Classify(viewer, false) == "on", "viewer HID device is on");
            Require(SpacedeskProbe.Classify(transport, true) == "on", "monitor on a spacedesk adapter is on");

            var log = new List<string>();
            var watch = new SpacedeskWatch(log.Add);
            watch.Update("off"); watch.Update("off");
            Require(watch.Report == "off" && !watch.Lost, "never connected: reported, not lost");
            watch.Update("on"); watch.Update("off");
            Require(!watch.Lost && watch.Report == "off", "one miss is not lost");
            watch.Update("on"); watch.Update("off"); watch.Update("off");
            Require(watch.Lost && watch.Report == "lost" && log.Count == 1, "two misses after a connection are lost");
            watch.Update("off");
            Require(log.Count == 1, "lost is logged once");
            watch.Update("on");
            Require(!watch.Lost && watch.Report == "on" && log.Count == 2, "reconnect clears lost");
            watch.Update("off"); watch.Update("off"); watch.Update("");
            Require(!watch.Lost && watch.Report == "", "a failed check never blocks");

            Require(ControlPolicy.Armed("auto", true, false), "auto arms in a session");
            Require(!ControlPolicy.Armed("auto", true, true), "auto pauses when spacedesk is lost");
            Require(!ControlPolicy.Armed("auto", false, false), "auto needs a session");
            Require(ControlPolicy.Armed("control", false, true), "control always arms");
            Require(!ControlPolicy.Armed("observe", true, false), "observe never arms");
        }

        sealed class Peer : IDisposable {
            readonly TcpClient client; readonly StreamReader reader; readonly StreamWriter writer;
            readonly JavaScriptSerializer json = new JavaScriptSerializer();
            public Peer(int port) {
                client = new TcpClient("127.0.0.1", port) { ReceiveTimeout = 3000 };
                var stream = client.GetStream();
                reader = new StreamReader(stream, new UTF8Encoding(false));
                writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\n" };
            }
            public Dictionary<string, object> Ask(object message) { Send(message); return Read(); }
            public void Send(object message) { writer.WriteLine(json.Serialize(message)); }
            public Dictionary<string, object> Read() {
                string line = reader.ReadLine();
                return line == null ? null : json.Deserialize<Dictionary<string, object>>(line);
            }
            public void Dispose() { client.Close(); }
        }

        static void Canvas() {
            string token = BridgeServer.NewToken();
            string policy = "observe";
            CaptureServer server = null;
            var injected = new List<string>();
            var calibration = new List<string>();
            string viewer = "on";
            Func<bool> armed = () => ControlPolicy.Armed(policy, server != null && server.SessionActive, viewer == "lost");
            Action<Rectangle, string, double, double, string> pointer = (screen, phase, x, y, button) => {
                lock (injected) injected.Add(phase + ":" + x.ToString("0.00", CultureInfo.InvariantCulture) + "," + y.ToString("0.00", CultureInfo.InvariantCulture));
            };
            using (server = new CaptureServer(token, armed, (w, h) => new Rectangle(0, 0, 1920, 1080), s => { }, pointer,
                       command => { lock (injected) injected.Add("action:" + command); },
                       (screen, command, x, y) => { lock (injected) injected.Add("action:" + command); },
                       (w, h) => new DisplayChoice(new Rectangle(0, 0, 1920, 1080), "test", "测试屏幕"))) {
                server.Mode = () => policy;
                server.Spacedesk = () => viewer;
                server.CalibrationPoint = (u, v, raw, key) => { lock (calibration) calibration.Add(u.ToString("0.00", CultureInfo.InvariantCulture) + "," + v.ToString("0.00", CultureInfo.InvariantCulture) + "," + raw + "," + key); };
                server.Start(0);
                var hello = new Dictionary<string, object> {
                    { "token", token }, { "v", 2 }, { "client", "selftest" }, { "streamMoves", true }, { "autoDisplay", true },
                    { "raw", true }, { "screenWidth", 3200 }, { "screenHeight", 2000 }, { "fit", "contain" },
                };

                using (var probe = new Peer(server.Port)) {
                    var withProbe = new Dictionary<string, object>(hello); withProbe["probe"] = true;
                    var ready = probe.Ask(withProbe);
                    Require((string)ready["status"] == "ready" && (int)ready["displayWidth"] == 1920 && Equals(ready["raw"], true), "probe ready");
                }
                Require(!server.SessionActive, "probe does not open a session");

                using (var stranger = new Peer(server.Port)) {
                    var wrong = new Dictionary<string, object>(hello); wrong["token"] = "00000000" == token ? "11111111" : "00000000";
                    var denied = stranger.Ask(wrong);
                    Require((string)denied["status"] == "denied" && (string)denied["reason"] == "token", "token denial has a reason");
                }

                using (var tablet = new Peer(server.Port)) {
                    var ready = tablet.Ask(hello);
                    Require((string)ready["status"] == "ready" && Equals(ready["control"], false) && (string)ready["mode"] == "observe", "observe ready");
                    Require(server.SessionActive, "session opened");
                    var observed = tablet.Ask(new { phase = "tap", x = .5, y = .5, button = "left" });
                    Require((string)observed["status"] == "observed" && injected.Count == 0, "observe never injects");

                    policy = "auto";
                    var keep = tablet.Ask(new { phase = "keep", pressed = false });
                    Require(Equals(keep["control"], true), "auto arms during a session");
                    var tap = tablet.Ask(new { phase = "tap", x = .5, y = .5, button = "left", id = 7 });
                    Require((string)tap["status"] == "executed" && (int)tap["id"] == 7, "auto executes tap");
                    lock (injected) Require(injected.Count == 1 && injected[0] == "tap:0.50,0.50", "raw centre mapped to desktop centre: " + string.Join(";", injected));
                    var px = (System.Collections.ArrayList)tap["px"];
                    Require((int)px[0] == 960 && (int)px[1] == 540, "pixel feedback");

                    var outside = tablet.Ask(new { phase = "tap", x = .5, y = .01, button = "left" });
                    Require((string)outside["status"] == "outside" && injected.Count == 1, "letterbox tap not injected");

                    server.Calibrating = true;
                    var point = tablet.Ask(new { phase = "tap", x = .25, y = .75, button = "left" });
                    Require((string)point["status"] == "calibration" && Equals(point["calibrating"], true) && injected.Count == 1, "calibration captures tap");
                    lock (calibration) Require(calibration.Count == 1 && calibration[0] == "0.25,0.75,True,raw:3200x2000>1920x1080", "calibration point: " + string.Join(";", calibration));
                    server.Calibrating = false;

                    Affine shift;
                    Affine.TryParse("m k 1 0 0.1 0 1 0".Split(' '), 2, out shift);
                    server.SetMapping("raw:3200x2000>1920x1080", shift);
                    var shifted = tablet.Ask(new { phase = "tap", x = .5, y = .5, button = "left" });
                    lock (injected) Require((string)shifted["status"] == "executed" && injected[injected.Count - 1] == "tap:0.60,0.50", "calibration applied to live session");

                    tablet.Send(new { phase = "move", x = .3, y = .3, button = "left" });
                    var action = tablet.Ask(new { phase = "action", command = "key_ctrl_z" });
                    Require((string)action["status"] == "executed", "streamed move then action");

                    int before;
                    lock (injected) before = injected.Count;
                    viewer = "lost";
                    var stale = tablet.Ask(new { phase = "tap", x = .5, y = .5, button = "left" });
                    Require((string)stale["status"] == "observed" && (string)stale["spacedesk"] == "lost" && Equals(stale["control"], false), "lost spacedesk pauses auto");
                    var staleKey = tablet.Ask(new { phase = "action", command = "key_ctrl_z" });
                    lock (injected) Require((string)staleKey["status"] == "observed" && injected.Count == before, "nothing injected while spacedesk is lost");
                    viewer = "on";
                    var live = tablet.Ask(new { phase = "keep", pressed = false });
                    Require(Equals(live["control"], true) && (string)live["spacedesk"] == "on", "reconnected spacedesk re-arms auto");

                    using (var replacement = new Peer(server.Port)) {
                        var again = replacement.Ask(hello);
                        Require((string)again["status"] == "ready", "replacement session ready");
                        bool closed;
                        try { closed = tablet.Read() == null; } catch (IOException) { closed = true; }
                        Require(closed, "older session closed on takeover");
                        policy = "observe";
                        var after = replacement.Ask(new { phase = "keep", pressed = false });
                        Require(Equals(after["control"], false), "observe disarms");
                    }
                }
                System.Threading.Thread.Sleep(100);
                Require(!server.SessionActive, "session ends on disconnect");
            }
        }
    }
}
