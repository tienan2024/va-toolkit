using System;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Text;
using System.Web.Script.Serialization;

namespace PenBridge {
    static class AnnotationHost {
        static readonly object OutputLock = new object();
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
        static StreamWriter output;
        static volatile bool control;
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
        static int Main() {
            using (var reader = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8))
            using (output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) {
                output.AutoFlush = true;
                try {
                    CaptureNative.EnableDpiAwareness();
                    string code = BridgeServer.NewToken();
                    using (var bridge = new BridgeServer(code, () => control, Native.ForegroundName, Native.Send, Log))
                    using (var capture = new CaptureServer(code, () => control, ScreenMapping.Resolve, Log,
                            resolveAutomatic: () => ScreenMapping.ResolveAutomatic(selected))) {
                        bridge.Start(18765);
                        capture.Start();
                        Emit(new { type = "ready", code });
                        try {
                            string command;
                            while ((command = reader.ReadLine()) != null && command != "stop") {
                                if (command == "observe") {
                                    control = false;
                                    capture.Release();
                                } else if (command == "control") {
                                    control = true;
                                } else if (command.StartsWith("screen ", StringComparison.Ordinal)) {
                                    string next = command.Substring(7);
                                    if(next != selected) {
                                        selected = next;
                                        capture.Disconnect();
                                    }
                                } else if (command != "state") {
                                    continue;
                                }
                                var bounds = capture.Diagnostics.ActiveDisplay;
                                var monitors = ScreenMapping.Monitors();
                                var screen = bounds.HasValue ? monitors.FirstOrDefault(item => item.Bounds == bounds.Value) : null;
                                var display = screen == null ? null : new {
                                    name = screen.Device, x = bounds.Value.X, y = bounds.Value.Y,
                                    width = bounds.Value.Width, height = bounds.Value.Height
                                };
                                Emit(new { type = "state", control, display, connected = bounds.HasValue, selected,
                                           monitors = monitors.Select(m => new {
                                               name = m.Device, width = m.Bounds.Width, height = m.Bounds.Height, spacedesk = m.Spacedesk
                                           }).ToArray(),
                                           summary = capture.Diagnostics.Summary, report = capture.Diagnostics.Report() });
                            }
                        } finally {
                            control = false;
                            capture.Release();
                        }
                    }
                    return 0;
                } catch (SocketException) {
                    Emit(new { type = "error", message = "无法监听 TCP 18765 或 18767。请关闭旧接收器或其他占用程序后重试。" });
                } catch (Exception ex) {
                    Emit(new { type = "error", message = ex.Message });
                }
                return 1;
            }
        }
    }
}
