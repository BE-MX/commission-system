# 北京历史发布工作树

北京后端和色彩工作台专项发布会建立独立的 Git 工作树。这里复用北京发布锁，单独核对工作树登记。办公室候选、静态资源、业务数据、色彩备份和发布回执不在删除范围内。

## 哪些版本保留

- 当前代码、后端成功版本、色彩工作台在用版本及成功记录列出的上一版都保留。导航专项更新后允许主目录领先，但要同时核对成功记录、候选提交、后端差异和静态站链接。服务失败、准备后无启用证据、工作树来源不明时保留。色彩当前记录与成功记录不一致或无法确认线上版本时整轮中止。
- 七天内新建或重新准备的版本都保留，覆盖一周内的密集改发。另外保留最近五个已启用、目录存在且 Git 登记匹配的历史版本，当前版本不占名额。服务就绪记录、后续准备时使用的不同基线可证明启用。回退仍要核对数据库兼容性和依赖。
- 扫描进程、系统和用户服务、PM2 保存记录、定时任务、挂载点、专项发布回执及当前或未确认完成的恢复单元。每次准备都会产生一份单元模板，已完成的历史模板本身不证明仍被使用。软链接按字面路径和解析后的目的地核对，覆盖 /home、/root、/etc、/opt、/usr/local、/var/www。进程环境仅提取提交号，环境文件只核对路径和链接，不读取 .env 内容。其他机器、未加载的私有环境变量、扫描范围外的文件及临时人工计划需在审批时另行排除。上轮进程命中的 73ab8fe6 缺少原始进程证据，单独保留。
- 仅允许固定目录内以完整小写提交号命名的真实目录，须已合入线上、独立检出、未锁定且 Git 双向登记匹配。保留有本地改动、未知忽略项、意外软链接或登记异常的目录。允许的忽略项限于后端环境链接、已知空上传目录、Python 字节码、工作台依赖、权限为 0600 的生成配置、已知类型声明、构建清单中的产物及 Wrangler 构建配置和空临时目录。依赖树核对链接和常见数据文件扩展名，不证明每个依赖文件均未经修改。
- 只累计全部硬链接都在拟删范围内的普通文件分配块，同一文件计一次。目录、链接本身、Git 管理文件、延迟释放与扫描期间变化会造成差异。

## 安装和停用

仅北京。以下步骤须另获上线授权。从已审查版本的 deploy 目录执行。系统服务以管理员权限读取跨用户进程，Git 操作降为 ubuntu。脚本和执行回执放在管理员控制的目录，避免随线上代码切换。

~~~sh
sudo install -D -o root -g root -m 0644 checkout_retention.py /usr/local/lib/ark/checkout_retention.py
sudo install -d -o root -g root -m 0700 /var/lib/ark-checkout-retention
sudo install -o root -g root -m 0644 systemd/ark-checkout-retention.service systemd/ark-checkout-retention.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/ark-checkout-retention.service /etc/systemd/system/ark-checkout-retention.timer
sudo systemctl daemon-reload
sudo systemctl enable --now ark-checkout-retention.timer
sudo systemctl list-timers ark-checkout-retention.timer
sudo journalctl -u ark-checkout-retention.service
~~~

每周日北京时间 03:20 起随机延迟至多 15 分钟，只预览。错过时开机补跑。定时任务最长运行 45 分钟。停用用 sudo systemctl disable --now ark-checkout-retention.timer，已开始的预览可用 sudo systemctl stop ark-checkout-retention.service 停止。

## 审批和执行

手动预览加 --estimate 后，标准输出为完整 CSV，标准错误为运行记录和预计释放字节数。也可经 SSH 标准输入传入脚本，在本机保存两路输出。只使用退出码为零、有 finished 且 errors 为零的完整清单。撞上发布锁时记录 skipped，本轮无清单。

~~~sh
sudo timeout 2700 nice -n 19 ionice -c3 python3 -I -B /usr/local/lib/ark/checkout_retention.py --estimate
~~~

仅在具体清单获得删除授权后操作。每份都会持锁重新扫描全部引用，可能需要数分钟，期间发布可能因锁忙退出。先在无发布和专项维护的窗口试一份，按实测时间安排小批次，避免超过 45 分钟。存储切换、门户配置更新及办公室发布的跨阶段等待不完全受北京锁约束。

将已批准的完整小写提交号逐行写入 root 所有、权限 0600 的 /root/approved.txt，不含标题、重复项、空行和其他字符。核对文件内容和审批原文一致。系统管理器直接读取文件并保存日志，断开 SSH 不会关闭日志流。提交运行请求成功只说明任务已启动。

~~~sh
sudo systemd-run --unit=ark-checkout-apply --collect --property=Type=exec --property=Nice=19 --property=IOSchedulingClass=idle --property=RuntimeMaxSec=45min --property=StandardOutput=journal --property=StandardError=journal /usr/bin/python3 -I -B /usr/local/lib/ark/checkout_retention.py --apply /root/approved.txt
sudo journalctl -u ark-checkout-apply.service
~~~

每份删除前把 removing 写入 /var/lib/ark-checkout-retention/提交号.json 并同步磁盘。Git 非强制移除后复核目录与登记，再写 removed。检查阶段单份失败继续下一份，最终退出非零。实际移除中断或失败留下 removing 或 failed，后续删除一律拒绝，避免覆盖未核查的现场。日志只记失败命令名和退出码，不复制敏感参数或原始错误输出。

遇到中断，先查系统日志、对应回执、目录和 git worktree list --porcelain。目录和登记均无时核对确实已移除，均在时查有无部分缺失。一端缺失或内容残缺须另行制定恢复方案。人工核查并获处理授权后，将已核查回执移入管理员控制的独立归档目录，保留原件和核查结论。重新预览和审批剩余部分，不强删或盲目重试。

## 已删除提交的重新准备

对已有 colorwork/build-提交号.json 且构建清单非空的提交，删掉工作树后直接重新准备同一提交，新的 dist 为空，必定被旧构建摘要拦住。可能留下新建工作树和环境链接。清理工具不改发布记录，不自动移动构建摘要。

优先使用保留的回退版本或另一个经过审查的新提交。确需原提交时，停止反复尝试，核对该提交的工作树登记、服务、构建摘要、准备回执和验证目录，确认没有活跃使用者。在单独批准的维护窗口持有北京发布锁，备份并核对这些材料，仅归档该提交失效的构建摘要，保留后端准备记录和业务数据。释放维护锁后由受管发布入口重新准备，核对重建产物、依赖和服务健康，再按发布审批流程处理。任何不一致均停止并保留现场。
