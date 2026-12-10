# iPhone 运费计算工具网址版

网址版独立使用 HTTPS，按已定范围免登录，只向内部同事发送完整地址。持有地址的人可以访问费率和下载文件。随机路径和防收录配置用于降低被发现的概率。方舟仍使用独立权限和自己的资源接口。

## 准备候选

在拟发布的 Git 提交执行以下命令。示例域名 `freight.leshine.cloud` 是本地配置的提案，首次上线时确定实际域名。命令只在本地生成文件。

```powershell
python deploy/build_shipping_calculator_pwa.py --host freight.leshine.cloud
```

命令输出 `.deploy_state/shipping-calculator/<域名>/<版本摘要>/`，其中 `site/` 是唯一要上传的静态根，`nginx.conf` 是独立站点配置，`manifest.json` 列出每个文件的 SHA-256、候选域名和访问路径。部署包只从方舟的同一份工具源码、图标和安装文件构建。费率、页面、图标或离线脚本变更会得到新的缓存版本。

## 获批后发布

1. 确认域名、服务器和发布提交。首次上线将该独立目标纳入获批的 `deploy.bat` 专项发布。检查 DNS 和独立 TLS 证书，验证候选文件与 `manifest.json` 摘要一致。常规方舟发布不会自动激活这套公开站点。
2. 在独立静态站的专用发布目录 `/var/www/ark-static/shipping-calculator/releases/<版本摘要>/` 准备 `site/` 的内容。保留原版本和配置备份，验证 `current` 指向该站点的有效版本。首次发布同时准备生成的 Nginx 配置，后续仅在域名或配置变化时更新配置。
3. 在批准的静态站发布窗口中使用专用站点配置。检查 `nginx -t`，确认新站点可用后，将 `/var/www/ark-static/shipping-calculator/current` 原子切到新版本并加载通过检查的配置。受影响范围为该独立主机的 HTTPS 站点。
4. 读取构建清单的 `path`，通过 HTTPS 核对入口、脚本与费率文件。根路径应返回 404，`/robots.txt` 应返回 `Disallow: /`，入口和资源响应应带 `X-Robots-Tag: noindex, nofollow, noarchive`，入口 HTML 的 robots meta 应一致。确认浏览器成功安装离线缓存后，断网刷新并核对报价。
5. 验收失败时把 `current` 恢复到原版本。若改过配置，恢复备份并再次运行 `nginx -t` 后加载。已离线的设备重新联网并关闭此工具的旧窗口后，才会启用服务器提供的版本。

只把清单的域名与 `path` 组合后发给内部同事。方舟导航和其他公开页面均不提供该地址的链接。

## iPhone 上首次使用

用 Safari 打开完整地址，通过「分享 → 添加到主屏幕」添加。添加后从主屏幕联网打开一次，等页面和报价功能可用，再离线使用。新版本下载后，关闭旧的 Safari 页面和主屏幕工具窗口，再打开即可使用新费率。
