using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;

namespace ArkPrint
{
    internal static partial class Device
    {
        private const int Dpi = 300;
        private static readonly object PdfLock = new object();
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr LoadLibraryEx(string path, IntPtr file, uint flags);
        [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Ansi)]
        private static extern IntPtr GetProcAddress(IntPtr module, string name);
        [DllImport("kernel32.dll")]
        private static extern bool FreeLibrary(IntPtr module);

        // Resolve exports from this exact handle. Framework name-based imports can
        // otherwise fall back to the working directory when the bundled DLL is missing.
        private sealed class Pdfium : IDisposable
        {
            private readonly IntPtr module;
            internal delegate void Library();
            internal delegate IntPtr LoadMemory(IntPtr bytes, int size, IntPtr password);
            internal delegate void Close(IntPtr handle);
            internal delegate int Count(IntPtr doc);
            internal delegate IntPtr OpenPage(IntPtr doc, int index);
            internal delegate double Dimension(IntPtr page);
            internal delegate IntPtr Create(int width, int height, int format, IntPtr pixels, int stride);
            internal delegate int Fill(IntPtr bitmap, int x, int y, int w, int h, uint color);
            internal delegate void Paint(IntPtr bitmap, IntPtr page, int x, int y, int w, int h, int rotation, int flags);

            private readonly Library destroy;
            internal readonly LoadMemory LoadMemDocument;
            internal readonly Count GetPageCount;
            internal readonly OpenPage LoadPage;
            internal readonly Dimension GetPageWidth, GetPageHeight;
            internal readonly Close ClosePage, CloseDocument, DestroyBitmap;
            internal readonly Create CreateBitmap;
            internal readonly Fill FillRect;
            internal readonly Paint RenderPageBitmap;

            private T Export<T>(string name) where T : class
            {
                IntPtr address = GetProcAddress(module, name);
                if (address == IntPtr.Zero) throw new DeviceError("面单打印组件版本不匹配，请重新安装方舟打印助手。");
                return (T)(object)Marshal.GetDelegateForFunctionPointer(address, typeof(T));
            }

            internal Pdfium()
            {
                string path = System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "pdfium.dll");
                module = LoadLibraryEx(path, IntPtr.Zero, 0x100 | 0x800); // DLL_LOAD_DIR | SYSTEM32
                if (module == IntPtr.Zero) throw new DeviceError("无法加载面单打印组件，请重新安装方舟打印助手。");
                try
                {
                    destroy = Export<Library>("FPDF_DestroyLibrary");
                    LoadMemDocument = Export<LoadMemory>("FPDF_LoadMemDocument");
                    CloseDocument = Export<Close>("FPDF_CloseDocument");
                    GetPageCount = Export<Count>("FPDF_GetPageCount");
                    LoadPage = Export<OpenPage>("FPDF_LoadPage");
                    ClosePage = Export<Close>("FPDF_ClosePage");
                    GetPageWidth = Export<Dimension>("FPDF_GetPageWidth");
                    GetPageHeight = Export<Dimension>("FPDF_GetPageHeight");
                    CreateBitmap = Export<Create>("FPDFBitmap_CreateEx");
                    DestroyBitmap = Export<Close>("FPDFBitmap_Destroy");
                    FillRect = Export<Fill>("FPDFBitmap_FillRect");
                    RenderPageBitmap = Export<Paint>("FPDF_RenderPageBitmap");
                    Export<Library>("FPDF_InitLibrary")();
                }
                catch
                {
                    FreeLibrary(module);
                    throw;
                }
            }

            public void Dispose()
            {
                try { destroy(); }
                finally { FreeLibrary(module); }
            }
        }

        private sealed class Label
        {
            public int Width, Height, Stride;
            public byte[] Pixels;
            public Rectangle Crop;
        }

        private static Rectangle Content(Label image)
        {
            int w = image.Width, h = image.Height;
            int left = w, top = h, right = -1, bottom = -1;
            for (int y = 0; y < h; ++y)
            {
                int row = y * image.Stride;
                for (int x = 0; x < w; ++x)
                {
                    if (image.Pixels[row + x] == 255) continue;
                    left = Math.Min(left, x);
                    right = Math.Max(right, x);
                    top = Math.Min(top, y);
                    bottom = y;
                }
            }
            if (right < 0) throw new DeviceError("面单中有空白页，请核对文件后再打印。");
            // Only trim a single label surrounded by blank Letter/A4 stock.
            int shorter = Math.Min(right - left + 1, bottom - top + 1);
            int longer = Math.Max(right - left + 1, bottom - top + 1);
            if (Math.Min(w, h) < 7 * Dpi || shorter < 2.5 * Dpi || shorter > 4.25 * Dpi ||
                longer < 4 * Dpi || longer > 6.25 * Dpi) return new Rectangle(0, 0, w, h);
            const int pad = Dpi / 10;
            return Rectangle.FromLTRB(Math.Max(0, left - pad), Math.Max(0, top - pad),
                Math.Min(w, right + 1 + pad), Math.Min(h, bottom + 1 + pad));
        }

        private static Label RenderPage(Pdfium native, IntPtr page)
        {
            double width = native.GetPageWidth(page), height = native.GetPageHeight(page);
            if (!(width > 0 && width <= 14 * 72 && height > 0 && height <= 14 * 72))
                throw new DeviceError("面单纸张尺寸无效，请核对 PDF。");
            int w = (int)Math.Ceiling(width * Dpi / 72), h = (int)Math.Ceiling(height * Dpi / 72);
            int stride = (w + 3) & ~3;
            var image = new Label { Width = w, Height = h, Stride = stride, Pixels = new byte[stride * h] };
            var pin = GCHandle.Alloc(image.Pixels, GCHandleType.Pinned);
            try
            {
                IntPtr bitmap = native.CreateBitmap(w, h, 1, pin.AddrOfPinnedObject(), stride); // FPDFBitmap_Gray
                if (bitmap == IntPtr.Zero) throw new DeviceError("无法生成面单图像。");
                try
                {
                    if (native.FillRect(bitmap, 0, 0, w, h, 0xffffffff) == 0)
                        throw new DeviceError("无法初始化面单图像。");
                    native.RenderPageBitmap(bitmap, page, 0, 0, w, h, 0, 0x800 | 8 | 1); // PRINTING | GRAYSCALE | ANNOT
                }
                finally { native.DestroyBitmap(bitmap); }
            }
            finally { pin.Free(); }
            image.Crop = Content(image);
            return image;
        }

        private static Label[] Render(byte[] pdf)
        {
            if (pdf == null || pdf.Length < 5 || pdf.Length > 8 * 1024 * 1024 || Encoding.ASCII.GetString(pdf, 0, 5) != "%PDF-")
                throw new DeviceError("面单须为不超过 8 MB 的 PDF。");
            lock (PdfLock)
            using (var native = new Pdfium())
            {
                var pin = GCHandle.Alloc(pdf, GCHandleType.Pinned);
                try
                {
                    IntPtr doc = native.LoadMemDocument(pin.AddrOfPinnedObject(), pdf.Length, IntPtr.Zero);
                    if (doc == IntPtr.Zero) throw new DeviceError("无法打开面单，请检查 PDF 是否损坏或加密。");
                    try
                    {
                        int count = native.GetPageCount(doc);
                        if (count < 1 || count > 12) throw new DeviceError("面单须为 1 至 12 页。");
                        var labels = new Label[count];
                        for (int i = 0; i < count; ++i)
                        {
                            IntPtr page = native.LoadPage(doc, i);
                            if (page == IntPtr.Zero) throw new DeviceError("无法读取面单页面，请核对 PDF。");
                            try { labels[i] = RenderPage(native, page); }
                            finally { native.ClosePage(page); }
                        }
                        return labels;
                    }
                    finally { native.CloseDocument(doc); }
                }
                finally { pin.Free(); }
            }
        }
    }
}
