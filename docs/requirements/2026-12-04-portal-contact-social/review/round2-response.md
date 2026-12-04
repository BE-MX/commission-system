# 第 2 轮评审逐条处理记录

> 评审：[round2-antigravity.md](round2-antigravity.md) · 处理日期 2026-12-04 · 结论：改完直接交 Codex，不开第 3 轮
> 每条都对照代码核实过；改动落在 design.md v2.1、codex-task.md v2.1、prototype/index.html。

| 条目 | 处理 | 核实 / 改法 |
|---|---|---|
| P1-1 自动生成二维码与「老名片显示不变」矛盾 | 采纳（按协调方决定） | 矛盾成立：只填号码的老名片有可点地址 `wa.me/<号码>`，按新规则会自动生成二维码。决定：号码与链接对客户效果相同，老名片同样自动生成。design.md §3、§7，codex-task.md 第 3 条、后端兼容用例、门户前端用例、验收第 4 条统一改为「原有信息照常显示，填了号码的老名片在电脑端新增按号码生成的 WhatsApp 二维码，只有邮箱的不显示扫码区」；另加「新前端遇到不含 `*_qr_url` 的旧响应不报错、不显示扫码区」用例。原型新增「老名片（只有号码）」场景 |
| P2-1 `--bg-white` 不存在 | 采纳 | `frontend/src/styles/tokens.css` 确认只有 `--card-bg`（244 行）、`--button-surface`（47 行）。原型全部改为 `--card-bg`；顺带把提示文字色改为现有的 `--color-success-text` / `--color-danger-text`，动效曲线改为现有的 `--ease-out-strong`（主站）与 `--portal-ease-out`（门户）。原型里用到的组件令牌现已逐个核对在两份 tokens.css 中存在（`--dash-wash`、`--shell-*` 只是原型外壳背景） |
| P2-2.1 号码框粘链接静默丢输入 | 采纳 | 原型 328 行确认。改为：粘的是纯号码链接 → 提取号码留在号码框；链接框为空 → 挪过去；链接框已有内容 → 不清空，原位提示「链接框已有内容，请直接在链接框修改」。浏览器实测三种情况 |
| P2-2.2 零修改失焦仍出整理提示 | 采纳 | 改为只有实际改动了输入框才出绿字；浏览器实测零修改失焦只显示「客户点击打开 …」 |
| P2-2.3 路径校验偏松 | 采纳 | `api.whatsapp.com` 路径只能是一段 `send`（不分大小写）；Instagram 只能一段账号或两段 `_u/账号`（不分大小写）。design.md §2 与测试用例同步；实测 `send/foo` 被拒、`SEND` 接受、`abc/p/123` 被拒、`_U/abc` 接受 |
| P2-3 漏 `test_storage_routing.py` 与上线前提 | 采纳 | `deploy/publish.py` 的 `--storage-routing-only` 分支与 `deploy/README.md:128` 确认路由要单独下发。验收第 5 条补跑 `pytest deploy/tests/test_storage_routing.py`；design.md §7 写明须另走 `--storage-routing-only`（先 `--prepare-only`）、属部署动作须亮哥授权，没下发前只影响 >1MB 截图上传 |
| P2-4.1 客户二维码接口参数与读事务 | 采纳 | `kind: Literal[...]`、`v` 必填 1–64 字符；无锁阶段按 id 查 `content`，行缺失 404，查完 `commit()` |
| P2-4.2 上传端点同步写法 | 采纳 | `admin_router.py` 现有端点均为同步 `def`，任务书要求一致，并把 `file.file` 交给 service 有界读取 |
| P2-4.3 before 校验器绕过 strict | 采纳 | `schemas.py` 现有字段用 `strict=True`。要求先判 `isinstance(value, str)`，非字符串原样交回；补「传数字/布尔仍 422」用例 |

## 验证

原型浏览器实测：上述粘贴、失焦、路径用例结果符合预期；后台 390/320 无越界元素；弹窗 390/320 `scrollWidth == clientWidth`；无脚本错误。

## 仍需亮哥拍板

无。codex-task.md 可直接交 Codex。唯一需要亮哥另行授权的是上线时下发上传网关上限（部署动作，不在 Codex 任务内）。
