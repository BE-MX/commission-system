# 方舟打印助手

同一份 Windows x64 安装包提供服务器端、打印端和兼用模式。首次打开桌面图标选择用途。管理端通过方舟 API 查看全局设备、队列及历史记录，控制渠道和待打印任务。每台打印端可绑定多个渠道，每个渠道独立选择一台本机打印机，主动通过 HTTPS 领单，无需在工作站上安装 Python 或开放监听端口。

- 安装说明见 [Guide.txt](Guide.txt)。部署次序、密钥和现场核对步骤见[发票物流面单](../../docs/invoice-shipping.md)。
- [接口说明](../../docs/api-reference.md#方舟打印助手)和[表结构](../../docs/database.md#订单发票物流面单302_invoice_shipping)与主系统同时发布。单独安装 MSI 不会发布方舟后端。
- 管理界面 ArkPrint.exe 使用 WPF，需管理员权限。ArkPrint.Service.exe 以 Windows LocalService 运行，开机自动启动，异常退出后由系统尝试重启。打印机驱动须为本机服务可见。关闭管理窗口不影响接单。管理端和打印端均无需交互登录即可上报状态。
- 连接设置和未送达回执使用 Windows DPAPI 加密，保存在本机受限的 HKLM 下。密钥按管理端和打印渠道隔离，切换地址或渠道须重新填写。服务只在内存处理面单，不落盘缓存 PDF。卸载前应先核对未完成任务。

## 渠道管理

先将所有方舟后端升级到迁移 303 对应版本，再覆盖安装 1.1.0。管理端在「运行概览」新增渠道、改名、暂停或重置自定义密钥，并在「快递与打印渠道」分配 DHL 和 FedEx 的后续任务。打印端在「连接设置」逐一识别密钥并选打印机。已安装的 1.0 打印端可继续按原绑定接单，需要多机绑定或新增渠道时再升级。请勿先卸载，卸载会清除本机配置。

## 构建和离线验证

构建机使用 64 位 Windows、.NET Framework 4.8 自带编译器、可运行 WiX 4 的 .NET SDK、Python 3.12、Pillow 及 Windows x64 的 pypdfium2 5.13.0。构建脚本在工作树 tmp 下准备 WiX 4.0.6 及对应的 UI、Util 扩展，首次需要 NuGet。不会在开发机注册服务。使用已安装后端测试依赖的 Python 执行第二行。

```powershell
& ./services/ark-print/build.ps1
python -B services/ark-print/verify_contract.py
```

产物为 `tmp/ark-print-build/ArkPrint-1.1.0-x64.msi`。构建包含内存渲染、配置、断线回执、任务过期和安装包解包校验。verify_contract.py 通过隔离的 FastAPI TestClient 和 SQLite 测试 Windows 请求与服务端真实响应，替换传输层和实物打印。Check.exe 仅用于本地自测，不随 MSI 分发。

真实安装需在获授权的 Windows 机器验收。核对安装和卸载、服务自动启动、账号权限、HTTPS、两台工作站各自出纸、条码可扫描、缺纸和网络恢复。未经授权不生成生产密钥，不连接真实承运商，不触发出纸。
