# 运费计算工具网址版部署

`https://fee.leshine.cloud/` 是 iPhone 和方舟共用的免登录网址。方舟的 `tracking_calculator:read` 控制菜单和方舟页面访问。浏览器只允许清单中的方舟来源嵌入，知道网址的人可以直接打开工具并读取费率。页面和站点响应保留防收录标记。

## 更新费率与本地构建

在 [工具源码](../docs/requirements/2026-12-10-shipping-calculator/tool/) 替换费率和邮编文件。对同一份源码分别执行以下命令，核对报价后交付。

```powershell
python deploy/build_shipping_calculator_pwa.py
python -I docs/requirements/2026-12-10-shipping-calculator/offline/build_single.py
```

- 网址版输出到 `.deploy_state/shipping-calculator/fee.leshine.cloud/<版本摘要>/`，其中 `site/` 供静态站托管，`nginx.conf` 是专用配置，`manifest.json` 记录文件 SHA-256 和入口 `/`。构建根据文件生成离线缓存版本。把这个候选发布到网站后，方舟加载的是同一网址。
- 单文件输出到 [国际快递运费查询.html](../docs/requirements/2026-12-10-shipping-calculator/offline/国际快递运费查询.html)，本地验算后分发。已分发的旧 HTML 需用新版替换。

## 首次上线

部署目标为北京 `154.8.205.162` 的 Nginx。该机已托管 `color-guide.leshine.cloud` 等独立静态站，部署目录与 API 分开，办公室应用和数据库无需参与。参考 [服务器登记](platforms.json) 与 [选色工具专项发布](color-guide.md)。

1. 获批后将此站点纳入 `deploy.bat` 专项发布，固定候选提交和制品摘要。为 `fee.leshine.cloud` 配置 A 记录指向北京 `154.8.205.162`，先核对记录归属和已传播的解析。只有已有可对外提供该站点的 IPv6 地址时才登记 AAAA。
2. 用现有北京证书流程为该域名签发独立 HTTPS 证书。需要 HTTP-01 时先启用模板的 HTTP 段（`/.well-known/acme-challenge/` 的根为 `/var/www/letsencrypt`），确认公网挑战路径。取得证书后核对域名、证书链和续期配置。模板使用 `/etc/letsencrypt/live/fee.leshine.cloud/`。
3. 在 `/var/www/ark-static/shipping-calculator/releases/<版本摘要>/` 准备 `site/` 内容，按 `manifest.json` 核对文件。备份已有站点配置和原 `current` 指针，安装候选配置，运行 `nginx -t`，再将 `current` 原子切到新制品并重载 Nginx。
4. 先验收网站，再发布引用该网址的方舟候选。HTTP 入口应转 HTTPS，HTTPS 根路径应直接返回工具，`/robots.txt` 应返回 `Disallow: /`，HTML 带 robots meta，响应带 `X-Robots-Tag: noindex, nofollow, noarchive`。用北京和办公室方舟入口打开工具，用另一个来源尝试嵌入应被浏览器拒绝。再用 iPhone 的 Safari 打开、添加到主屏幕、从图标联网启动一次，并在断网时重新打开核对报价。
5. 验收失败时，已有可用版本则恢复原 `current` 和本次改动的配置，执行 `nginx -t` 后重载并复验。首次上线没有旧制品时，恢复上线前的虚拟主机和 DNS 状态，保留失败制品供核对。若已发布方舟入口，按方舟发布回退流程同时恢复到可用版本。离线设备重新联网并关闭旧工具窗口后才会切到服务器版本。

## 方舟嵌入来源

站点通过 `Content-Security-Policy: frame-ancestors` 允许以下精确来源，清单来自主站发布和办公室内网配置。

- 北京主站 `https://leshine.cloud`、`https://www.leshine.cloud`。
- 保留给办公室的公网入口 `https://leshine.work`、`https://www.leshine.work`。
- 办公室内网 HTTPS `https://lan.leshine.cloud` 和当前内网直连 `http://192.168.100.3:8001`。

对应配置见 [公开域名](tls_setup.py)、[办公室内网换址](office-lan-address-change.md) 和 [架构拓扑](../docs/architecture.md#部署架构)。主站地址变更时，同步核对嵌入来源及部署测试。
