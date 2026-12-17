using System;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Text;
using System.Web.Script.Serialization;

namespace PenBridge {
    /// <summary>
    /// Windowless receiver managed by VA Toolkit over stdin/stdout (one JSON object per line).
    /// Commands: state, auto, observe, control, screen DEVICE, calibrate begin|end,
    /// mapping KEY a b c d e f | mapping KEY none, unlock, stop.
    /// </summary>
    static class AnnotationHost {
        static readonly object OutputLock = new object();
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
        static StreamWriter output;
        // auto: execute input while a tablet canvas session is active and spacedesk was not lost.
        // observe: never execute. control: always. See ControlPolicy.
        static volatile string mode = "auto";
        static volatile string selected = "";

        static void Emit(object message) {
            lock (OutputLock) {
                try { output.WriteLine(Json.Serialize(message)); }
                catch (IOException) { }
            }
        }

        static void Log(string message) {
            Emit(new { type = "event", message });
        }

        [STAThread]
        static int Main(string[] args) {
            if (args.Length > 0 && args[0] == "--selftest") return ReceiverChecks.Run();
            if (args.Length > 0 && args[0] == "--screens") { CaptureNative.EnableDpiAwareness(); ScreenMapping.Print(); return 0; }
            using (var reader = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8))
            using (output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) {
                output.AutoFlush = true;
                BridgeServer bridge = null;
                CaptureServer capture = null;
                System.Threading.Timer poll = null;
                var spacedesk = new SpacedeskWatch(Log);
                Func<bool> armed = () => ControlPolicy.Armed(mode, capture != null && capture.SessionActive, spacedesk.Lost);
                // HTTP 18765 carries single explicit button presses from the tablet's legacy pen toolbar.
                Func<bool> buttonsArmed = () => mode != "observe";
                try {
                    CaptureNative.EnableDpiAwareness();
                    spacedesk.Update(SpacedeskProbe.Read());
                    poll = new System.Threading.Timer(state => spacedesk.Update(SpacedeskProbe.Read()), null, 1500, 1500);
                    string code = BridgeServer.NewToken();
                    bridge = new BridgeServer(code, buttonsArmed, Native.ForegroundName, Native.Send, Log);
                    capture = new CaptureServer(code, armed, ScreenMapping.Resolve, Log,
                        resolveAutomatic: (width, height) => ScreenMapping.ResolveAutomatic(selected, width, height),
                        inputGuard: CaptureNative.UipiBlock);
                    capture.Mode = () => mode;
                    capture.Spacedesk = () => spacedesk.Report;
                    capture.CalibrationPoint = (u, v, raw, key) => Emit(new { type = "calibration", u, v, raw, key });
                    // The package probe runs alongside a live toolbox. Let Windows
                    // allocate two loopback ports without changing the USB endpoints.
                    bool probe = args.Length == 1 && args[0] == "--package-probe";
                    bridge.Start(probe ? 0 : 18765);
                    if (probe) {
                        capture.Start(0);
                        Emit(new { type = "ready", code, elevated = CaptureNative.Elevated(),
                                   bridgePort = bridge.Port, capturePort = capture.Port });
                    } else {
                        capture.Start();
                        Emit(new { type = "ready", code, elevated = CaptureNative.Elevated() });
                    }
                    string command;
                    while ((command = reader.ReadLine()) != null && command != "stop") {
                        if (command == "observe") {
                            mode = "observe";
                            capture.Release();
                        } else if (command == "control") {
                            mode = "control";
                        } else if (command == "auto") {
                            mode = "auto";
                            if (!capture.SessionActive) capture.Release();
                        } else if (command.StartsWith("screen ", StringComparison.Ordinal)) {
                            string next = command.Substring(7).Trim();
                            if (next != selected) {
                                selected = next;
                                capture.Disconnect();
                            }
                        } else if (command == "calibrate begin") {
                            capture.Release();
                            capture.Calibrating = true;
                            Log("开始画面校准：平板点按只记录位置，不会执行");
                        } else if (command == "calibrate end") {
                            capture.Calibrating = false;
                        } else if (command.StartsWith("mapping ", StringComparison.Ordinal)) {
                            string[] parts = command.Split(' ');
                            Affine value;
                            if (parts.Length == 3 && parts[2] == "none") capture.SetMapping(parts[1], null);
                            else if (parts.Length == 8 && parts[1].Length <= 64 && Affine.TryParse(parts, 2, out value)) capture.SetMapping(parts[1], value);
                            else Log("忽略无效的校准数据");
                        } else if (command == "unlock") {
                            capture.Unlock();
                        } else if (command != "state") {
                            continue;
                        }
                        EmitState(capture, armed, spacedesk);
                    }
                    return 0;
                } catch (SocketException) {
                    Emit(new { type = "error", message = "无法监听 TCP 18765 或 18767。请关闭旧接收器或其他占用程序后重试。" });
                } catch (Exception ex) {
                    Emit(new { type = "error", message = ex.Message });
                } finally {
                    mode = "observe";
                    if (poll != null) poll.Dispose();
                    if (capture != null) { capture.Release(); capture.Dispose(); }
                    if (bridge != null) bridge.Dispose();
                }
                return 1;
            }
        }

        static void EmitState(CaptureServer capture, Func<bool> armed, SpacedeskWatch spacedesk) {
            var bounds = capture.Diagnostics.ActiveDisplay;
            var monitors = ScreenMapping.Monitors();
            var screen = bounds.HasValue ? monitors.FirstOrDefault(item => item.Bounds == bounds.Value) : null;
            object display = screen == null ? null : (object)new {
                name = screen.Device, x = bounds.Value.X, y = bounds.Value.Y,
                width = bounds.Value.Width, height = bounds.Value.Height
            };
            Emit(new {
                type = "state", mode, control = armed(), calibrating = capture.Calibrating,
                display, connected = bounds.HasValue, selected, elevated = CaptureNative.Elevated(),
                spacedesk = spacedesk.Report,
                monitors = monitors.Select(m => new {
                    name = m.Device, x = m.Bounds.X, y = m.Bounds.Y, width = m.Bounds.Width, height = m.Bounds.Height,
                    spacedesk = m.Spacedesk, primary = m.Primary
                }).ToArray(),
                session = capture.Diagnostics.SessionState(),
                last = capture.Diagnostics.LastInput(),
                denial = capture.Diagnostics.LastDenial(),
                summary = capture.Diagnostics.Summary, report = capture.Diagnostics.Report()
            });
        }
    }
}
