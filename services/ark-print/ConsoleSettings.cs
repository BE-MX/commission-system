using System;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Controls;

namespace ArkPrint
{
    internal sealed partial class ConsoleWindow
    {
        string[] printers = new string[0];
        string scanError = "";
        string InputUrl { get { return Get<TextBox>("Url").Text.Trim(); } }
        string Mode { get { return Get<RadioButton>("ServerMode").IsChecked == true ? "SERVER" :
                                    Get<RadioButton>("BothMode").IsChecked == true ? "BOTH" : "PRINTER"; } }
        string Carrier { get { return Get<ComboBox>("Carrier").SelectedIndex == 1 ? "FEDEX" : "DHL"; } }

        void WireSettings()
        {
            foreach (string name in new[] { "ServerMode", "PrinterMode", "BothMode" })
                Get<RadioButton>(name).Checked += (s, e) => Edited();
            Get<TextBox>("Url").TextChanged += (s, e) => {
                Get<PasswordBox>("ServerKey").Clear();
                Get<PasswordBox>("PrinterKey").Clear();
                Edited();
            };
            Get<ComboBox>("Carrier").SelectionChanged += (s, e) => {
                Get<PasswordBox>("PrinterKey").Clear();
                if (!filling) Get<ComboBox>("Printer").SelectedItem = null;
                Edited();
            };
            Get<ComboBox>("Printer").SelectionChanged += (s, e) => Edited();
            Get<CheckBox>("Paused").Click += (s, e) => Edited();
            foreach (var name in new[] { "ServerKey", "PrinterKey" })
                Get<PasswordBox>(name).PasswordChanged += (s, e) => Edited();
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
            Get<ComboBox>("Carrier").SelectedIndex = saved.Carrier == "FEDEX" ? 1 : 0;
            Get<CheckBox>("Paused").IsChecked = saved.Paused;
            SetPrinterList(saved.Printer);
            filling = editing = false;
            Hints();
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
                                     Mode == "PRINTER" ? "通过本机打印机接收并打印一个快递渠道的面单。" :
                                     "管理所有渠道和设备，同时使用本机打印机处理一个渠道。";
            bool same = String.Equals(InputUrl.TrimEnd('/'), saved.Url.TrimEnd('/'), StringComparison.OrdinalIgnoreCase);
            const string reuse = "已保存。留空沿用，填写后替换。";
            Label("ServerHint").Text = same && saved.HasServerKey ? reuse : "填写管理员提供的服务器管理密钥。";
            Label("PrinterHint").Text = same && saved.HasPrinterKey && Carrier == saved.Carrier ? reuse :
                "填写 " + Channel(Carrier) + " 专用的打印密钥。";
            string picked = (string)Get<ComboBox>("Printer").SelectedItem;
            Label("ModelHint").Text = scanning ? "正在查找本机打印机…" :
                scanError != "" ? scanError :
                printers.Length == 0 ? "未找到可用的打印机。请检查驱动和连接，再刷新列表。" :
                picked != null && !printers.Contains(picked) ? "未找到已保存的打印机，请检查连接或重新选择。" :
                "建议使用 " + (Carrier == "DHL" ? "4BARCODE 4B-2074A" : "TSC TDP-245 Plus") + "，请核对实际设备。";
            Show("Discard", editing);
        }

        void SetPrinterList(string selected)
        {
            var combo = Get<ComboBox>("Printer");
            combo.ItemsSource = String.IsNullOrWhiteSpace(selected) || printers.Contains(selected)
                ? printers : printers.Concat(new[] { selected }).ToArray();
            combo.SelectedItem = selected;
        }

        async void Scan()
        {
            if (scanning) return;
            scanning = true;
            Action("Scan").IsEnabled = false;
            Hints();
            try
            {
                printers = await Task.Run(() => Bridge.Printers());
                scanError = "";
                filling = true;
                SetPrinterList((string)Get<ComboBox>("Printer").SelectedItem);
            }
            catch (Exception ex) { scanError = Reason(ex); }
            finally
            {
                scanning = filling = false;
                Action("Scan").IsEnabled = true;
                Hints();
            }
        }

        Config Draft()
        {
            return new Config {
                Url = InputUrl, Mode = Mode, Carrier = Carrier, DeviceId = saved.DeviceId, DeviceName = saved.DeviceName,
                Printer = Mode == "SERVER" ? "" : (string)Get<ComboBox>("Printer").SelectedItem ?? "",
                Paused = Mode != "SERVER" && Get<CheckBox>("Paused").IsChecked == true
            };
        }

        void Apply(bool save)
        {
            var config = Draft();
            string server = config.Server ? Get<PasswordBox>("ServerKey").Password : "";
            string printer = config.Local ? Get<PasswordBox>("PrinterKey").Password : "";
            if (config.Local && config.Printer == "")
            {
                Get<ComboBox>("Printer").Focus();
                Message("请选择本机打印机。", "Bad");
                return;
            }
            if (save && (Ready || snapshot.ServiceState != "已停止") && !Confirm("保存后本机服务将使用新设置。" +
                ((saved.HasPrinterKey && !config.Local) || (saved.HasServerKey && !config.Server) ? "移除的角色将清除相应密钥。" : "") +
                (config.Local && !config.Paused ? "运行中的打印端会自动接单。" : "") + "确定保存吗？")) return;
            Run(save ? "正在保存…" : "正在测试连接…", () => {
                if (!save) return Bridge.Test(config, server, printer);
                Bridge.Save(config, server, printer);
                return "设置已保存。服务停止时，请点击「启动服务」。";
            }, save);
        }
    }
}
