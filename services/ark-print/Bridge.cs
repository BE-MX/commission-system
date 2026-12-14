using System;
using System.Collections.Generic;
using System.ServiceProcess;

namespace ArkPrint
{
    internal static class Bridge
    {
        internal const string ServiceName = "ArkPrint";
        public static Config Load()
        {
            var p = Profile.Current();
            return p == null ? new Config { Paused = true } : p.Settings;
        }

        public static void Save(Config c, string serverKey, string printerKey)
        {
            var p = Profile.Compose(c, serverKey, printerKey);
            var r = Store.Get<Receipt>("Receipt");
            if (r != null && (!p.Settings.Local || p.Settings.Carrier != r.Carrier || p.Settings.Url != r.Url))
                throw new InvalidOperationException("打印回执还在等待发送，请恢复原连接并等待同步完成再切换。");
            try
            {
                Store.Prepare();
                Store.Put("Config", p);
            }
            catch (Exception) { throw new InvalidOperationException("配置保存失败，请使用本机管理员身份打开打印助手。"); }
        }

        public static string Test(Config c, string serverKey, string printerKey)
        {
            var p = Profile.Compose(c, serverKey, printerKey);
            Snapshot s = null;
            if (p.Settings.Server) s = new Hub(p, "SERVER").Status();
            if (p.Settings.Local)
            {
                s = new Hub(p, p.Settings.Carrier).Status();
                string error = Device.Check(p.Settings.Printer);
                if (!String.IsNullOrEmpty(error)) throw new InvalidOperationException("服务器连接正常。" + error);
            }
            return "连接成功，" + (s.Sandbox ? "测试环境，不下发正式面单。" : "正式环境。") +
                (p.Settings.Local ? "本机打印机检查通过。" : "");
        }

        public static Snapshot Read()
        {
            var s = new Snapshot();
            try
            {
                var p = Profile.Current();
                if (p == null) s.LocalError = "请先保存服务器连接设置。";
                else
                {
                    var health = Store.Get<Health>("Health");
                    try { s = new Hub(p, p.Settings.Server ? "SERVER" : p.Settings.Carrier).Status(); }
                    catch (HubError e) { s.LocalError = e.Message; }
                    if (health != null && health.Revision == p.Revision)
                    {
                        s.LastContact = health.LastContact;
                        if (s.LocalError == "") s.LocalError = health.Error;
                    }
                    if (Store.Get<Receipt>("Receipt") != null)
                        s.LocalError = "有打印结果待回传，请勿重复打印。" + s.LocalError;
                }
            }
            catch (InvalidOperationException e) { s.LocalError = e.Message; }
            s.ServiceState = ServiceState();
            return s;
        }

        static void Manage(string action, Dictionary<string,object> args)
        {
            var p = Profile.Current();
            if (p == null || !p.Settings.Server) throw new InvalidOperationException("请先配置服务器管理模式。");
            new Hub(p, "SERVER").Post(action, args);
        }

        public static void Hold(string carrier, bool hold)
        {
            Manage("pause", new Dictionary<string,object> { {"carrier",carrier}, {"hold",hold} });
        }

        public static void Cancel(long id) { Manage("cancel", new Dictionary<string,object> { {"id", id} }); }

        public static string[] Printers() { return Device.ListPrinters(); }

        public static void TestPage(string printer)
        {
            var saved = Profile.Current();
            if (saved == null || !saved.Settings.Local || saved.Settings.Printer != printer)
                throw new InvalidOperationException("请先保存当前打印机设置。");
            Device.TestPage(printer);
        }

        public static string ServiceState()
        {
            try
            {
                using (var service = new ServiceController(ServiceName))
                {
                    switch (service.Status)
                    {
                        case ServiceControllerStatus.Running: return "正在运行";
                        case ServiceControllerStatus.StartPending: return "正在启动";
                        case ServiceControllerStatus.Stopped: return "已停止";
                        case ServiceControllerStatus.StopPending: return "正在停止";
                        default: return "未知";
                    }
                }
            }
            catch (InvalidOperationException) { return "未安装"; }
            catch (Exception) { return "未知"; }
        }

        public static void SetRunning(bool running)
        {
            try
            {
                using (var service = new ServiceController(ServiceName))
                {
                    var target = running ? ServiceControllerStatus.Running : ServiceControllerStatus.Stopped;
                    if (service.Status == target) return;
                    if (running) service.Start(); else service.Stop();
                    service.WaitForStatus(target, TimeSpan.FromSeconds(50));
                }
            }
            catch (Exception) { throw new InvalidOperationException("服务操作未完成，请检查安装和权限，稍后刷新状态。"); }
        }
    }
}
