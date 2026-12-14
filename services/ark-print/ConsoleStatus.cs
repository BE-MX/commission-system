using System;
using System.Linq;
using System.Windows.Controls;
using System.Windows.Media;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        bool Connected { get { return Ready && snapshot.Holds.Count > 0; } }
        static string Channel(string name) { return name == "FEDEX" ? "FedEx" : name == "SERVER" ? "服务器" : name; }

        void ErrorBanner()
        {
            bool visible = menu.SelectedIndex != 3 && !String.IsNullOrWhiteSpace(snapshot.LocalError) && Ready;
            Show("Alert", visible);
            Label("AlertText").Text = snapshot.LocalError;
        }

        void Render()
        {
            ErrorBanner();
            string service = snapshot.ServiceState;
            Label("Service").Text = String.IsNullOrEmpty(service) ? "正在读取…" : service;
            Label("Service").Foreground = Color(service == "正在运行" ? "OK" : "Warn");
            Label("Machine").Text = saved.DeviceName;
            Label("CurrentMode").Text = !Ready ? "尚未配置" : saved.Mode == "SERVER" ? "服务器端" :
                                        saved.Mode == "BOTH" ? "服务器兼打印端" : "打印端";
            Label("Contact").Text = !Ready ? "尚未配置" : !Connected ? "尚未连接" :
                String.IsNullOrEmpty(snapshot.LastContact) ? "已连接方舟" : "上次联系  " + snapshot.LastContact;
            var run = Action("RunService");
            run.Content = service == "正在运行" ? "停止服务" : "启动服务";
            run.Style = (System.Windows.Style)Window.FindResource(service == "正在运行" ? (object)typeof(Button) : "Primary");
            run.IsEnabled = service == "正在运行" || (Ready && service == "已停止");
            Label("Connection").Text = !Ready ? "请先在「连接设置」中完成配置。" :
                (Connected ? (snapshot.Sandbox ? "已连接测试环境" : "已连接正式环境") : "尚未连接方舟") + "    " + saved.Url;
            Label("BindingInfo").Text = service == "未安装" ? "未找到 Windows 服务，请重新运行安装程序。" :
                !Ready ? "" : saved.Local ? Channel(saved.Carrier) + "    " + saved.Printer +
                (saved.Paused ? "    本机已暂停接单" : snapshot.Holds.ContainsKey(saved.Carrier) && snapshot.Holds[saved.Carrier] ?
                    "    渠道已暂停接单" : "") : "本机管理打印服务，不接收打印任务。";
            Show("BindingInfo", Label("BindingInfo").Text != "");
            Show("LocalActions", Ready && saved.Local);
            Action("Pause").Content = saved.Paused ? "恢复本机接单" : "暂停本机接单";
            Show("Channels", Ready && saved.Server);
            foreach (string name in new[] { "Dhl", "Fedex" })
            {
                bool hold;
                string key = name.ToUpperInvariant();
                bool known = snapshot.Holds.TryGetValue(key, out hold);
                Label(name + "Status").Text = Channel(key) + "    " + (!known ? "状态未知" : hold ? "已暂停" : "已启用");
                Label(name + "Status").Foreground = Color(!known ? "Muted" : hold ? "Warn" : "OK");
                Action(name).Content = hold ? "恢复" : "暂停";
                Action(name).IsEnabled = Ready && saved.Server && known;
            }
            ListDevices();
            ListJobs();
        }

        string Empty(string normal)
        {
            if (!Ready) return "请先完成连接设置。";
            return Connected ? normal : String.IsNullOrEmpty(snapshot.ServiceState) && String.IsNullOrEmpty(snapshot.LocalError) ? "正在读取方舟数据…" : "还没有收到方舟数据，请检查连接后刷新。";
        }

        void ListDevices()
        {
            var grid = Get<DataGrid>("Devices");
            var selected = grid.SelectedItem as DeviceItem;
            var items = snapshot.Devices.Select(d => new DeviceItem {
                Device = d, Tone = Color(!String.IsNullOrEmpty(d.Error) ? "Bad" : !d.Online ? "Muted" : d.Paused ? "Warn" : "OK")
            }).ToArray();
            grid.ItemsSource = items;
            grid.SelectedItem = selected == null ? null : items.FirstOrDefault(x =>
                x.Device.DeviceId == selected.Device.DeviceId && x.Role == selected.Role);
            if (grid.SelectedItem == null) grid.SelectedItem = items.FirstOrDefault(x => !String.IsNullOrEmpty(x.Error));
            Label("DeviceCount").Text = Connected ? items.Count(x => x.Device.Online) + " / " + items.Length + " 在线" : "";
            Show("DeviceEmpty", items.Length == 0);
            Label("DeviceEmpty").Text = Empty("暂无设备上报，请检查打印端服务是否已启动。");
            DeviceDetails();
        }

        void DeviceDetails()
        {
            var row = Get<DataGrid>("Devices").SelectedItem as DeviceItem;
            Label("DeviceDetail").Text = row == null ? "" : row.Error != "" ? row.Error :
                row.Role + "    " + row.DeviceName + "    " + row.Printer;
            Label("DeviceDetail").Foreground = Color(row != null && row.Error != "" ? "Bad" : "Muted");
            Show("DeviceDetail", !String.IsNullOrEmpty(Label("DeviceDetail").Text));
        }

        void ListJobs()
        {
            int page = menu.SelectedIndex;
            if (page != 1 && page != 2) return;
            var filter = Get<ComboBox>("Filter");
            string query = Get<TextBox>("Search").Text.Trim();
            var grid = Get<DataGrid>("Jobs");
            var selected = grid.SelectedItem as JobItem;
            var items = snapshot.Jobs.Where(j => (j.Status == "pending" || j.Status == "printing") == (page == 1))
                .Select(j => new JobItem { Job = j, Tone = Color(j.Status == "sent" ? "OK" :
                    j.Status == "cancelled" ? "Muted" : page == 1 ? "Blue" : "Bad") })
                .Where(x => (filter.SelectedIndex <= 0 || x.State == (string)filter.SelectedItem)
                    && (query == "" || x.SearchText.IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0)).ToArray();
            grid.ItemsSource = items;
            if (selected != null) grid.SelectedItem = items.FirstOrDefault(x => x.Id == selected.Id);
            Label("JobCount").Text = Connected ? items.Length + " 条" : "";
            Show("JobEmpty", items.Length == 0);
            Label("JobEmpty").Text = Empty(query != "" || filter.SelectedIndex > 0 ? "没有匹配的任务，请调整筛选条件。" :
                snapshot.Sandbox ? "测试环境不下发正式面单。" : page == 1 ? "当前没有等待或正在打印的任务。" : "暂无打印记录。");
            Show("CancelJob", page == 1 && saved.Server && Ready);
            JobDetails();
        }

        void JobDetails()
        {
            var row = Get<DataGrid>("Jobs").SelectedItem as JobItem;
            var info = Label("JobDetail");
            info.Foreground = Color(row != null && !String.IsNullOrEmpty(row.Error) ? "Bad" : "Muted");
            Action("CancelJob").IsEnabled = saved.Server && Connected && row != null && row.Job.Status == "pending";
            info.Text = row == null ? menu.SelectedIndex == 1 ? "选择任务可查看排队时间和打印机。" :
                "已提交表示 Windows 已接收任务，实际出纸请在打印机上核对。" :
                "任务 " + row.Id + "    " + row.TrackingNo + "    排队时间 " + row.Job.CreatedAt +
                (String.IsNullOrEmpty(row.Job.Printer) ? "" : "\n打印机    " + row.Job.Printer) +
                (String.IsNullOrEmpty(row.Error) ? "" : "\n" + row.Error);
        }

        void CancelJob()
        {
            var item = Get<DataGrid>("Jobs").SelectedItem as JobItem;
            if (busy || !Connected || !saved.Server || item == null || item.Job.Status != "pending") return;
            if (!Confirm("确定取消任务 " + item.Id + "（" + item.Carrier + " " + item.TrackingNo +
                "）的本次排队吗？运单将保留，已开始打印的任务无法撤回。")) return;
            Run("正在取消排队…", () => { Bridge.Cancel(item.Id); return "已取消本次排队，运单已保留。"; }, pending: Action("CancelJob"));
        }

        sealed class DeviceItem
        {
            public DeviceRow Device;
            public Brush Tone { get; set; }
            public string DeviceName { get { return Device.DeviceName; } }
            public string Role { get { return Channel(Device.Role); } }
            public string Printer { get { return Device.Printer; } }
            public string LastSeen { get { return Device.LastSeen; } }
            public string Error { get { return Device.Error; } }
            public string State { get { return !Device.Online ? "离线" : !String.IsNullOrEmpty(Error) ? "异常" : Device.Paused ? "已暂停" : Device.Role == "SERVER" ? "在线" : Device.Assigned ? "接单端" : "备用"; } }
        }

        sealed class JobItem
        {
            public JobRow Job;
            public Brush Tone { get; set; }
            public long Id { get { return Job.Id; } }
            public string Carrier { get { return Channel(Job.Carrier); } }
            public string TrackingNo { get { return Job.TrackingNo; } }
            public string DeviceName { get { return Job.DeviceName; } }
            public string UpdatedAt { get { return Job.UpdatedAt; } }
            public string Error { get { return Job.Error; } }
            public string SearchText { get { return String.Join(" ", Id, Carrier, TrackingNo, DeviceName, Job.Printer); } }
            public string State
            {
                get
                {
                    switch (Job.Status)
                    {
                        case "printing": return "打印中";
                        case "pending": return "等待打印";
                        case "sent": return "已提交";
                        case "failed": return "失败";
                        case "cancelled": return "已取消";
                        default: return "未知";
                    }
                }
            }
        }
    }
}
