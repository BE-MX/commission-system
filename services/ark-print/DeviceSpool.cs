using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace ArkPrint
{
    internal static partial class Device
    {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct DocInfo
        {
            public int Size;
            public string Name;
            public IntPtr Output, DataType;
            public uint Flags;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BitmapHeader
        {
            public int Size, Width, Height;
            public ushort Planes, Bits;
            public int Compression, Bytes, XResolution, YResolution, Colors, Important;
        }

        [DllImport("gdi32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr CreateDC(string driver, string device, IntPtr output, IntPtr mode);
        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")]
        private static extern int GetDeviceCaps(IntPtr dc, int key);
        [DllImport("gdi32.dll", CharSet = CharSet.Unicode)]
        private static extern int StartDoc(IntPtr dc, ref DocInfo info);
        [DllImport("gdi32.dll")]
        private static extern int StartPage(IntPtr dc);
        [DllImport("gdi32.dll")]
        private static extern int EndPage(IntPtr dc);
        [DllImport("gdi32.dll")]
        private static extern int EndDoc(IntPtr dc);
        [DllImport("gdi32.dll")]
        private static extern int AbortDoc(IntPtr dc);
        [DllImport("gdi32.dll")]
        private static extern int StretchDIBits(IntPtr dc, int x, int y, int w, int h, int sx, int sy, int sw, int sh,
            IntPtr pixels, ref BitmapHeader header, uint usage, uint rasterOp);

        private static Rectangle Fit(Rectangle crop, int width, int height, int dx, int dy, out bool rotate)
        {
            if (width <= 0 || height <= 0 || dx <= 0 || dy <= 0)
                throw new DeviceError("无法读取纸张尺寸或分辨率，请检查打印首选项。");
            // The driver owns stock size and orientation. Compare inches, not pixels.
            rotate = (crop.Width > crop.Height) != (width / (double)dx > height / (double)dy);
            double w = (rotate ? crop.Height : crop.Width) * (double)dx / Dpi;
            double h = (rotate ? crop.Width : crop.Height) * (double)dy / Dpi;
            double scale = Math.Min(1, Math.Min(width / w, height / h));
            int targetW = (int)Math.Round(w * scale), targetH = (int)Math.Round(h * scale);
            if (targetW < 1 || targetH < 1) throw new DeviceError("面单与打印机纸张尺寸不匹配。");
            return new Rectangle((width - targetW) / 2, (height - targetH) / 2, targetW, targetH);
        }

        private static void Resample(Label label, Bitmap target, bool rotate)
        {
            var pin = GCHandle.Alloc(label.Pixels, GCHandleType.Pinned);
            try
            {
                using (var source = new Bitmap(label.Width, label.Height, label.Stride,
                    PixelFormat.Format8bppIndexed, pin.AddrOfPinnedObject()))
                using (var graphics = Graphics.FromImage(target))
                using (var options = new ImageAttributes())
                {
                    var palette = source.Palette;
                    for (int i = 0; i < 256; ++i) palette.Entries[i] = Color.FromArgb(i, i, i);
                    source.Palette = palette;
                    options.SetWrapMode(WrapMode.TileFlipXY);
                    graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    graphics.PixelOffsetMode = PixelOffsetMode.Half;
                    int w = target.Width, h = target.Height;
                    Point[] corners = rotate
                        ? new[] { new Point(0, h), Point.Empty, new Point(w, h) }
                        : new[] { Point.Empty, new Point(w, 0), new Point(0, h) };
                    graphics.DrawImage(source, corners, label.Crop, GraphicsUnit.Pixel, options);
                }
            }
            finally { pin.Free(); }
        }

        private static void Draw(IntPtr dc, Label label, int width, int height, int dx, int dy)
        {
            bool rotate;
            Rectangle dest = Fit(label.Crop, width, height, dx, dy, out rotate);
            int w = Math.Min(dest.Width, rotate ? label.Crop.Height : label.Crop.Width);
            int h = Math.Min(dest.Height, rotate ? label.Crop.Width : label.Crop.Height);
            using (var image = new Bitmap(w, h, PixelFormat.Format24bppRgb))
            {
                Resample(label, image, rotate);
                var data = image.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, image.PixelFormat);
                try
                {
                    var header = new BitmapHeader {
                        Size = Marshal.SizeOf(typeof(BitmapHeader)), Width = w, Height = -h,
                        Planes = 1, Bits = 24, Bytes = data.Stride * h
                    };
                    if (StretchDIBits(dc, dest.X, dest.Y, dest.Width, dest.Height,
                        0, 0, w, h, data.Scan0, ref header, 0, 0x00CC0020) <= 0)
                        throw new DeviceError("打印机未接收面单图像，请核对打印队列。");
                }
                finally { image.UnlockBits(data); }
            }
        }

        public static void Print(byte[] pdf, string printer, string jobName, Func<bool> valid = null)
        {
            if (String.IsNullOrWhiteSpace(jobName) || jobName.Contains("\0")) throw new DeviceError("打印任务名称无效。");
            try
            {
                Label[] pages = Render(pdf); // Validate the whole PDF before opening the job.
                string error = Check(printer);
                if (error.Length != 0) throw new DeviceError(error);
                IntPtr dc = CreateDC("WINSPOOL", printer, IntPtr.Zero, IntPtr.Zero);
                if (dc == IntPtr.Zero) throw new DeviceError("无法连接指定打印机，请检查驱动和打印权限。");
                bool active = false;
                try
                {
                    var doc = new DocInfo { Size = Marshal.SizeOf(typeof(DocInfo)), Name = jobName };
                    if (valid != null && !valid()) throw new DeviceError("打印任务已过期或设备配置已变更，未提交打印。");
                    if (StartDoc(dc, ref doc) <= 0) throw new DeviceError("打印队列未接受任务，请检查打印服务。");
                    active = true;
                    foreach (var page in pages)
                    {
                        if (valid != null && !valid()) throw new DeviceError("任务已中断，请核对已打印的页数。");
                        if (StartPage(dc) <= 0) throw new DeviceError("无法开始新页面，请核对打印队列。");
                        Draw(dc, page, GetDeviceCaps(dc, 8), GetDeviceCaps(dc, 10), GetDeviceCaps(dc, 88), GetDeviceCaps(dc, 90));
                        if (EndPage(dc) <= 0) throw new DeviceError("页面提交失败，请核对打印队列。");
                    }
                    if (valid != null && !valid()) throw new DeviceError("任务已中断，请核对已打印的页数。");
                    if (EndDoc(dc) <= 0) throw new DeviceError("无法确认是否已提交，请先核对打印队列与出纸情况。");
                    active = false;
                }
                finally
                {
                    if (active) AbortDoc(dc);
                    DeleteDC(dc);
                }
            }
            catch (DeviceError) { throw; }
            catch (DllNotFoundException) { throw new DeviceError("缺少面单打印组件，请重新安装方舟打印助手。"); }
            catch (Exception) { throw new DeviceError("打印失败，请检查打印组件、驱动和队列，并核对出纸情况。"); }
        }
    }
}
