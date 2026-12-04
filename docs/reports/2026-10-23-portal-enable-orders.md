# 客户门户开放下单与 PI

日期：2026-10-23。用户授权：针对已确认的下单/PI 生产开关回复“开放”。

## 执行与结果

受管入口：

```powershell
deploy\deploy.bat --customer-portal-config enable-orders --revision 951ae6c81b20f8860cbec6495bc6c72faad75c0f --customer-portal-application-revision 73ed997b989c89c7212782f39832bc671dc1a092
```

命令成功，回执 status=validated。应用代码仍为 `73ed997b989c89c7212782f39832bc671dc1a092`，schema 仍为 `202_presale_order_revision`。仅变更两个业务开关：

| 开关 | 变更前 | 变更后 |
| --- | --- | --- |
| PORTAL_ENABLED | true | true |
| PORTAL_WRITES_ENABLED | false | true |
| PORTAL_INVOICE_ENABLED | false | true |
| PORTAL_MAIL_ENABLED | false | false |
| PORTAL_NOTIFICATION_ENABLED | false | false |
| PORTAL_OUTBOUND_WORKER_ENABLED | false | false |

独立读回保护配置与受限备份，确认差异键恰为 WRITES/INVOICE，其他配置及密钥保留；原配置摘要与写前预检一致。服务 active、health status=ok/database=connected；报价写入门禁函数通过，未创建任何客户报价/订单/PI。公共页面 HTTP 200，匿名 session HTTP 401，登录边界保留。

原配置 SHA256：`51f0cd9934c8586a556b3da7f50d1e8bd517fa4b41d353c375242604c8ed4504`。
新配置 SHA256：`c7fe908d068f946ca4ee0bae9d0d1de30e121f2629867fefb4d368e0a85fda3d`。
远端受限备份：`/home/ubuntu/commission-system/.deploy_state/customer-portal-config/env-646c90ad24734718a3822157fbf46639`。
本 worktree 的 `tmp/portal-open-preflight.json`、`tmp/portal-open-readback.json`、`.deploy_state/customer-portal-config.json` 保留原始安全回执。

## 工具修复与验证

原预检内嵌 Python 字符串缩进错误，新增实际编译测试先复现 IndentationError，再修复。另将 clean controller SHA 与固定线上应用 SHA 分开传递，两端仍检查完整 SHA、工作区干净及线上 HEAD 相等，保留环境备份、漂移拒绝、失败恢复与配置锁。

- config/site 针对性测试：57 passed，独立审查通过。
- 全部署测试：946 passed / 18 skipped / 3 failed。3 处失败均在未改主目录复现：两处硬编码旧迁移 head195，另一处 storage_routing mock StopIteration。未修改这些无关测试。
- 增量约定检查与 diff 检查通过。工具修复本地提交 `951ae6c81b20f8860cbec6495bc6c72faad75c0f`，本次不做 Git main 集成或远端推送。

## 验收边界

这是生产下单与 PI 开关开放及技术验证，回执 business_accepted=false。客户实际 Review request、提交、员工确认和 PI 下载仍需真实业务操作验收；未自动代下单。本次未部署此前图片/性能代码。
