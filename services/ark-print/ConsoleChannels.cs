using System;
using System.Linq;
using System.Windows;
using System.Windows.Controls;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        static string Describe(ChannelRow row)
        {
            string name = String.IsNullOrEmpty(row.Name) || row.Name == row.Code ? row.Code : row.Name + " (" + row.Code + ")";
            return row.test_source ? "测试站专用 · " + name : name;
        }

        string DisplayCode(string code)
        {
            var row = snapshot.Channels.FirstOrDefault(c => c.Code == code);
            return row == null ? code : Describe(row);
        }

        static DockPanel Line(Panel panel)
        {
            var line = new DockPanel { Margin = new Thickness(0,12,0,0) };
            panel.Children.Add(line);
            return line;
        }

        static Button AddButton(Panel panel, string title, Action click)
        {
            var button = new Button { Content = title, Margin = new Thickness(8,0,0,0), VerticalAlignment = VerticalAlignment.Center };
            DockPanel.SetDock(button, Dock.Right);
            button.Click += (s,e) => click();
            panel.Children.Add(button);
            return button;
        }

        TextBlock Caption(Panel panel, string text, string tone = "Ink")
        {
            var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center,
                Foreground = Color(tone), Margin = new Thickness(0,5,0,5) };
            panel.Children.Add(block);
            return block;
        }

        void RenderChannels()
        {
            var local = Get<StackPanel>("LocalActions");
            local.Children.Clear();
            if (Ready && saved.Local) foreach (var row in saved.Bindings)
            {
                var line = Line(local);
                AddButton(line, "测试页", () => PrintSample(row.Printer));
                AddButton(line, row.Paused ? "本机恢复" : "本机暂停", () => PauseLocal(row));
                bool held;
                bool known = snapshot.Holds.TryGetValue(row.Code, out held);
                var group = new StackPanel();
                line.Children.Add(group);
                Caption(group, DisplayCode(row.Code) + "  ·  " + row.Printer);
                Caption(group, (row.Paused ? "本机已暂停" : "本机已启用") + "  ·  " +
                    (!known ? "渠道状态未知" : held ? "渠道已暂停" : "渠道已启用"),
                    row.Paused || held || !known ? "Warn" : "OK");
            }
            Show("Channels", Ready && saved.Server);
            var channels = Get<StackPanel>("ChannelList");
            var routes = Get<StackPanel>("Routes");
            channels.Children.Clear();
            routes.Children.Clear();
            if (!Ready || !saved.Server) return;
            Action("NewChannel").IsEnabled = Connected;
            if (!Connected) { Caption(channels, Empty("暂无渠道。"), "Muted"); return; }
            foreach (var row in snapshot.Channels)
            {
                var line = Line(channels);
                AddButton(line, row.Paused ? "恢复" : "暂停", () => ChangeChannel(row));
                AddButton(line, "改名", () => EditChannel(row));
                bool idle = row.Paused && !snapshot.Jobs.Any(j => j.Channel == row.Code && j.Status == "printing");
                if (!row.Builtin && !row.test_source) AddReset(line, row, false, idle);
                Caption(line, (row.Paused ? "已暂停  ·  " : "已启用  ·  ") + Describe(row), row.Paused ? "Warn" : "OK");
                if (row.test_source)
                {
                    var actions = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0,5,0,0) };
                    channels.Children.Add(actions);
                    AddReset(actions, row, false, idle);
                    AddReset(actions, row, true, idle && !snapshot.Jobs.Any(j => j.Channel == row.Code && j.Status == "pending"));
                }
            }
            foreach (string carrier in new[] { "DHL", "FEDEX" })
            {
                string target;
                var line = Line(routes);
                bool known = snapshot.Routes.TryGetValue(carrier, out target);
                AddButton(line, "更改渠道", () => SelectRoute(carrier, target)).IsEnabled =
                    known && snapshot.Channels.Any(c => c.CanRoute(target));
                Caption(line, Channel(carrier) + "    →    " + (known ? DisplayCode(target) : "未读取到当前渠道"));
            }
        }

        Window Dialog(string title, StackPanel panel, string accept, Func<bool> validate = null)
        {
            var dialog = new Window { Owner = Window, Title = title, Width = 450, ResizeMode = ResizeMode.NoResize,
                SizeToContent = SizeToContent.Height, WindowStartupLocation = WindowStartupLocation.CenterOwner,
                FontFamily = Window.FontFamily, FontSize = Window.FontSize, ShowInTaskbar = false, Content = panel };
            dialog.Resources.MergedDictionaries.Add(Window.Resources);
            panel.Margin = new Thickness(22);
            var bar = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right,
                Margin = new Thickness(0,20,0,0) };
            panel.Children.Add(bar);
            if (accept != "关闭") AddButton(bar, "取消", () => dialog.DialogResult = false).IsCancel = true;
            var button = AddButton(bar, accept, () => { if (validate == null || validate()) dialog.DialogResult = true; });
            button.Style = (Style)Window.FindResource("Primary");
            button.IsDefault = accept != "关闭";
            return dialog;
        }

        void SelectRoute(string carrier, string current)
        {
            var panel = new StackPanel();
            Caption(panel, "当前渠道：" + DisplayCode(current));
            Caption(panel, "仅更改新任务，已排队的任务仍按原渠道打印。", "Muted");
            var picker = new ComboBox();
            foreach (var row in snapshot.Channels.Where(c => c.CanRoute(current)))
                picker.Items.Add(new ComboBoxItem { Content = Describe(row), Tag = row.Code });
            panel.Children.Add(picker);
            var dialog = Dialog("选择 " + Channel(carrier) + " 的打印渠道", panel, "确认更改");
            if (dialog.ShowDialog() != true) return;
            if (picker.SelectedItem == null) { Message("未选择新渠道，已保留原设置。", "Warn"); return; }
            string target = (string)((ComboBoxItem)picker.SelectedItem).Tag;
            Run("正在更改渠道…", () => {
                Bridge.Route(carrier, target);
                return Channel(carrier) + " 的新任务将交给 " + target + " 打印。";
            });
        }

        void EditChannel(ChannelRow row)
        {
            bool create = row == null;
            var panel = new StackPanel();
            Caption(panel, "渠道代码");
            var code = new TextBox { Text = create ? "" : row.Code, IsReadOnly = !create };
            panel.Children.Add(code);
            if (create) Caption(panel, "以字母开头，最多 8 位，可含数字、短横线和下划线。保存后不能修改代码。", "Muted");
            Caption(panel, "渠道名称（最多 48 字）");
            var name = new TextBox { Text = create ? "" : row.Name };
            panel.Children.Add(name);
            var test = new CheckBox { Content = "测试站专用（例如 QR1）", Margin = new Thickness(0,14,0,0) };
            if (create) panel.Children.Add(test);
            var hint = Caption(panel, "新渠道默认暂停。保存后不能更改用途。", "Muted");
            if (!create) hint.Visibility = row.test_source ? Visibility.Visible : Visibility.Collapsed;
            const string testHint = "测试站专用，不能分配快递面单。打印端须使用 1.2.0 或更高版本，恢复后会实际出纸。";
            if (!create && row.test_source) hint.Text = testHint;
            test.Checked += (s,e) => hint.Text = "新渠道默认暂停。" + testHint;
            test.Unchecked += (s,e) => hint.Text = "新渠道默认暂停。保存后不能更改用途。";
            var warning = Caption(panel, "", "Bad");
            string id = "", title = "";
            var dialog = Dialog(create ? "新增打印渠道" : "更改渠道名称", panel, create ? "新增并生成密钥" : "保存名称", () => {
                id = code.Text.Trim().ToUpperInvariant();
                title = name.Text.Trim();
                if (!Profile.ValidCode(id)) warning.Text = "请填写有效的渠道代码，不能使用 SERVER。";
                else if (create && snapshot.Channels.Any(c => c.Code == id)) warning.Text = "该代码已使用，请更换。";
                else if (title.Length == 0 || title.Count(c => !Char.IsLowSurrogate(c)) > 48)
                    warning.Text = "请填写渠道名称，最多 48 字。";
                else return true;
                return false;
            });
            if (dialog.ShowDialog() != true) return;
            bool source = create && test.IsChecked == true;
            Wire.Payload result = null;
            Run("正在保存渠道…", () => {
                result = Bridge.Channel(id, title, create, source);
                return id + (create ? " 渠道已新增，当前已暂停。" : " 渠道名称已保存。");
            }, completed: () => { if (create) ShowKeys(id, result, true, source); });
        }

        void AddReset(Panel panel, ChannelRow row, bool source, bool enabled)
        {
            string title = source ? "重置提交密钥" : row.test_source ? "重置打印端密钥" : "重置密钥";
            var button = AddButton(panel, title, () => ResetKey(row, source));
            button.IsEnabled = enabled;
            button.ToolTip = source ? "请先暂停渠道，确保没有等待或正在打印的任务，再重置测试站提交密钥。"
                : "暂停渠道并等待打印中的任务结束后，才可重置打印端密钥。";
            ToolTipService.SetShowOnDisabled(button, true);
        }

        void ResetKey(ChannelRow row, bool source)
        {
            string kind = source ? "测试站提交密钥" : "打印端密钥";
            string effect = source ? "请在测试站更新提交密钥，打印端无需调整。"
                : "请在所有绑定该渠道的电脑上更新打印端密钥后再恢复接单。";
            if (!Confirm("确定重置 " + Describe(row) + " 的" + kind + "吗？原" + kind + "将立即失效。" + effect)) return;
            Wire.Payload result = null;
            Run("正在重置密钥…", () => {
                result = Bridge.Rotate(row.Code, source);
                return row.Code + " " + kind + "已重置。";
            }, completed: () => ShowKeys(row.Code, result, !source, source));
        }

        void KeyField(StackPanel panel, string title, string key)
        {
            Caption(panel, title);
            if (String.IsNullOrWhiteSpace(key))
            {
                Caption(panel, "未收到此密钥，请刷新渠道状态后再处理。", "Bad");
                return;
            }
            var field = new TextBox { Text = key, IsReadOnly = true, TextWrapping = TextWrapping.Wrap,
                MinHeight = 65, IsUndoEnabled = false };
            System.Windows.Automation.AutomationProperties.SetName(field, title);
            panel.Children.Add(field);
        }

        void ShowKeys(string code, Wire.Payload result, bool printer, bool source)
        {
            var panel = new StackPanel();
            Caption(panel, "密钥仅显示一次，请手动复制并妥善保存。关闭后无法再次查看。", "Warn");
            if (printer) KeyField(panel, "打印端密钥 · 在打印电脑连接办公室网址后识别并绑定", result.key);
            if (source) KeyField(panel, "测试站提交密钥 · 仅用于测试站服务配置", result.submit_key);
            try { Dialog(code + " 渠道密钥", panel, "关闭").ShowDialog(); }
            finally
            {
                foreach (var field in panel.Children.OfType<TextBox>()) field.Clear();
                result.key = result.submit_key = null;
            }
        }
    }
}
