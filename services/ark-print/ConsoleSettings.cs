using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        string[] printers = new string[0];
        string scanError = "";
        readonly List<PrinterBinding> bindings = new List<PrinterBinding>();
        readonly Dictionary<string,string> keys = new Dictionary<string,string>();
        readonly Dictionary<string,string> names = new Dictionary<string,string>();
        string InputUrl { get { return Get<TextBox>("Url").Text.Trim(); } }
        string Mode { get { return Get<RadioButton>("ServerMode").IsChecked == true ? "SERVER" :
                                    Get<RadioButton>("BothMode").IsChecked == true ? "BOTH" : "PRINTER"; } }
        bool SameUrl { get { return InputUrl.TrimEnd('/') == saved.Url.TrimEnd('/'); } }

        void WireSettings()
        {
            foreach (string name in new[] { "ServerMode", "PrinterMode", "BothMode" })
                Get<RadioButton>(name).Checked += (s, e) => Edited();
            Get<TextBox>("Url").TextChanged += (s, e) => {
                Get<PasswordBox>("ServerKey").Clear();
                Get<PasswordBox>("PrinterKey").Clear();
                keys.Clear();
                names.Clear();
                if (!filling) ListBindings();
                Edited();
            };
            foreach (var name in new[] { "ServerKey", "PrinterKey" })
                Get<PasswordBox>(name).PasswordChanged += (s, e) => Edited();
            Action("Identify").Click += (s, e) => Identify();
            Action("Scan").Click += (s, e) => Scan();
            Action("Test").Click += (s, e) => Apply(false);
            Action("Save").Click += (s, e) => Apply(true);
            Action("Discard").Click += (s, e) => { if (Confirm("确定放弃尚未保存的修改吗？")) { Populate(); Message("已还原本机设置。"); } };
        }

        void Populate()
        {
            filling = true;
            Get<RadioButton>(saved.Mode == "SERVER" ? "ServerMode" : saved.Mode == "BOTH" ? "BothMode" : "PrinterMode").IsChecked = true;
            Get<TextBox>("Url").Text = saved.Url;
            Get<PasswordBox>("ServerKey").Clear();
            Get<PasswordBox>("PrinterKey").Clear();
            keys.Clear();
            names.Clear();
            bindings.Clear();
            bindings.AddRange(saved.Bindings.Select(b => new PrinterBinding {
                Code = b.Code, Printer = b.Printer, HasKey = b.HasKey, Paused = b.Paused }));
            ListBindings();
            filling = editing = false;
            Hints();
        }

        void Identify()
        {
            var input = Get<PasswordBox>("PrinterKey");
            string url = InputUrl, key = input.Password.Trim();
            if (key.Length == 0) { Message("请先填写打印端密钥。", "Bad"); return; }
            ChannelRow channel = null;
            Run("正在识别渠道…", () => {
                var result = Bridge.Channels(url, key);
                if (result.Count != 1) throw new InvalidOperationException("请使用单个渠道的打印端密钥。");
                channel = result[0];
                return "已识别 " + Describe(channel) + "。";
            }, completed: () => {
                BindChannel(channel, key);
            });
        }

        void BindChannel(ChannelRow channel, string key)
        {
            var row = bindings.FirstOrDefault(b => b.Code == channel.Code);
            if (row == null) bindings.Add(new PrinterBinding { Code = channel.Code, Paused = true });
            else if (!Confirm("已绑定 " + Describe(channel) + "，确定替换密钥并沿用所选打印机吗？")) return;
            keys[channel.Code] = key;
            names[channel.Code] = Describe(channel);
            Get<PasswordBox>("PrinterKey").Clear();
            ListBindings();
            Message("已识别 " + Describe(channel) + "，请核对打印机并保存设置。" +
                (row == null ? "新绑定默认暂停本机接单。" : "") +
                (channel.Paused ? "渠道已暂停，恢复后才能接单。" : ""), "Warn");
            Get<ScrollViewer>("Wizard").ScrollToBottom();
        }

        void Edited()
        {
            if (filling) return;
            editing = true;
            Hints();
            Message("设置尚未保存。运行中的服务仍使用已保存的设置。", "Warn");
        }

        void Hints()
        {
            bool local = Mode != "SERVER";
            Show("ServerFields", Mode != "PRINTER");
            Show("PrinterFields", local);
            Show("PrinterPanel", local);
            Label("ModeHint").Text = Mode == "SERVER" ? "管理所有渠道和设备，监看队列及打印记录。本机不打印。" :
                                     Mode == "PRINTER" ? "每个渠道可分别绑定一台本机打印机。" :
                                     "管理所有渠道和设备，同时在本机打印多个渠道的任务。";
            Label("ServerHint").Text = SameUrl && saved.HasServerKey ? "已保存。留空沿用，填写后替换。" : "填写管理员提供的服务器管理密钥。";
            Label("PrinterHint").Text = "逐个粘贴打印端密钥并识别。同一渠道可重新识别以更换密钥。请勿填写测试站提交密钥。";
            Label("ModelHint").Text = scanning ? "正在查找本机打印机…" :
                scanError != "" ? scanError : printers.Length == 0 ? "未找到可用的打印机。请检查驱动和连接，再刷新列表。" :
                bindings.Count == 0 ? "请先识别打印端密钥。" : "";
            Show("Discard", editing);
        }

        void ListBindings()
        {
            var panel = Get<StackPanel>("Bindings");
            panel.Children.Clear();
            foreach (var row in bindings)
            {
                var line = Line(panel);
                var pause = new CheckBox { Content = "暂停接单", IsChecked = row.Paused, VerticalAlignment = VerticalAlignment.Center };
                pause.Click += (s, e) => { row.Paused = pause.IsChecked == true; Edited(); };
                AddButton(line, "移除", () => {
                    bindings.Remove(row);
                    keys.Remove(row.Code);
                    names.Remove(row.Code);
                    ListBindings();
                    Edited();
                });
                var test = AddButton(line, "测试页", () => PrintSample(row.Printer));
                DockPanel.SetDock(pause, Dock.Right);
                line.Children.Add(pause);
                string title = names.ContainsKey(row.Code) ? names[row.Code] : SameUrl ? DisplayCode(row.Code) : row.Code;
                string hint = keys.ContainsKey(row.Code) ? "新密钥" : SameUrl && row.HasKey ? "已保存密钥" : "请重新识别密钥";
                Caption(line, title + " · " + hint, hint.StartsWith("请") ? "Bad" : "Ink");
                var picker = new ComboBox { Margin = new Thickness(0,6,0,0) };
                System.Windows.Automation.AutomationProperties.SetName(picker, row.Code + " 本机打印机");
                string match = printers.FirstOrDefault(p => String.Equals(p, row.Printer, StringComparison.OrdinalIgnoreCase));
                bool missing = !String.IsNullOrEmpty(row.Printer) && match == null;
                picker.ItemsSource = printers;
                picker.SelectedItem = match;
                test.IsEnabled = match != null;
                panel.Children.Add(picker);
                var warning = Caption(panel, "未找到已选打印机「" + row.Printer + "」，请检查连接或重新选择。", "Bad");
                warning.Visibility = missing && !scanning ? Visibility.Visible : Visibility.Collapsed;
                picker.SelectionChanged += (s, e) => {
                    row.Printer = (string)picker.SelectedItem;
                    test.IsEnabled = printers.Contains(row.Printer);
                    warning.Visibility = test.IsEnabled ? Visibility.Collapsed : Visibility.Visible;
                    Edited();
                };
            }
        }

        async void Scan()
        {
            if (scanning) return;
            scanning = true;
            Show("Excluded", false);
            Label("ExcludedDetails").Text = "";
            Action("Scan").IsEnabled = false;
            Hints();
            try
            {
                var scan = await Task.Run(() => Bridge.Printers());
                printers = scan.Available.ToArray();
                Label("ExcludedDetails").Text = String.Join("\n", scan.Excluded);
                Show("Excluded", scan.Excluded.Count > 0);
                scanError = "";
            }
            catch (Exception ex) { scanError = Reason(ex); printers = new string[0]; }
            finally
            {
                scanning = false;
                Action("Scan").IsEnabled = true;
                ListBindings();
                Hints();
            }
        }

        Config Draft()
        {
            var config = new Config { Url = InputUrl, Mode = Mode, DeviceId = saved.DeviceId, DeviceName = saved.DeviceName };
            if (config.Local) config.Bindings.AddRange(bindings.Select(b => new PrinterBinding {
                Code = b.Code, Printer = b.Printer, Paused = b.Paused }));
            return config;
        }

        void Apply(bool save)
        {
            var config = Draft();
            string server = config.Server ? Get<PasswordBox>("ServerKey").Password : "";
            var supplied = config.Local ? new Dictionary<string,string>(keys) : new Dictionary<string,string>();
            if (config.Local && (bindings.Count == 0 || Get<PasswordBox>("PrinterKey").Password.Length > 0))
            {
                Message("请先识别并绑定打印端密钥。", "Bad");
                return;
            }
            foreach (var row in config.Bindings)
            {
                if (String.IsNullOrWhiteSpace(row.Printer)) { Message("请为 " + row.Code + " 选择打印机。", "Bad"); return; }
            }
            var removed = saved.Bindings.Select(b => b.Code).Except(config.Bindings.Select(b => b.Code)).ToArray();
            if (save && !Confirm("确定保存本机设置吗？" +
                (removed.Length == 0 ? "" : "将移除以下绑定及密钥：" + String.Join("、", removed) + "。已领取的任务仍可能出纸。") +
                (saved.HasServerKey && !config.Server ? "将清除本机服务器密钥。" : "") +
                (config.Bindings.Any(b => !b.Paused) ? "服务运行时，未暂停的打印机会自动接单，测试站任务也会实际出纸。" : ""))) return;
            Run(save ? "正在保存…" : "正在测试连接…", () => {
                if (!save) return Bridge.Test(config, server, supplied);
                Bridge.Save(config, server, supplied);
                return "设置已保存。服务停止时，请点击「启动服务」。";
            }, save);
        }
    }
}
