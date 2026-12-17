using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Text;

namespace ArkPrint
{
    internal static partial class Device
    {
        // A synthetic 4x6 label, with no actual waybill number or customer details.
        private const string TestMarks =
            "1 w 12 12 264 408 re S 24 396 240 2 re f\n" +
            "BT /F1 26 Tf 33 345 Td (ARK PRINT TEST) Tj ET\n" +
            "BT /F1 14 Tf 36 310 Td (4 x 6 in    /    101.6 x 152.4 mm) Tj ET\n" +
            "BT /F1 16 Tf 36 148 Td (TEST ONLY) Tj ET\n" +
            "BT /F1 14 Tf 36 126 Td (NOT A SHIPPING LABEL) Tj ET\n" +
            "36 60 144 1 re f 36 54 1 12 re f 179 54 1 12 re f\n" +
            "BT /F1 12 Tf 36 36 Td (2 in    /    50.8 mm) Tj ET\n";

        private static string TestContent()
        {
            var marks = new StringBuilder(TestMarks);
            for (int x = 36; x < 250; x += 6) marks.Append(x).Append(" 208 2 60 re f\n");
            return marks.ToString();
        }

        private static byte[] Sample(string[] sizes, params string[] contents)
        {
            var objects = new List<string> { "<< /Type /Catalog /Pages 2 0 R >>", "",
                "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>" };
            var pages = new StringBuilder();
            for (int i = 0; i < sizes.Length; i++)
            {
                int pageId = objects.Count + 1;
                pages.Append(pageId).Append(" 0 R ");
                objects.Add("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 " + sizes[i] +
                    "] /Resources << /Font << /F1 3 0 R >> >> /Contents " + (pageId + 1) + " 0 R >>");
                objects.Add("<< /Length " + contents[i].Length + " >>\nstream\n" + contents[i] + "\nendstream");
            }
            objects[1] = "<< /Type /Pages /Count " + sizes.Length + " /Kids [" + pages + "] >>";
            var file = new StringBuilder("%PDF-1.4\n");
            var xref = new StringBuilder("xref\n0 " + (objects.Count + 1) + "\n0000000000 65535 f \n");
            for (int i = 0; i < objects.Count; ++i)
            {
                xref.Append(file.Length.ToString("D10", CultureInfo.InvariantCulture)).Append(" 00000 n \n");
                file.Append(i + 1).Append(" 0 obj\n").Append(objects[i]).Append("\nendobj\n");
            }
            int start = file.Length;
            file.Append(xref).Append("trailer\n<< /Size ").Append(objects.Count + 1)
                .Append(" /Root 1 0 R >>\nstartxref\n").Append(start).Append("\n%%EOF\n");
            return Encoding.ASCII.GetBytes(file.ToString());
        }

        public static void TestPage(string printer)
        {
            Print(Sample(new[] { "288 432" }, TestContent()), printer, "Ark - 打印测试");
        }

        private static void AssertDevice(bool ok, string detail)
        {
            if (!ok) throw new DeviceError("打印组件自检失败，" + detail + "。");
        }

        private static void MustReject(byte[] pdf)
        {
            try { Render(pdf); }
            catch (DeviceError) { return; }
            throw new DeviceError("打印组件自检失败，未拦截无效面单。");
        }

        private static bool Physical(string name, PrinterInfo2 info, Dictionary<string, PortInfo2> local)
        {
            return Exclusion(name, info, local).Length == 0;
        }

        // Memory only. Never enumerate/open printers or call StartDoc, even on failure.
        public static void SelfTest()
        {
            var ports = new Dictionary<string, PortInfo2>(StringComparer.OrdinalIgnoreCase) {
                { "USB009", new PortInfo2 { Monitor = "厂商端口", Description = "4BARCODE4B-2074A", Type = 3 } },
                { "USB002", new PortInfo2 { Description = "USB 虚拟打印机端口", Type = 3 } }
            };
            var dhl = new PrinterInfo2 { Name = "DHL", Port = "USB009", Driver = "4BARCODE 4B-2074A" };
            var fedex = new PrinterInfo2 { Name = "FedEx", Port = "USB002", Driver = "TSC TDP-245 Plus" };
            AssertDevice(Physical("DHL", dhl, ports) && Physical("FedEx", fedex, ports) &&
                !Physical("Default", dhl, ports) && Check("").Length > 0, "本机打印队列校验异常");
            AssertDevice(Physical("dhl", dhl, ports), "打印机名称大小写匹配异常");
            var thermal = fedex;
            thermal.Name = thermal.Driver;
            AssertDevice(Physical("TSC TDP-245 Plus", thermal, ports), "TSC 设备未列出");
            thermal = dhl;
            thermal.Name = thermal.Driver;
            AssertDevice(Physical("4BARCODE 4B-2074A", thermal, ports), "4BARCODE 设备未列出");
            var probes = new Dictionary<string, PortInfo2>();
            foreach (string monitor in new[] { "USB Monitor", "USB 监视器", "Vendor USB Monitor" })
            {
                probes[dhl.Port] = new PortInfo2 { Monitor = monitor, Type = 3 };
                AssertDevice(Physical(dhl.Name, dhl, probes), "USB 打印端口识别异常");
            }
            foreach (string monitor in new[] { null, "", "Unknown", "Local Monitor", "Vendor Virtual USB Monitor", "Print to File Monitor" })
            {
                probes[dhl.Port] = new PortInfo2 { Monitor = monitor, Type = 3 };
                AssertDevice(!Physical(dhl.Name, dhl, probes), "未核实的 USB 端口被放行");
            }
            probes[dhl.Port] = new PortInfo2 { Description = "4BARCODE4B-2074A", Type = 3 };
            AssertDevice(Physical(dhl.Name, dhl, probes), "缺少监视器名称时未识别匹配的 USB 型号");
            probes[dhl.Port] = new PortInfo2 { Description = "USB File Output", Type = 3 };
            AssertDevice(!Physical(dhl.Name, dhl, probes), "未拦截 USB 文件输出");
            probes[dhl.Port] = new PortInfo2 { Monitor = "USB Monitor", Type = 5 };
            AssertDevice(!Physical(dhl.Name, dhl, probes), "未拦截重定向端口");
            var unsafeQueue = dhl;
            unsafeQueue.Port = "USB009,USB002";
            AssertDevice(!Physical("DHL", unsafeQueue, ports), "未拦截打印池");
            unsafeQueue = dhl;
            unsafeQueue.Attributes = 0x8000;
            AssertDevice(!Physical("DHL", unsafeQueue, ports), "未拦截远程桌面重定向");
            unsafeQueue = dhl;
            unsafeQueue.Driver = "Kingsoft Virtual Printer Driver";
            AssertDevice(!Physical("DHL", unsafeQueue, ports), "未拦截本机虚拟驱动");
            fedex.Name = @"\\PACK-A\FedEx";
            fedex.Attributes = 0x10;
            ports.Clear();
            AssertDevice(Physical(fedex.Name, fedex, ports) && !Physical(dhl.Name, dhl, ports), "共享打印机校验异常");
            fedex.Port = "FILE:";
            AssertDevice(!Physical(fedex.Name, fedex, ports), "未拦截文件端口");
            fedex.Port = "USB002";
            fedex.Driver = "Microsoft Print to PDF";
            AssertDevice(!Physical(fedex.Name, fedex, ports), "未拦截虚拟驱动");
            AssertDevice(Status(0, 0x80).Contains("离线") && Status(0x400, 0).Contains("离线") &&
                Status(0, 0x800000).Contains("离线") && Status(0, 0x10).Contains("缺纸") && Status(0, 0x400) == "", "打印机状态校验异常");

            const string block = "40 100 270 414 re f\n";
            var pages = Render(Sample(new[] { "288 432", "612 792", "612 792", "432 288" },
                TestContent(), block, block + "510 10 1 1 re f\n", "0 0 144 72 re f\n"));
            AssertDevice(pages.Length == 4 && pages[0].Crop == new Rectangle(0, 0, 1200, 1800), "原始纸张尺寸异常");
            AssertDevice(Math.Abs(pages[1].Crop.Width - 1185) <= 2 && Math.Abs(pages[1].Crop.Height - 1785) <= 2 &&
                pages[2].Crop == new Rectangle(0, 0, 2550, 3300), "大纸面单裁剪异常");
            bool rotate;
            Rectangle dest = Fit(pages[0].Crop, 1170, 1200, 203, 300, out rotate);
            AssertDevice(rotate && dest.Width == 1170 && Math.Abs(dest.Height - 1153) <= 1, "打印比例异常");
            using (var canvas = new Bitmap(812, 1218))
            {
                using (var graphics = Graphics.FromImage(canvas))
                {
                    IntPtr dc = graphics.GetHdc();
                    try { Draw(dc, pages[3], canvas.Width, canvas.Height, 203, 203); }
                    finally { graphics.ReleaseHdc(dc); }
                }
                AssertDevice(canvas.GetPixel(100, 1100).R > 245 && canvas.GetPixel(700, 1100).R < 10 &&
                    canvas.GetPixel(700, 100).R > 245, "横版面单旋转或绘制异常");
            }
            MustReject(Encoding.ASCII.GetBytes("%PDF-broken"));
            MustReject(Sample(new[] { "288 432", "288 432" }, TestContent(), ""));
            MustReject(Sample(new[] { "1009 300" }, block));
            MustReject(Sample(Array.ConvertAll(new int[13], i => "288 432"), Array.ConvertAll(new int[13], i => block)));
        }
    }
}
