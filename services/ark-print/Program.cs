using System;
using System.Reflection;
using System.ServiceProcess;
using System.Threading;
using System.Windows;
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
[assembly: AssemblyTitle("方舟打印助手")]
[assembly: AssemblyCompany("LeShine")]
[assembly: AssemblyVersion("1.2.1.0")]
[assembly: AssemblyFileVersion("1.2.1.0")]

namespace ArkPrint
{
    internal sealed class PrintService : ServiceBase
    {
        readonly ManualResetEvent stop = new ManualResetEvent(false);
        Thread runner;
        internal PrintService()
        {
            ServiceName = Bridge.ServiceName;
            AutoLog = false;
            CanShutdown = true;
        }

        protected override void OnStart(string[] args)
        {
            stop.Reset();
            runner = new Thread(() => new Worker().Run(stop)) { IsBackground = true };
            runner.Start();
        }

        protected override void OnShutdown() { stop.Set(); }

        protected override void OnStop()
        {
            stop.Set();
            if (runner != null && !runner.Join(1000))
            {
                RequestAdditionalTime(45000);
                runner.Join(42000);
            }
        }
    }

    internal static class Program
    {
        [STAThread]
        static void Main()
        {
#if SERVICE
            ServiceBase.Run(new PrintService());
#else
            var args = Environment.GetCommandLineArgs();
            if (args.Length == 2 && args[1] == "--remove-login-tasks")
            {
                try { LoginTask.RemoveInstalled(); }
                catch (Exception) { Environment.ExitCode = 1; }
                return;
            }
            bool hidden = args.Length == 2 && args[1] == "--tray";
            try
            {
                bool first;
                using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset,
                    @"Local\LeShine.ArkPrint.Open", out first))
                {
                    if (!first)
                    {
                        if (!hidden) signal.Set();
                        return;
                    }
                    var app = new Application();
                    var ui = new ConsoleWindow();
                    app.MainWindow = ui.Window;
                    using (var tray = new ConsoleTray(ui, signal))
                    {
                        if (!hidden) ui.Window.Show();
                        app.Run();
                    }
                }
            }
            catch (Exception)
            {
                MessageBox.Show("无法启动管理窗口，请检查本机配置和安装文件，必要时使用安装程序修复。", "方舟打印助手", MessageBoxButton.OK, MessageBoxImage.Error);
            }
#endif
        }
    }
}
