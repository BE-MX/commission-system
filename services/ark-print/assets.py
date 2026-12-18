"""Assemble redistributable assets from the pinned x64 PDFium wheel."""
from importlib import metadata
from pathlib import Path
import shutil

from PIL import Image, ImageDraw

here = Path(__file__).resolve().parent
pkg = metadata.distribution("pypdfium2")
if pkg.version != "5.13.0":
    raise SystemExit("Install the Windows x64 wheel pypdfium2==5.13.0")
licenses = sorted(p for p in pkg.files if "/licenses/" in str(p))
if not any(p.name == "pdfium.txt" and "windows_x64" in str(p) for p in licenses):
    raise SystemExit("PDFium x64 license files missing")
shutil.copyfile(pkg.locate_file("pypdfium2_raw/pdfium.dll"), "pdfium.dll")
with Path("ThirdPartyNotices.txt").open("w", encoding="utf-8-sig") as output:
    for path in licenses:
        contents = pkg.locate_file(path).read_bytes()
        try:
            text = contents.decode("utf-8")
        except UnicodeDecodeError:
            text = contents.decode("latin-1")
        output.write("\n\n" + path.name + "\n\n" + text)
image = Image.new("RGBA", (256, 256))
pen = ImageDraw.Draw(image)
pen.rounded_rectangle((4, 4, 252, 252), 55, "#173763")
pen.rounded_rectangle((72, 40, 184, 109), 8, "#ffffff")
pen.rounded_rectangle((35, 85, 221, 175), 21, "#6195FF")
pen.ellipse((176, 102, 193, 119), "#FFE6A0")
pen.rounded_rectangle((57, 135, 199, 184), 9, "#173763")
pen.rounded_rectangle((72, 151, 184, 218), 6, "white")
for x in [88, 97, 113, 119, 130, 141, 161, 167]:
    pen.line((x, 166, x, 202), "#173763", width=6 if x % 2 == 0 else 3)
image.save("Ark.ico", sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
guide = (here / "Guide.txt").read_text(encoding="utf-8-sig")
Path("Guide.txt").write_text(guide, encoding="utf-8-sig")
notice = """方舟打印助手 1.2.1

安装后，请从桌面或开始菜单打开「方舟打印助手」，选择服务器端、打印端或兼用模式。安装程序会注册 Windows 自动启动服务。管理窗口可在连接设置中单独勾选跟随 Windows 开机启动。关闭窗口后可从任务栏通知区域右键退出助手。首次安装在保存有效配置前不会领取任务。

打印端会处理含收寄资料的运单。测试站专用渠道也会实际出纸。请仅在公司授权设备安装，并核对打印机、纸张、服务器地址及渠道。请勿向其他人提供连接密钥。

卸载前请核对未完成的任务。卸载将移除本机配置，方舟上的记录会保留。随附 PDFium 的许可条款见安装目录 ThirdPartyNotices.txt。"""
def escape(ch):
    if ch == "\n":
        return "\\par "
    n = ord(ch)
    return ch if n < 128 else "\\u%d?" % (n if n < 32768 else n - 65536)
Path("Welcome.rtf").write_text(r"{\rtf1\ansi\deff0{\fonttbl{\f0 Microsoft YaHei UI;}}\uc1\f0\fs19 " +
                              "".join(map(escape, notice)) + "}", encoding="ascii")
