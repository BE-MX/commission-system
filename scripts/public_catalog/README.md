# 公开产品资料离线工具

在仓库根目录用已有 Python 环境运行。读表和生成使用项目已有的 openpyxl 3.1 和 jsonschema 4.26。工具不访问方舟、数据库或国际站。使用同一个受控目录保存最新文件、校验值和只追加的批准记录，只有指定交付人可写。审批表、真实输出和批准记录都不要放进仓库。

## 填表和审批

1. 资料维护岗在重新批准前查新规格，更新「商品审批」页和「规格查询时间」。按模板保留表头和上方合并单元格布局。商品列可换序，表头可换行。时间按北京当地时间填写，例如 `2026-12-16 22:53（北京时间）`。审批日期、批准有效至和核对日期可以填 Excel 日期、日期序列号或 `YYYY-MM-DD` 文本。序列号按工作簿的 1900 或 1904 日期系统换算。编号用文本，规格数字用数值，不用公式。帘宽例如 `24 inch`、`33 cm`，贴片例如 `4 × 0.8 cm`，接发头填「不适用」，尺寸允许留空。
2. 运营填写国际站编号、商品链接、是否在架和核对日期。「没有上架」时清空编号、链接和核对日期。「否」时可保留这三格，填过的内容仍会检查。四格全空或这两种状态都不给链接。每隔不到七天重新点开核对。工具只检查格式和填写的一致性，无法识别真实下架、内部资料变化或链接是否确实对应商品。
3. 先取消筛选，显示审批行列，保留模板隐藏的自动域名列。表头和数据区不可合并。把审批批注落实到表格后移除批注，确认链接目标（含 # 锚点）与文字一致、规格查询时间未晚于当前时间，再运行检查。工具按单元格实际值生成，交付前请逐行核对生成结果，尤其注意显示时被四舍五入的数值。退出码 0 表示填表通过，仍须看审批状态。非零时按行号修正再查。材料、填写说明、自动检查公式及未知列不会作为公开内容。备注勿填网址。英文名称等自由文本仍由人核对，不能写入客户、供应商、价格等内部资料。
4. 亮哥填整批决定、审批日期、批准有效至、最少可用商品数。全部批准时排除单行「不批准」，按单行决定时只取「批准」。无人获批不能生成。保留亮哥发回审批表的原消息，记录不能证明身份。

```powershell
$sheet = 'D:\受控资料\审批.xlsx'
$dir = 'D:\受控资料\当前'
python -m scripts.public_catalog.cli check $sheet
python -m scripts.public_catalog.cli build $sheet --new --by '交付人姓名' --dir $dir
python -m scripts.public_catalog.cli verify --dir $dir
```

## 交付与更新

每次写入前在受控位置另存上一版文件和校验值。目录中不要并行写入。生成的 public_catalog.json 使用 UTF-8、固定键序、末尾一个 LF，public_catalog.json.sha256 保存原始字节的 SHA-256。approval_records.jsonl 仅内部留存，含原批全表 SKU 清单 sheet_skus 和最低数量 minimum_usable。版本按北京时间日期递增，同一份表在相同时间、相同历史下生成相同文件。有效期取生成后七天和批准截止日次日北京零点较早者，到点即失效。链接还受核对日北京零点起七天限制。

每次交付先核验最新记录、文件和校验值。核验通过只说明内容和记录一致，仍要看停用状态、有效期和试点门槛。「不可开始试点」只允许首次试点前联调，已开始的试点可继续撤下商品。只从指定位置读取，另行传递可信校验值。校验值无法防止有人同时替换记录和文件。写入中断或出现 .writing 时暂停交付，先确认写入进程已结束，核实记录末行及备份，恢复匹配文件后再清理残留标记，勿跳过或截掉坏记录。

只改核对日期、是否在架时可沿用批准。原批未获准或后来撤下的行会列出并忽略。缺少仍有效的行请用撤回命令。新增商品、修改名称、规格、规格查询时间、编号或链接，批准到期或整份停用后恢复，都要重签整表并用 --new。沿用时审批信息取自记录。仍在目录中的商品若改为「不批准」，先用 withdraw 撤下。只有新批时已填「是」且通过链接检查的商品才有链接批准，记录中 link_approved 为 true。即使核对已满七天，复核后仍可沿用，已批准的链接也可先下架再恢复。未获链接批准的商品要给链接需重签。缺少此标志的旧测试记录无法核验，保留原目录，在新的受控目录重新批准生成。

```powershell
python -m scripts.public_catalog.cli build $sheet --reuse --by '交付人姓名' --dir $dir
python -m scripts.public_catalog.cli verify --dir $dir
```

## 撤回

发现问题当天通知交付人。交付人立即通知审稿端停用整份文件，所有问题转人工。仅链接下架时改「是否在架」为「否」后沿用批准。下列两条撤回命令按需选一条。撤掉最后一件自动停用整份，撤回不会延长有效期。核验新版本后通知接收方，收到停用或换版确认再结束。

```powershell
python -m scripts.public_catalog.cli withdraw --sku EX-1 --by '交付人姓名' --dir $dir
python -m scripts.public_catalog.cli withdraw --all --by '交付人姓名' --dir $dir
python -m scripts.public_catalog.cli verify --dir $dir
```

## 客户端对照

保留包目录中的 lookup.py、rules.py 和 schema.json 即可用标准库读取。每次回答前使用交付人另行提供的最新可信校验值。旧文件和旧校验值一起离线使用时无法知道已有新版本，收到停用通知立即停止查询。

```python
from scripts.public_catalog.lookup import lookup

result = lookup(path, trusted_sha256, "search", keyword="18 inch", category="K_TIP", limit=3)
card = lookup(path, trusted_sha256, "link", sku="EX-1")
price = lookup(path, trusted_sha256, "price", sku="EX-1")
```

文件格式见 schema.json，状态与行动对应关系见 lookup.RESPONSES。只接受 search、link 和 price 三种操作。参数错误抛出 ValueError，不读取文件。OUT_OF_RANGE 只保留解析契约。用 `python -m unittest scripts.tests.test_public_catalog -v` 跑虚构审批表和固定时刻的 S1–S33。
