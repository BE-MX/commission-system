using System;
using System.Collections.Generic;
using System.Drawing.Printing;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace ArkPrint
{
    internal static partial class Device
    {
        private sealed class DeviceError : InvalidOperationException
        {
            internal DeviceError(string message) : base(message) { }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct PrinterInfo2
        {
            public IntPtr Server;
            public string Name;
            public IntPtr Share;
            public string Port, Driver;
            public IntPtr Comment, Location, DevMode, Separator, Processor, DataType, Parameters, Security;
            public uint Attributes, Priority, DefaultPriority, StartTime, UntilTime, Status, Jobs, AveragePpm;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct PortInfo2
        {
            public string Name, Monitor, Description;
            public uint Type, Reserved;
        }

        [DllImport("winspool.drv", CharSet = CharSet.Unicode)]
        private static extern bool OpenPrinter(string name, out IntPtr handle, IntPtr defaults);
        [DllImport("winspool.drv", CharSet = CharSet.Unicode)]
        private static extern bool GetPrinter(IntPtr handle, int level, IntPtr buffer, int size, out int needed);
        [DllImport("winspool.drv")]
        private static extern bool ClosePrinter(IntPtr handle);
        [DllImport("winspool.drv", CharSet = CharSet.Unicode)]
        private static extern bool EnumPorts(string server, int level, IntPtr buffer, int size, out int needed, out int count);

        private static Dictionary<string, PortInfo2> LocalPorts()
        {
            var ports = new Dictionary<string, PortInfo2>(StringComparer.OrdinalIgnoreCase);
            int size, count;
            EnumPorts(null, 2, IntPtr.Zero, 0, out size, out count);
            if (size <= 0) return ports;
            IntPtr memory = Marshal.AllocHGlobal(size);
            try
            {
                if (!EnumPorts(null, 2, memory, size, out size, out count)) return ports;
                int step = Marshal.SizeOf(typeof(PortInfo2));
                for (int i = 0; i < count; ++i)
                {
                    var port = (PortInfo2)Marshal.PtrToStructure(IntPtr.Add(memory, i * step), typeof(PortInfo2));
                    if (!String.IsNullOrWhiteSpace(port.Name)) ports[port.Name] = port;
                }
                return ports;
            }
            finally { Marshal.FreeHGlobal(memory); }
        }

        private static bool SupportedPort(PrinterInfo2 info, Dictionary<string, PortInfo2> local)
        {
            const uint redirected = 4;
            PortInfo2 port;
            if (!local.TryGetValue(info.Port, out port) || (port.Type & redirected) != 0) return false;
            string monitor = (port.Monitor ?? "").Trim().ToLowerInvariant();
            if (monitor == "usb monitor" || monitor == "standard tcp/ip port" || monitor == "wsd port monitor")
                return true;

            // Local Monitor accepts arbitrary file destinations. A USB-looking name
            // alone is not proof of hardware. Check the monitor or device description.
            const RegexOptions options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
            if (!Regex.IsMatch(info.Port, @"\Ausb[0-9]{3,}:?\z", options) ||
                Regex.IsMatch(monitor, @"\Alocal (monitor|port)\z|本地端口|file|文件|pdf|xps|fax|onenote|传真|virtual|虚拟", options))
                return false;
            string description = (port.Description ?? "").Trim();
            // Windows calls real USB queues "USB 虚拟打印机端口". Some label
            // drivers instead report the model, with spaces removed.
            if (Regex.IsMatch(description, "file|文件|pdf|xps|fax|onenote|传真", options)) return false;
            return monitor.Contains("usb") || description.StartsWith("USB ", StringComparison.OrdinalIgnoreCase) ||
                String.Equals(description.Replace(" ", ""), info.Driver.Replace(" ", ""), StringComparison.OrdinalIgnoreCase);
        }

        private static string Exclusion(string name, PrinterInfo2 info, Dictionary<string, PortInfo2> local)
        {
            const uint network = 0x10, fax = 0x4000, redirected = 0x8000;
            const RegexOptions options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
            if (!String.Equals(name, info.Name, StringComparison.OrdinalIgnoreCase))
                return "Windows 返回的打印队列名称不一致，请刷新列表。";
            if ((info.Attributes & redirected) != 0) return "远程桌面重定向设备，请在连接打印机的电脑上配置。";
            if (String.IsNullOrWhiteSpace(info.Driver) || String.IsNullOrWhiteSpace(info.Port))
                return "Windows 未返回驱动或端口，请检查驱动安装。";
            if ((info.Attributes & fax) != 0 || Regex.IsMatch(info.Driver,
                "pdf|xps|fax|onenote|document writer|virtual|虚拟|传真", options))
                return "虚拟打印机或传真设备，不能用于面单打印。";
            if (info.Port.Contains(",")) return "已启用打印机池，请为面单选择单独的打印队列。";
            if (Regex.IsMatch(info.Port, @"[\\/]|^(?:file|portprompt|nul):?$", options))
                return "文件或路径端口，不能用于面单打印。";
            // The monitor on a shared printer belongs to the remote host.
            bool shared = (info.Attributes & network) != 0 || name.StartsWith(@"\\", StringComparison.Ordinal);
            bool supported = shared ? Regex.IsMatch(info.Port,
                @"\A(?:(?:ip_)?\d{1,3}(?:\.\d{1,3}){3}(?:_\d+)?|wsd-[\w-]+|(?:usb|lpt|ne)\d+:?)\z", options)
                : SupportedPort(info, local);
            return supported ? "" : "无法确认是实体打印端口，请核对 Windows 打印机属性中的端口。";
        }

        private static bool ReadQueue(string name, out PrinterInfo2 info)
        {
            info = new PrinterInfo2();
            IntPtr handle;
            if (!OpenPrinter(name, out handle, IntPtr.Zero)) return false;
            try
            {
                int size;
                GetPrinter(handle, 2, IntPtr.Zero, 0, out size);
                if (size < Marshal.SizeOf(typeof(PrinterInfo2))) return false;
                IntPtr memory = Marshal.AllocHGlobal(size);
                try
                {
                    if (!GetPrinter(handle, 2, memory, size, out size)) return false;
                    info = (PrinterInfo2)Marshal.PtrToStructure(memory, typeof(PrinterInfo2));
                    return true;
                }
                finally { Marshal.FreeHGlobal(memory); }
            }
            finally { ClosePrinter(handle); }
        }

        private static string Status(uint attributes, uint status)
        {
            if ((status & 0x10) != 0) return "打印机缺纸，请装入面单纸。";
            if ((status & 0x08) != 0) return "打印机卡纸，请清理后检查纸张。";
            if ((attributes & 0x400) != 0 || (status & (0x80 | 0x1000 | 0x800000)) != 0)
                return "打印机离线，请检查电源、连接和共享主机。";
            if ((status & 1) != 0) return "打印队列已暂停，请在 Windows 中恢复打印。";
            if ((status & 0x400000) != 0) return "打印机盖未关闭。";
            if ((status & (0x02 | 0x04 | 0x20 | 0x40 | 0x800 | 0x40000 | 0x80000 | 0x100000 | 0x200000)) != 0)
                return "打印机异常，请检查纸张、耗材和 Windows 打印队列。";
            return "";
        }

        internal sealed class PrinterScan
        {
            internal readonly List<string> Available = new List<string>();
            internal readonly List<string> Excluded = new List<string>();
        }

        public static PrinterScan ListPrinters()
        {
            try
            {
                var result = new PrinterScan();
                var ports = LocalPorts();
                foreach (string name in PrinterSettings.InstalledPrinters)
                {
                    PrinterInfo2 info;
                    string reason = ReadQueue(name, out info) ? Exclusion(name, info, ports)
                        : "无法读取打印队列，请检查连接和打印权限。";
                    if (reason.Length == 0) result.Available.Add(name);
                    else
                    {
                        string port = info.Port ?? "";
                        string label = Regex.IsMatch(port, @"\A[\w.:-]{1,64}\z") ? "（" + port + "）" : "";
                        PortInfo2 source;
                        if (label != "" && ports.TryGetValue(port, out source) && !String.IsNullOrWhiteSpace(source.Monitor))
                            label += "  " + source.Monitor;
                        result.Excluded.Add(name + label + "  " + reason);
                    }
                }
                result.Available.Sort(StringComparer.CurrentCultureIgnoreCase);
                return result;
            }
            catch (Exception) { throw new DeviceError("无法读取打印机列表，请检查 Windows 打印服务。"); }
        }

        public static string Check(string printer)
        {
            if (String.IsNullOrWhiteSpace(printer) || printer.Contains("\0")) return "请选择已安装的实体打印机。";
            try
            {
                // Never open an arbitrary UNC path or substitute the default printer.
                foreach (string name in PrinterSettings.InstalledPrinters)
                {
                    if (!String.Equals(name, printer, StringComparison.OrdinalIgnoreCase)) continue;
                    PrinterInfo2 info;
                    if (!ReadQueue(name, out info)) return "无法连接打印机，请检查共享连接和打印权限。";
                    string reason = Exclusion(name, info, LocalPorts());
                    if (reason.Length > 0) return reason;
                    return Status(info.Attributes, info.Status);
                }
                return "找不到已选打印机，请检查安装情况或重新选择。";
            }
            catch (Exception) { return "无法读取打印机状态，请检查 Windows 打印服务。"; }
        }
    }
}
