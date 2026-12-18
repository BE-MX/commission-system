using System;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        public readonly Window Window;
        readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(15) };
        readonly ListBox menu;
        Config saved;
        Snapshot snapshot = new Snapshot();
        bool busy, reading, closed, editing, filling, scanning;
        int generation;

        T Get<T>(string name) where T : class { return (T)Window.FindName(name); }
        TextBlock Label(string name) { return Get<TextBlock>(name); }
        Button Action(string name) { return Get<Button>(name); }
        Brush Color(string key) { return (Brush)Window.FindResource(key); }
        void Show(string name, bool visible)
        {
            Get<UIElement>(name).Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        }

        bool Ready { get { return (!saved.Server || saved.HasServerKey) && (!saved.Local || (saved.Bindings.Count > 0 && saved.Bindings.All(b => b.HasKey))); } }

        public ConsoleWindow() : this(new LoginTask()) { }

        internal ConsoleWindow(ILoginTask login)
        {
            using (var stream = typeof(ConsoleWindow).Assembly.GetManifestResourceStream("ArkPrint.Console.xaml"))
                Window = (Window)XamlReader.Load(stream);
            var work = SystemParameters.WorkArea;
            Window.Width = Math.Min(Window.Width, work.Width);
            Window.Height = Math.Min(Window.Height, work.Height);
            Window.MinWidth = Math.Min(610, work.Width);
            Window.MinHeight = Math.Min(480, work.Height);
            Window.SizeChanged += (s, e) => Resize(e.NewSize.Width);
            Resize(Window.Width);

            saved = Bridge.Load();
            menu = Get<ListBox>("Menu");
            menu.SelectionChanged += (s, e) => Navigate();
            Get<DataGrid>("Devices").SelectionChanged += (s, e) => DeviceDetails();
            Get<DataGrid>("Jobs").SelectionChanged += (s, e) => JobDetails();
            Get<ComboBox>("Filter").SelectionChanged += (s, e) => ListJobs();
            Get<TextBox>("Search").TextChanged += (s, e) => ListJobs();
            Action("NewChannel").Click += (s, e) => EditChannel(null);
            Action("RunService").Click += (s, e) => ChangeService();
            Action("CancelJob").Click += (s, e) => CancelJob();
            Action("Refresh").Click += (s, e) => Refresh(true);
            Window.PreviewKeyDown += (s, e) => { if (e.Key == Key.F5) { e.Handled = true; Refresh(true); } };
            WireSettings();
            Populate();
            menu.SelectedIndex = Ready ? 0 : 3;
            Render();
            timer.Tick += (s, e) => Refresh(false);
            WireLogin(login);
            Window.Loaded += (s, e) => { if (menu.SelectedIndex == 3) Scan(); };
            Window.IsVisibleChanged += (s, e) => {
                if (!Window.IsVisible) { timer.Stop(); return; }
                timer.Start();
                // Show can run before Application.Run or from a native tray callback.
                // Start the async read inside WPF so its continuation owns the controls.
                Window.Dispatcher.BeginInvoke(new Action(() => {
                    if (!closed && Window.IsVisible) Refresh(false);
                }));
            };
            Window.Closing += (s, e) => {
                if (exiting) return;
                e.Cancel = true;
                Window.Dispatcher.BeginInvoke(new Action(() => { if (!closed) Window.Hide(); }));
            };
            Window.Closed += (s, e) => { closed = true; timer.Stop(); };
        }

        void Resize(double width)
        {
            bool compact = width < 865;
            Get<ColumnDefinition>("Rail").Width = new GridLength(compact ? 70 : 186);
            Show("Brand", !compact);
            Show("Contact", width >= 765 && menu != null && menu.SelectedIndex != 3);
            Get<Grid>("Body").Margin = new Thickness(compact ? 13 : 26, 0, compact ? 13 : 26, 0);
        }

        void Navigate()
        {
            int page = menu.SelectedIndex;
            if (page < 0) return;
            Label("PageTitle").Text = new[] { "运行概览", "打印队列", "打印记录", Ready ? "连接设置" : "首次配置" }[page];
            Show("Home", page == 0);
            Show("Records", page == 1 || page == 2);
            Show("Settings", page == 3);
            Show("Refresh", page != 3);
            Show("Contact", page != 3 && (Window.ActualWidth > 0 ? Window.ActualWidth : Window.Width) >= 765);
            if (page == 1 || page == 2)
            {
                Get<TextBox>("Search").Clear();
                var filter = Get<ComboBox>("Filter");
                filter.ItemsSource = page == 1 ? new[] { "全部状态", "等待打印", "打印中" } : new[] { "全部状态", "已提交", "失败", "已取消" };
                filter.SelectedIndex = 0;
                ListJobs();
            }
            if (Window.IsLoaded && page == 3 && !scanning) Scan();
            Message(page == 3 ? "测试连接不会领取或打印任务。" : page == 2 ? "仅显示最近 50 条记录，时间均为北京时间。" : "每 15 秒刷新一次，时间均为北京时间。");
            ErrorBanner();
        }

        void Message(string text, string tone = "Muted")
        {
            Label("Feedback").Text = text;
            Label("Feedback").Foreground = Color(tone);
        }

        bool Confirm(string text)
        {
            return MessageBox.Show(Window, text, "方舟打印助手", MessageBoxButton.YesNo,
                                   MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes;
        }

        static string Reason(Exception ex)
        {
            return ex is InvalidOperationException ? ex.Message : "操作未完成，请检查本机服务、网络和管理员权限。";
        }

        async void Refresh(bool manual)
        {
            if (reading || busy || closed) return;
            int start = generation;
            reading = true;
            Action("Refresh").IsEnabled = false;
            if (manual) Message("正在刷新…");
            try
            {
                var state = await Task.Run(() => Bridge.Read());
                if (closed || start != generation) return;
                snapshot = state;
                Render();
                if (manual) Message(Connected ? "已刷新状态和打印记录。" : "已刷新本机状态。");
            }
            catch (Exception ex)
            {
                if (closed || start != generation) return;
                snapshot = new Snapshot { LocalError = Reason(ex) };
                Render();
            }
            finally
            {
                reading = false;
                Action("Refresh").IsEnabled = true;
                if (start != generation) Refresh(false);
            }
        }

        async void Run(string progress, Func<string> task, bool reload = false, Button pending = null, Action completed = null)
        {
            if (busy) return;
            busy = true;
            generation++;
            Get<Grid>("Shell").IsEnabled = false;
            Message(progress);
            try
            {
                var status = await Task.Run(task);
                if (reload)
                {
                    saved = Bridge.Load();
                    snapshot = new Snapshot();
                    Populate();
                    menu.SelectedIndex = 0;
                    Render();
                }
                Message(status, "OK");
                if (completed != null) { Restore(); completed(); }
            }
            catch (Exception ex) { Message(Reason(ex), "Bad"); }
            finally
            {
                busy = false;
                if (pending != null) pending.IsEnabled = false;
                Get<Grid>("Shell").IsEnabled = true;
                Refresh(false);
            }
        }

        void ChangeService()
        {
            if (busy) return;
            bool start = snapshot.ServiceState == "已停止";
            if (!Confirm(start ? "确定启动本机服务吗？服务将按已保存的设置运行，已启用的打印端会自动接单，测试站任务也会实际出纸。"
                               : "确定停止本机服务吗？本机将停止处理新任务，其他设备的服务不受影响。")) return;
            Run(start ? "正在启动服务…" : "正在停止服务…", () => {
                Bridge.SetRunning(start);
                return start ? "已请求启动服务，请核对运行状态。" : "已请求停止服务，请核对运行状态。";
            }, pending: Action("RunService"));
        }

        void ChangeChannel(ChannelRow row)
        {
            string carrier = row.Code;
            bool hold;
            if (busy || !saved.Server || !snapshot.Holds.TryGetValue(carrier, out hold)) return;
            string verb = hold ? "恢复" : "暂停";
            string name = Describe(row);
            if (!Confirm("确定" + verb + "所有 " + name + " 打印端接单吗？" +
                (hold ? (row.test_source ? "测试站任务会实际出纸，请先核对打印机和纸张。" : "已启用的设备将继续领取等待中的任务。") : "已领取的任务仍可能出纸。"))) return;
            Run("正在" + verb + "渠道…", () => {
                Bridge.Hold(carrier, !hold);
                return name + " 渠道已" + verb + "。";
            });
        }

        void PauseLocal(PrinterBinding binding)
        {
            if (editing) { Message("请先保存连接设置，再调整本机接单状态。", "Warn"); return; }
            var config = Draft();
            var row = config.Bindings.Single(b => b.Code == binding.Code);
            row.Paused = !row.Paused;
            if (!Confirm("确定" + (row.Paused ? "暂停" : "恢复") + "本机 " + DisplayCode(row.Code) + " 接单吗？" +
                (row.Paused ? "已领取的任务仍可能出纸。" : "服务运行期间会自动接单，测试站任务也会实际出纸。"))) return;
            Run("正在更新本机设置…", () => {
                Bridge.Save(config, "", new System.Collections.Generic.Dictionary<string, string>());
                return row.Code + (row.Paused ? " 已暂停本机接单。" : " 已允许本机接单。");
            }, true);
        }

        void PrintSample(string printer)
        {
            if (!Confirm("确定向打印机「" + printer + "」发送一张测试页吗？会实际用纸，请先核对设备和纸张。")) return;
            Run("正在发送测试页…", () => {
                Bridge.TestPage(printer);
                return "测试页已提交给 Windows，请检查打印机是否出纸。";
            });
        }
    }
}
