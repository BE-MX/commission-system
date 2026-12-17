# 现货选色工具

北京 [主站](https://color-guide.leshine.cloud/) 和新加坡 [海外镜像](https://color-guide.leshine.work/) 各自从本机 `/var/www/ark-static/color-guide` 提供完整静态文件。主机登记见 [platforms.json](platforms.json)。两地独立发布，更新北京不会自动更新新加坡。实际版本见[发布记录](../docs/handoff.md)。

素材来自用户提供的 `LeShine_38色选色站点_完整源码素材_v11_2026-10-27.zip` 的 `dist/`。39 色版增加 `#P1B/2`，收录 39 个颜色与 78 张图片。两站下载按钮均指向 `LeShine-39-Color-Images.zip`，原 38 色压缩包保留其公开下载地址。不发布压缩包内说明、检查脚本或 `.openai` 配置。

方舟导航唯一来源 `frontend/src/config/navigation.js`：库存色块图 → **39色现货选色工具**，复用外链组件的新标签页行为，权限沿用该分组任一既有 `colorwork_*:read` 权限。站点本身公开可访问，不承载库存数据库或方舟 API。

## 新加坡镜像

先核对北京当前公开文件与本地发布清单逐项一致。复制对应发布计划到 `.deploy_state/color-guide-singapore/input.json`，仅将 `domain` 改为 `color-guide.leshine.work`，保留原始 `source` 和 `files`。新加坡专项只更新该域名，必须同时指定以下参数。北京计划与新加坡参数混用会被拒绝。

```powershell
deploy\deploy.bat --color-guide-site .deploy_state/color-guide-singapore/input.json --include-singapore --prepare-only
deploy\deploy.bat --color-guide-site .deploy_state/color-guide-singapore/input.json --include-singapore
```

新加坡本地回执为 `.deploy_state/color-guide-singapore/site-current.json`，远端配置备份和中断记录在 `/var/lib/ark-color-guide/`。发布后核对两地制品摘要、HTTPS 首页、选色和图片包下载。

## 北京静态站与 39 色版本构建

将包含 76 图下载包的 38 色发布基线放在 `.deploy_state/color-guide/image-download/dist/`。完整基线由 `deploy/color-guide-39/base-manifest.json` 固定。构建命令使用已纳入版本控制的色样、模特图和文案，生成 39 色 `dist/` 及发布清单。目标目录须为新目录。

构建图片需要 Node.js 和 `colorwork-workbench` 已锁定的 `sharp`。先生成原图下载包，再由 `color_guide_images.cjs` 生成 384 和 640 像素的 AVIF 预览。放大时保留原像素尺寸，小于等于 200 KiB 的图片直接用原文件。仅 `assets/guide/` 下按内容摘要命名的资源长期缓存，更新图片必须重新构建并使用新文件名。发布前核对两份 ZIP 的摘要和原图内容，确认浏览器切图、详情、放大与选中列表均正常。

```powershell
pnpm --dir colorwork-workbench install --frozen-lockfile
node --test deploy/tests/test_color_guide_images.cjs
python deploy/color_guide_39.py .deploy_state/color-guide/image-download/dist .deploy_state/color-guide-39
deploy\deploy.bat --color-guide-site .deploy_state/color-guide-39/input.json --prepare-only
deploy\deploy.bat --color-guide-site .deploy_state/color-guide-39/input.json
```

预检固定域名 DNS、已有 Nginx 归属和配置摘要，复用既有 SHA256 增量静态发布。首次正式发布通过既有 Certbot 账户签发该子域名单独证书，写独立 Nginx 配置，语法检查成功后 reload。HTTP 跳转 HTTPS，未知路径、隐藏文件与 `/api/` 返回 404。正式成功须校验 HTTPS 首页摘要与隔离路径。续期沿用服务器 Certbot 调度及共享 `ark-reload-nginx` hook，不覆盖已有 hook。

北京本地回执在 `.deploy_state/color-guide/site-current.json`，远端配置、备份及中断记录在 `.deploy_state/color-guide-site/`。两地静态版本均在各自的 `/var/www/ark-static/.color-guide-releases/`。证书请求失败或结果不明保留 `certificate-pending.json`，先只读确认真实签发结果，不自动再次申请。配置与静态版本切换失败使用受管备份；发现漂移或 pending 时停止，保留现场供恢复。

## 方舟菜单名称更新

在 `frontend/src/config/navigation.js` 更新外链名称后，运行方舟前端构建，同步生成导航权限清单与导航配置目录。方舟前端与两份后端清单随常规发布版本同步。上线后通过「库存色块图」打开外链，核对菜单和浏览器标题；若线上导航配置保存了旧名称，在原有草稿上只修改该入口的名称并按导航管理流程处理。

## 首次部署使用的北京方舟导航专项

本次限定北京方舟；候选从线上后端和前端共同版本构建，只有导航源、生成权限清单及本次部署支持/文档允许变化。源码固定为干净的本地提交，无需 Git 远端 push。先 `npm ci --prefix frontend`、`npm run build --prefix frontend`，构建会生成对应的权限清单。计划保存 `baseline`（完整线上 SHA）。

```powershell
deploy\deploy.bat --color-guide-navigation .deploy_state/color-guide/navigation-plan.json --prepare-only
deploy\deploy.bat --color-guide-navigation .deploy_state/color-guide/navigation-plan.json
```

预备固定候选、完整静态摘要和权限清单，正式切换拒绝制品或源码漂移。通过 Git bundle 传输候选，不推送远端分支；在现有后端/静态发布锁内检查原版本、切换干净候选、更新静态指针。保留旧 Git 版本和静态恢复引用，不执行数据库迁移、不重启 API，不更改办公室和新加坡部署。普通后续发布仍可按正常入口检查干净生产检出目录。

远端 `.deploy_state/color-guide-navigation/` 保存检查点、备份与成功结果，本地对应 `.deploy_state/color-guide/navigation/`。如果中断导致结果不明，先核对 Git HEAD、两份导航文件摘要、静态 current 指针、pending 和 HTTP 内容，不能删除记录后盲目重发。正式发布范围与验证结果记录于 `docs/handoff.md`。
