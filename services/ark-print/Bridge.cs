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
            return p == null ? new Config() : p.Settings;
        }

        public static void Save(Config c, string serverKey, Dictionary<string,string> printerKeys)
        {
            var p = Profile.Compose(c, serverKey, printerKeys);
            foreach (var r in Receipt.Pending())
                if (!p.Keys.ContainsKey(r.Carrier) || p.Settings.Url != r.Url || p.Settings.DeviceId != r.DeviceId)
                    throw new InvalidOperationException(r.Carrier + " 打印回执还在等待发送，请恢复原连接并等待同步完成再切换。");
            try
            {
                Store.Prepare();
                Store.Put("Config", p);
            }
            catch (Exception) { throw new InvalidOperationException("配置保存失败，请使用本机管理员身份打开打印助手。"); }
        }

        public static string Test(Config c, string serverKey, Dictionary<string,string> printerKeys)
        {
            var p = Profile.Compose(c, serverKey, printerKeys);
            Snapshot s = null;
            if (p.Settings.Server) s = new Hub(p, "SERVER").Status();
            foreach (var row in p.Settings.Bindings)
            {
                s = new Hub(p, row.Code).Status();
                string error = Device.Check(row.Printer);
                if (!String.IsNullOrEmpty(error)) throw new InvalidOperationException(row.Code + " 服务器连接正常。" + error);
            }
            return "连接成功，" + (s.Sandbox ? "物流测试模式，正式面单停发，测试站任务仍会实际出纸。" : "正式环境。") +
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
                    var errors = new List<string>();
                    foreach (var role in p.Roles())
                    {
                        if (!p.Settings.Server || role == "SERVER")
                        {
                            try
                            {
                                var status = new Hub(p, role).Status();
                                s.Sandbox = status.Sandbox;
                                s.Devices.AddRange(status.Devices);
                                s.Jobs.AddRange(status.Jobs);
                                s.Channels.AddRange(status.Channels);
                                foreach (var item in status.Routes) s.Routes[item.Key] = item.Value;
                                foreach (var item in status.Holds) s.Holds[item.Key] = item.Value;
                            }
                            catch (HubError e) { errors.Add(role + " " + e.Message); }
                        }
                        var health = Store.Get<Health>("Health." + role);
                        if (health != null && health.Revision == p.Revision)
                        {
                            if (String.CompareOrdinal(health.LastContact, s.LastContact) > 0) s.LastContact = health.LastContact;
                            if (health.Error != "") errors.Add(role + " " + health.Error);
                        }
                    }
                    foreach (var pending in Receipt.Pending())
                        errors.Insert(0, pending.Carrier + (p.Keys.ContainsKey(pending.Carrier) && pending.Url == p.Settings.Url
                            ? " 有打印结果待回传，请勿重复打印。" : " 有回执待发送，请恢复原服务器和渠道绑定。"));
                    s.Jobs.Sort((x,y) => {
                        bool active = x.Status == "pending" || x.Status == "printing";
                        bool other = y.Status == "pending" || y.Status == "printing";
                        if (active != other) return active ? -1 : 1;
                        return active ? x.Id.CompareTo(y.Id) : y.Id.CompareTo(x.Id);
                    });
                    int history = s.Jobs.FindIndex(job => job.Status != "pending" && job.Status != "printing");
                    if (history >= 0 && s.Jobs.Count > history + 50)
                        s.Jobs.RemoveRange(history + 50, s.Jobs.Count - history - 50);
                    s.LocalError = String.Join(" ", errors);
                }
            }
            catch (InvalidOperationException e) { s.LocalError = e.Message; }
            s.ServiceState = ServiceState();
            return s;
        }

        static Wire.Payload Manage(string action, Dictionary<string,object> args)
        {
            var p = Profile.Current();
            if (p == null || !p.Settings.Server) throw new InvalidOperationException("请先配置服务器管理模式。");
            return new Hub(p, "SERVER").Post(action, args);
        }

        public static List<ChannelRow> Channels(string url, string key)
        {
            var p = new Profile { Settings = new Config { Url = Profile.Origin(url) }, ServerKey = Profile.DiscoveryKey(key) };
            var rows = new Hub(p, "SERVER").Post("channels").channels;
            if (rows == null || rows.Exists(row => row == null || !Profile.ValidCode(row.Code)))
                throw new InvalidOperationException("渠道列表无效，请核对服务器版本。");
            return rows;
        }

        public static Wire.Payload Channel(string code, string name, bool create, bool testSource = false)
        {
            var args = new Dictionary<string,object> { {"code",code}, {"name",name}, {"create",create} };
            if (create && testSource) args["test_source"] = true;
            return Manage("channel", args);
        }

        public static Wire.Payload Rotate(string code, bool source)
        {
            return Manage(source ? "rotate-source" : "rotate", new Dictionary<string,object> { {"code",code} });
        }

        public static void Route(string carrier, string channel)
        {
            Manage("route", new Dictionary<string,object> { {"carrier",carrier}, {"channel",channel} });
        }

        public static void Hold(string carrier, bool hold)
        {
            Manage("pause", new Dictionary<string,object> { {"carrier",carrier}, {"hold",hold} });
        }

        public static void Cancel(long id) { Manage("cancel", new Dictionary<string,object> { {"id", id} }); }

        public static Device.PrinterScan Printers() { return Device.ListPrinters(); }

        internal static string SavedPrinter(string printer)
        {
            var saved = Profile.Current();
            var row = saved == null || !saved.Settings.Local ? null : saved.Settings.Bindings.Find(binding =>
                String.Equals(binding.Printer, printer, StringComparison.OrdinalIgnoreCase));
            if (row == null) throw new InvalidOperationException("请先保存当前打印机设置。");
            return row.Printer;
        }

        public static void TestPage(string printer)
        {
            Device.TestPage(SavedPrinter(printer));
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
