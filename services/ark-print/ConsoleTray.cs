using System;
using System.Drawing;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using Forms = System.Windows.Forms;

namespace ArkPrint
{
    internal sealed class ConsoleTray : IDisposable
    {
        readonly Forms.NotifyIcon tray = new Forms.NotifyIcon();
        readonly Forms.ContextMenu menu = new Forms.ContextMenu();
        readonly Icon icon = Icon.ExtractAssociatedIcon(typeof(ConsoleTray).Assembly.Location);
        readonly RegisteredWaitHandle listener;

        internal ConsoleTray(ConsoleWindow ui, EventWaitHandle signal)
        {
            menu.MenuItems.Add("打开方舟打印助手", (s, e) => ui.Restore());
            menu.MenuItems.Add("-");
            menu.MenuItems.Add("退出", (s, e) => ui.ExitConsole());
            tray.Icon = icon;
            tray.Text = "方舟打印助手";
            tray.ContextMenu = menu;
            tray.MouseClick += (s, e) => { if (e.Button == Forms.MouseButtons.Left) ui.Restore(); };
            tray.Visible = true;
            listener = ThreadPool.RegisterWaitForSingleObject(signal, (s, timeout) =>
                ui.Window.Dispatcher.BeginInvoke(new Action(ui.Restore)), null, Timeout.Infinite, false);
        }

#if SELFTEST
        internal void TestExitMenu()
        {
            menu.MenuItems[2].PerformClick();
        }
#endif

        public void Dispose()
        {
            listener.Unregister(null);
            tray.Visible = false;
            tray.Dispose();
            menu.Dispose();
            icon.Dispose();
        }
    }

    internal sealed partial class ConsoleWindow
    {
        bool exiting;

        internal void Restore()
        {
            if (closed || exiting) return;
            foreach (Window dialog in Window.OwnedWindows)
                if (dialog.IsVisible) { dialog.Activate(); return; }
            if (!Window.IsVisible) Window.Show();
            if (Window.WindowState == WindowState.Minimized) Window.WindowState = WindowState.Normal;
            Window.Activate();
        }

        internal void ExitConsole()
        {
            if (closed || exiting) return;
            if (Window.OwnedWindows.Count > 0) { Restore(); return; }
            if (busy || editing) Restore();
            if (busy) { Message("操作尚未结束，请稍后再退出。", "Warn"); return; }
            if (editing && !Confirm("设置尚未保存，确定放弃修改并退出助手吗？")) return;
            exiting = true;
            Window.Close();
        }

        void WireLogin(ILoginTask login)
        {
            var box = Get<CheckBox>("StartOnLogin");
            var hint = Label("TrayHint");
            string normal = hint.Text;
            try { box.IsChecked = login.Enabled; }
            catch (Exception)
            {
                box.IsEnabled = false;
                hint.Text = "无法读取开机启动设置，请检查 Windows 任务计划程序。";
                hint.Foreground = Color("Bad");
                return;
            }
            box.Click += (s, e) => {
                bool enable = box.IsChecked == true;
                try
                {
                    login.SetEnabled(enable);
                    if (login.Enabled != enable) throw new InvalidOperationException();
                    hint.Text = normal;
                    hint.Foreground = Color("Muted");
                }
                catch (Exception)
                {
                    try { box.IsChecked = login.Enabled; }
                    catch (Exception) { box.IsChecked = !enable; box.IsEnabled = false; }
                    hint.Text = "开机启动设置未确认，请检查安装位置、管理员权限和任务计划程序。";
                    hint.Foreground = Color("Bad");
                }
            };
        }
    }
}
