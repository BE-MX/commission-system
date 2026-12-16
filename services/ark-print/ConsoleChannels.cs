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
            return String.IsNullOrEmpty(row.Name) || row.Name == row.Code ? row.Code : row.Name + " (" + row.Code + ")";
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
                AddButton(line, row.Paused ? "恢复" : "暂停", () => ChangeChannel(row.Code));
                AddButton(line, "改名", () => EditChannel(row));
                if (!row.Builtin)
                {
                    var reset = AddButton(line, "重置密钥", () => ResetKey(row));
                    reset.IsEnabled = row.Paused && !snapshot.Jobs.Any(j => j.Channel == row.Code && j.Status == "printing");
                    reset.ToolTip = "暂停渠道并等待打印中的任务结束后，才可重置密钥。";
                    ToolTipService.SetShowOnDisabled(reset, true);
                }
                Caption(line, (row.Paused ? "已暂停  ·  " : "已启用  ·  ") + Describe(row), row.Paused ? "Warn" : "OK");
            }
            foreach (string carrier in new[] { "DHL", "FEDEX" })
            {
                string target;
                var line = Line(routes);
                bool known = snapshot.Routes.TryGetValue(carrier, out target);
                AddButton(line, "更改渠道", () => SelectRoute(carrier, target)).IsEnabled =
                    known && snapshot.Channels.Any(c => !c.Paused && c.Code != target);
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
            foreach (var row in snapshot.Channels.Where(c => !c.Paused && c.Code != current))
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
            string key = null;
            Run("正在保存渠道…", () => {
                key = Bridge.Channel(id, title, create);
                return id + " 渠道已保存。";
            }, completed: () => { if (create) ShowKey(id, key); });
        }

        void ResetKey(ChannelRow row)
        {
            if (!Confirm("确定重置 " + Describe(row) + " 的打印密钥吗？旧密钥将立即失效，请在所有绑定该渠道的电脑上更新密钥后再恢复接单。")) return;
            string key = null;
            Run("正在重置密钥…", () => {
                key = Bridge.Rotate(row.Code);
                return row.Code + " 密钥已重置。";
            }, completed: () => ShowKey(row.Code, key));
        }

        void ShowKey(string code, string key)
        {
            if (String.IsNullOrEmpty(key)) { Message("未收到密钥，请刷新渠道状态后再处理。", "Bad"); return; }
            var panel = new StackPanel();
            Caption(panel, "密钥仅显示一次，请手动复制并妥善保存。关闭后无法再次查看。", "Warn");
            var field = new TextBox { Text = key, IsReadOnly = true, TextWrapping = TextWrapping.Wrap,
                Height = Double.NaN, MinHeight = 70, IsUndoEnabled = false };
            panel.Children.Add(field);
            Dialog(code + " 打印端密钥", panel, "关闭").ShowDialog();
            field.Clear();
        }
    }
}
