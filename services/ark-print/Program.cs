using System;
using System.Reflection;
using System.ServiceProcess;
using System.Threading;
using System.Windows;
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
[assembly: AssemblyTitle("方舟打印助手")]
[assembly: AssemblyCompany("LeShine")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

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
            try
            {
                bool first;
                using (var single = new Mutex(false, @"Global\LeShine.ArkPrint.Console", out first))
                {
                    if (!first)
                    {
                        MessageBox.Show("管理窗口已打开，请在当前电脑上切回原窗口。", "方舟打印助手");
                        return;
                    }
                    var app = new Application();
                    app.Run(new ConsoleWindow().Window);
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
