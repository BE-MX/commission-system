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
            public string Name, Monitor;
            public IntPtr Description;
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

        private static HashSet<string> LocalPorts()
        {
            var ports = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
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
                    switch ((port.Monitor ?? "").ToLowerInvariant())
                    {
                        case "usb monitor":
                        case "standard tcp/ip port":
                        case "wsd port monitor":
                            ports.Add(port.Name);
                            break;
                    }
                }
                return ports;
            }
            finally { Marshal.FreeHGlobal(memory); }
        }

        private static bool Physical(string name, PrinterInfo2 info, HashSet<string> local)
        {
            const uint network = 0x10, fax = 0x4000, redirected = 0x8000;
            if (name != info.Name || (info.Attributes & (fax | redirected)) != 0 ||
                String.IsNullOrWhiteSpace(info.Driver) || String.IsNullOrWhiteSpace(info.Port) ||
                Regex.IsMatch(info.Driver, "pdf|xps|fax|onenote|document writer|virtual|虚拟|传真", RegexOptions.IgnoreCase) ||
                Regex.IsMatch(info.Port, @"[,\\/]|^(?:file|portprompt|nul):?$", RegexOptions.IgnoreCase)) return false;
            // The monitor on a shared printer belongs to the remote host.
            if ((info.Attributes & network) != 0 || name.StartsWith(@"\\", StringComparison.Ordinal))
                return Regex.IsMatch(info.Port, @"\A(?:(?:ip_)?\d{1,3}(?:\.\d{1,3}){3}(?:_\d+)?|wsd-[\w-]+|(?:usb|lpt|ne)\d+:?)\z",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
            return local.Contains(info.Port);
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

        public static string[] ListPrinters()
        {
            try
            {
                var result = new List<string>();
                var ports = LocalPorts();
                foreach (string name in PrinterSettings.InstalledPrinters)
                {
                    PrinterInfo2 info;
                    if (ReadQueue(name, out info) && Physical(name, info, ports)) result.Add(name);
                }
                result.Sort(StringComparer.CurrentCultureIgnoreCase);
                return result.ToArray();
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
                    if (name != printer) continue;
                    PrinterInfo2 info;
                    if (!ReadQueue(name, out info)) return "无法连接打印机，请检查共享连接和打印权限。";
                    if (!Physical(name, info, LocalPorts())) return "请选择实体打印机，无法确认当前打印机的端口或驱动。";
                    return Status(info.Attributes, info.Status);
                }
                return "找不到已选打印机，请检查安装情况或重新选择。";
            }
            catch (Exception) { return "无法读取打印机状态，请检查 Windows 打印服务。"; }
        }
    }
}
