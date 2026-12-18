#if SELFTEST
using System;
using System.Collections.Generic;
using System.Text;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Web.Script.Serialization;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        internal void CheckTray(Action<bool> check)
        {
            // Exercise the actual WPF close path offscreen with no service requests.
            Window.ShowActivated = false;
            Window.ShowInTaskbar = false;
            Window.Opacity = 0;
            Window.WindowStartupLocation = WindowStartupLocation.Manual;
            Window.Left = -32000;
            reading = true;
            menu.SelectedIndex = 0;
            Window.Show();
            editing = true;
            Window.Close();
            Window.Dispatcher.Invoke(System.Windows.Threading.DispatcherPriority.ApplicationIdle, new Action(() => {}));
            check(!Window.IsVisible && !closed && editing && !timer.IsEnabled);
            using (var signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset))
            using (var tray = new ConsoleTray(this, signal))
            {
                var frame = new System.Windows.Threading.DispatcherFrame();
                var limit = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(4) };
                limit.Tick += (s, e) => frame.Continue = false;
                Window.IsVisibleChanged += (s, e) => { if (Window.IsVisible) frame.Continue = false; };
                limit.Start();
                signal.Set();
                System.Windows.Threading.Dispatcher.PushFrame(frame);
                limit.Stop();
                check(Window.IsVisible && timer.IsEnabled && editing);
            }
            editing = false;
            busy = true;
            ExitConsole();
            check(Window.IsVisible && !closed);
            busy = false;
            ExitConsole();
            check(!Window.IsVisible && closed && !timer.IsEnabled);
        }

        // Measure the real channel controls without showing a window or starting the refresh timer.
        internal void CheckChannels(Action<bool> check)
        {
            saved = new Config { Mode = "SERVER", HasServerKey = true };
            var row = new ChannelRow { Code = "QR1", Name = "Test station", test_source = true };
            snapshot.Sandbox = true;
            snapshot.Channels.Add(row);
            snapshot.Holds[row.Code] = false;
            snapshot.Routes["DHL"] = "DHL";
            menu.SelectedIndex = 0;
            Render();
            var list = Get<StackPanel>("ChannelList");
            var route = Get<StackPanel>("Routes").Children.OfType<DockPanel>().First();
            check(!route.Children.OfType<Button>().Single().IsEnabled);
            check(Label("Connection").Text.Contains("实际出纸") && DisplayCode("QR1").Contains("测试站专用"));
            var actions = list.Children.OfType<WrapPanel>().Single();
            list.Measure(new Size(385, Double.PositiveInfinity));
            list.Arrange(new Rect(0, 0, 385, list.DesiredSize.Height));
            check(actions.Children.OfType<Button>().All(b => b.ActualWidth > 90 && !b.IsEnabled &&
                b.TranslatePoint(new Point(b.ActualWidth, 0), list).X <= list.ActualWidth));
            row.Paused = snapshot.Holds[row.Code] = true;
            var job = new JobRow { Id = 4294967297L, Carrier = "TEST", Channel = "QR1", Status = "pending", TrackingNo = "REF" };
            snapshot.Jobs.Add(job);
            RenderChannels();
            var buttons = list.Children.OfType<WrapPanel>().Single().Children.OfType<Button>().ToArray();
            check(buttons.Length == 2 && buttons[0].IsEnabled && !buttons[1].IsEnabled);
            menu.SelectedIndex = 1;
            var grid = Get<DataGrid>("Jobs");
            grid.SelectedIndex = 0;
            check(Action("CancelJob").IsEnabled && Label("JobDetail").Text.Contains("测试站 · QR1 · REF"));
            job.Status = "printing";
            Render();
            check(!Action("CancelJob").IsEnabled && list.Children.OfType<WrapPanel>().Single().Children.OfType<Button>().All(b => !b.IsEnabled));
            job.Status = "sent";
            Render();
            check(list.Children.OfType<WrapPanel>().Single().Children.OfType<Button>().All(b => b.IsEnabled));
            menu.SelectedIndex = 2;
            Get<TextBox>("Search").Text = "测试站";
            check(grid.Items.Count == 1 && ((JobItem)grid.Items[0]).Id == job.Id);
        }
    }

    internal static class SelfTest
    {
        sealed class LoginStub : ILoginTask
        {
            public bool Enabled { get; set; }
            internal bool Fail;
            public void SetEnabled(bool enabled)
            {
                if (Fail) throw new UnauthorizedAccessException();
                Enabled = enabled;
            }
        }

        static void TrayChecks()
        {
            var stub = new LoginStub();
            var ui = new ConsoleWindow(stub);
            var box = (CheckBox)ui.Window.FindName("StartOnLogin");
            Assert(box.IsChecked == false);
            Action<bool> click = value => {
                box.IsChecked = value;
                box.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
            };
            click(true);
            Assert(stub.Enabled);
            var next = new ConsoleWindow(stub);
            Assert(((CheckBox)next.Window.FindName("StartOnLogin")).IsChecked == true);
            next.ExitConsole();
            stub.Fail = true;
            click(false);
            Assert(box.IsChecked == true && stub.Enabled);
            stub.Fail = false;
            click(false);
            Assert(!stub.Enabled);
            ui.CheckTray(Assert);
        }

        static int count;
        static void Assert(bool pass)
        {
            count++;
            if (!pass) throw new Exception("failed check " + count);
        }

        static void Reject(Action action)
        {
            try { action(); }
            catch (InvalidOperationException) { Assert(true); return; }
            throw new Exception("expected refusal");
        }

        sealed class Stub : Hub
        {
            public int Claims, Reports, Beats;
            public bool Lost, Sent, Offline;
            public Wire.Ticket Next;
            public Action OnClaim = () => { };
            public Stub(Profile p) : base(p, p.Settings.Bindings[0].Code) { }
            internal override Wire.Payload Post(string action, Dictionary<string,object> args = null)
            {
                var response = new Wire.Payload();
                if (action == "claim") { Claims++; OnClaim(); response.job = Next; Next = null; }
                if (action == "heartbeat") Beats++;
                if (action == "finish")
                {
                    Reports++;
                    Sent = (bool)args["sent"];
                    if (Lost) throw new HubError(0,"Lost receipt");
                }
                if (Offline) throw new HubError(0,"Disconnected");
                return response;
            }
        }

        static Wire.Ticket Label()
        {
            return new Wire.Ticket { id = 10, receipt = new string('a', 64),
                pdf = Convert.ToBase64String(Encoding.ASCII.GetBytes("%PDF-fixture")) };
        }

        [STAThread]
        public static void Main(string[] args)
        {
            if (args.Length == 1 && args[0]=="visible-start")
            {
                var app = new Application();
                var ui = new ConsoleWindow(new LoginStub());
                app.MainWindow = ui.Window;
                ui.Window.ShowActivated = false;
                ui.Window.ShowInTaskbar = false;
                ui.Window.Opacity = 0;
                var status = (TextBlock)ui.Window.FindName("Service");
                var refresh = (Button)ui.Window.FindName("Refresh");
                int reads = 0;
                refresh.IsEnabledChanged += (s, e) => { if (refresh.IsEnabled) reads++; };
                using (var signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset))
                using (var tray = new ConsoleTray(ui, signal))
                {
                    int phase = 0;
                    var limit = DateTime.UtcNow.AddSeconds(12);
                    var poll = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };
                    poll.Tick += (s, e) => {
                        Assert(DateTime.UtcNow < limit);
                        if (phase == 0 && reads == 1 && ui.Window.IsLoaded)
                        {
                            Assert(ui.Window.IsVisible && status.Text == Bridge.ServiceState());
                            phase = 1;
                            ui.Window.Close();
                        }
                        else if (phase == 1 && !ui.Window.IsVisible)
                        {
                            phase = 2;
                            ui.Restore();
                        }
                        else if (phase == 2 && reads == 2)
                        {
                            Assert(ui.Window.IsVisible && status.Text == Bridge.ServiceState());
                            phase = 3;
                            poll.Stop();
                            tray.TestExitMenu();
                        }
                    };
                    poll.Start();
                    // Match the desktop shortcut: first Show happens before the dispatcher runs.
                    ui.Window.Show();
                    app.Run();
                    Assert(phase == 3 && !ui.Window.IsVisible);
                }
                Console.WriteLine("Visible startup, first status refresh, tray restore and second refresh passed");
                return;
            }
            if (args.Length == 1 && args[0]=="hidden-exit")
            {
                var app = new Application();
                var ui = new ConsoleWindow(new LoginStub());
                app.MainWindow = ui.Window;
                using (var signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset))
                using (var tray = new ConsoleTray(ui, signal))
                {
                    bool exited = false;
                    ui.Window.Closed += (s, e) => exited = true;
                    app.Dispatcher.BeginInvoke(new Action(() => {
                        Assert(!ui.Window.IsVisible);
                        tray.TestExitMenu();
                    }));
                    app.Run();
                    Assert(exited);
                }
                Console.WriteLine("Tray-only startup and Exit menu passed");
                return;
            }
            if (args.Length == 1 && args[0]=="login-definition")
            {
                var login = new LoginTask();
                dynamic service = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service"));
                service.Connect();
                dynamic task = login.Definition(service);
                Assert(task.Triggers.Count == 1 && task.Triggers[1].Type == 9);
                Assert(task.Principal.LogonType == 3 && task.Principal.RunLevel == 1);
                Assert(task.Actions.Count == 1 && task.Actions[1].Arguments == "--tray");
                Assert(task.Settings.ExecutionTimeLimit == "PT0S" && !task.Settings.StopIfGoingOnBatteries);
                Console.WriteLine("Login definition OK. Current account enabled: " + login.Enabled);
                return;
            }
            if (args.Length == 1 && args[0]=="integration") { PipeTransport.Check(); return; }
            Device.SelfTest();
            Console.WriteLine("PDFium and GDI in-memory tests passed");
            var c = Bridge.Load();
            var binding = new PrinterBinding { Code = "DHL", Printer = "4BARCODE 4B-2074A" };
            c.Bindings.Add(binding);
            var key = Guid.NewGuid().ToString("N");
            Reject(() => Profile.Origin("http://office"));
            Reject(() => Profile.Origin("https://example.org/subdir"));
            Reject(() => Profile.Origin("https://user@example.org"));
            var keys = new Dictionary<string,string> { {"DHL",key} };
            Reject(() => Bridge.Save(c, "", new Dictionary<string,string> { {"DHL","short"} }));
            Store.Put("Config", new { Settings = new { Carrier = "DHL", Printer = binding.Printer, Paused = true,
                DeviceId = c.DeviceId }, PrinterKey = key, Revision = "old" });
            Assert(Bridge.Load().Bindings[0].Paused && Profile.Current().Key("DHL") == key);
            Bridge.Save(c,"",null);
            Assert(Profile.Current().Key("DHL") == key && Bridge.Load().DeviceId == c.DeviceId);
            Bridge.Save(c,"",keys);
            Assert(Bridge.Load().Bindings[0].HasKey && !Bridge.Load().HasServerKey);
            Assert(Bridge.SavedPrinter(binding.Printer.ToLowerInvariant()) == binding.Printer);
            Reject(() => Bridge.SavedPrinter("Other printer"));
            Assert(!Encoding.UTF8.GetString(Store.Memory["Config"]).Contains(key));
            var other = Bridge.Load();
            other.Bindings[0].Code = "FEDEX";
            Reject(() => Profile.Compose(other,"",null));
            other = Bridge.Load();
            other.Url = "https://example.org";
            Reject(() => Profile.Compose(other,"",null));
            var p = Profile.Current();
            var stub = new Stub(p) { Next = Label(), Lost = true };
            int printed = 0;
            var w = new Worker { Connect = (cfg,role) => stub, Inspect = name => "",
                Spool = (data,printer,title,valid) => { Assert(printer==binding.Printer && valid()); printed++; } };
            Reject(() => w.Tick(p, "DHL"));
            Assert(printed == 1 && stub.Beats==1 && stub.Reports==1 && stub.Sent);
            Assert(Store.Get<Receipt>("Receipt.DHL").Sent);
            Store.Put("Receipt", Store.Get<Receipt>("Receipt.DHL"));
            Store.Put("Receipt.DHL", null);
            Reject(() => Bridge.Save(other,"",keys));
            stub.Lost = false;
            var restarted = new Worker { Connect = w.Connect, Inspect = w.Inspect, Spool = w.Spool };
            restarted.Tick(p, "DHL");
            Assert(stub.Reports==2 && printed==1 && Store.Get<Receipt>("Receipt")==null);
            int oldClaims = stub.Claims;
            p.Settings.Bindings[0].Paused = true;
            restarted.Tick(p, "DHL");
            Assert(oldClaims == stub.Claims);
            p.Settings.Bindings[0].Paused = false;
            restarted.Inspect = name => "Offline";
            Reject(() => restarted.Tick(p, "DHL"));
            Assert(oldClaims == stub.Claims);
            restarted.Inspect = w.Inspect;
            stub.Next = Label();
            restarted.Spool = (data,printer,title,valid) => { throw new InvalidOperationException("Spool error"); };
            Reject(() => restarted.Tick(p, "DHL"));
            Assert(!stub.Sent && stub.Reports==3 && printed==1);
            stub.Offline = true;
            Reject(() => restarted.Tick(p, "DHL"));
            stub.Offline = false;
            stub.Next = Label();
            stub.Next.pdf = "Invalid";
            Reject(() => restarted.Tick(p, "DHL"));
            Assert(!stub.Sent && stub.Reports==4 && printed==1);
            stub.Next = Label();
            long elapsed = 0;
            restarted.Clock = () => elapsed;
            restarted.Spool = (data,printer,title,valid) => {
                Assert(valid());
                elapsed += 600L * System.Diagnostics.Stopwatch.Frequency;
                Assert(!valid());
                throw new InvalidOperationException("expired");
            };
            Reject(() => restarted.Tick(p, "DHL"));
            Assert(!stub.Sent && stub.Reports == 5);
            foreach (bool test in new[] { false, true })
            {
                stub.Next = Label();
                stub.Next.test_source = test;
                bool before = false, atLimit = true;
                restarted.Spool = (data,printer,title,valid) => {
                    elapsed += (test ? 360L : 540L) * System.Diagnostics.Stopwatch.Frequency - 1;
                    before = valid();
                    elapsed++;
                    atLimit = valid();
                    throw new InvalidOperationException("expired");
                };
                Reject(() => restarted.Tick(p, "DHL"));
                Assert(before && !atLimit && !stub.Sent);
            }
            c.Bindings.Add(new PrinterBinding { Code = "WH-2", Printer = "Second USB" });
            keys["WH-2"] = key;
            Reject(() => Bridge.Save(c, "", keys));
            keys["WH-2"] = Guid.NewGuid().ToString("N");
            Bridge.Save(c, "", keys);
            p = Profile.Current();
            Assert(p.Key("DHL") == key && p.Key("WH-2") == keys["WH-2"]);
            c.Bindings.Add(binding);
            Reject(() => Bridge.Save(c, "", keys));
            c.Bindings.RemoveAt(2);
            stub.Next = Label();
            stub.Lost = true;
            Reject(() => w.Tick(p, "DHL"));
            var second = new Stub(p) { Next = Label() };
            var peer = new Worker { Connect = (cfg,role) => second, Inspect = w.Inspect,
                Spool = (data,printer,title,valid) => { Assert(printer=="Second USB" && valid()); printed++; } };
            peer.Tick(p, "WH-2");
            Assert(second.Sent && printed == 3 && Store.Get<Receipt>("Receipt.DHL").Sent);
            Assert(Store.Get<Receipt>("Receipt.WH-2") == null);
            second.Next = Label();
            peer.Spool = (data,printer,title,valid) => {
                c.Bindings[0].Paused = true;
                Bridge.Save(c, "", null);
                Assert(valid());
                c.Bindings[1].Paused = true;
                Bridge.Save(c, "", null);
                Assert(!valid());
                throw new InvalidOperationException("Paused");
            };
            Reject(() => peer.Tick(p, "WH-2"));
            Assert(!second.Sent && second.Reports == 2);
            c.Bindings.RemoveAt(0);
            Reject(() => Bridge.Save(c, "", keys));
            stub.Lost = false;
            w.Tick(p, "DHL");
            Assert(printed == 3 && Store.Get<Receipt>("Receipt.DHL") == null);
            Bridge.Save(c, "", null);
            Assert(!Profile.Current().Keys.ContainsKey("DHL"));
            binding.Paused = false;
            c.Bindings.Add(binding);
            Bridge.Save(c, "", keys);
            stub.Next = Label();
            stub.Lost = true;
            stub.OnClaim = () => {
                c.Bindings.Remove(binding);
                Bridge.Save(c, "", null);
            };
            Reject(() => w.Tick(Profile.Current(), "DHL"));
            Assert(!Profile.Current().Keys.ContainsKey("DHL") && !stub.Sent && printed == 3);
            Assert(!Store.Get<Receipt>("Receipt.DHL").Sent);
            Reject(() => Bridge.Save(c, "", null));
            binding.Paused = true;
            c.Bindings.Add(binding);
            Bridge.Save(c, "", keys);
            stub.Lost = false;
            w.Tick(Profile.Current(), "DHL");
            Assert(Store.Get<Receipt>("Receipt.DHL") == null && printed == 3);
            var wire = new JavaScriptSerializer().Deserialize<Wire>(
                "{\"code\":200,\"data\":{\"devices\":[{\"online\":true}],\"jobs\":[{\"id\":4294967297}],\"paused\":{\"DHL\":false}}}");
            Assert(wire.data.devices[0].online && wire.data.jobs[0].id==4294967297L && !wire.data.paused["DHL"]);
            new ConsoleWindow(new LoginStub()).CheckChannels(Assert);
            TrayChecks();
            Console.WriteLine("Configuration, queue, disconnect, restart and WPF channel checks passed: " + count);
        }
    }
}
#endif
