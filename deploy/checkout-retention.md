# 北京历史发布工作树

北京后端的 remote_backend.prepare 和色彩工作台的 colorwork_runtime 通过 git worktree add --detach 创建目录。办公室候选依赖另一套创建回执，静态资源、存储维护、色彩备份各有独立范围。这里复用北京 backend.lock 和系统定时任务，独立核对 Git 登记。发布流程、已有清理任务和业务数据不变。

## 哪些版本保留

- 正在运行、服务配置指定、挂载、外部软链接、成功记录及恢复记录指向的版本都保留。查进程命令、工作目录、可执行文件、内存映射和打开文件。软链接扫描安装目录、系统服务目录、/opt 和 /usr/local。外部机器、其他目录和临时人工计划不在本机证据内，审批时须排除另有用途的版本。
- 至少保留七天内创建或重新准备的版本，覆盖一周内的密集改发。另保留最近五个有服务就绪或后续发布以它为基线的版本，低频发布也留出回退余地。实际回退仍须验证数据库兼容和依赖。
- 只考虑有同名后端准备回执、在该次准备后有启用证据的旧版本。准备回执本身长期存在。单有准备记录、自指的上一版、较新的待激活记录都不能证明完成。失败或未结束的服务切换保留相关版本。色彩工作台当前记录与成功记录不一致、主目录与上次成功发布不一致、全局检查出错时中止。
- 仅限固定目录下 40 位小写提交号的真实目录。仅允许同名同提交、独立检出、未锁定且双向登记一致的 Git 工作树。工作树有改动、上传目录非空、环境链接异常或无法核对时保留。Git 忽略的生成文件随工作树移除，包含工作台生成的本地配置和依赖。清理前确认没有另存的忽略文件。
- 空间预估只累计普通文件实际分配的块。同一文件只有全部硬链接都在拟删范围内才计一次。目录、链接本身、Git 管理文件和扫描期间变化会造成差异。

## 安装与停用

仅北京。以下步骤须另获上线授权。从已审查版本的 deploy 目录执行。以管理员权限读取跨用户进程，Git 操作降为 ubuntu。脚本独立安装，防止随线上代码切换。

~~~sh
sudo install -D -o root -g root -m 0755 checkout_retention.py /usr/local/lib/ark/checkout_retention.py
sudo install -m 0644 systemd/ark-checkout-retention.service systemd/ark-checkout-retention.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/ark-checkout-retention.{service,timer}
sudo systemctl daemon-reload
sudo systemctl enable --now ark-checkout-retention.timer
sudo systemctl list-timers ark-checkout-retention.timer
sudo journalctl -u ark-checkout-retention.service
~~~

每周日北京时间 03:20 起随机延迟至多 15 分钟，只预览。错过时开机补跑。停用用 sudo systemctl disable --now ark-checkout-retention.timer，已开始的预览可用 sudo systemctl stop ark-checkout-retention.service 停止。

## 审批与执行

手动预览可加 --estimate。只信任有 finished 且 errors 为零、退出码为零的完整清单。每轮和每份结果输出 JSON 行，定时任务由系统日志保存。只读远程预览可经标准输入执行并在本地保存输出。

~~~sh
sudo timeout 2700 nice -n 19 ionice -c3 python3 -I -B /usr/local/lib/ark/checkout_retention.py --estimate
~~~

删除须先取得针对具体清单的授权。仅把获批的完整提交号逐行放入 approved.txt，小批量安排在无发布窗口。以下命令通过系统日志记录执行过程。

~~~sh
sudo systemd-run --wait --pipe --collect --property=Nice=19 --property=IOSchedulingClass=idle /usr/bin/python3 -I -B /usr/local/lib/ark/checkout_retention.py --apply < approved.txt | systemd-cat -t ark-checkout-apply
sudo journalctl -t ark-checkout-apply
~~~

执行管道前在 Bash 启用 set -o pipefail。每份单独尝试取得北京发布锁，持锁重新扫描引用，耗时可达数分钟，期间发布会因锁忙退出。Git 非强制移除并回查目录及登记。任何失败返回非零，其余继续。若只看到 removing、失败或日志中断，先检查现场及 git worktree list --porcelain，禁止强删或盲目重试。发布准备回执、色彩构建摘要和备份均留存。被清理的旧提交不再作为直接回退目标，重新准备同一提交可能因原构建摘要仍在而被拒绝，优先使用保留版本或新提交。
