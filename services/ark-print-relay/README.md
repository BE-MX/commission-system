# Mac 测试站转发到办公室打印中心

这个程序在 Mac 上作为源站的一个标准打印端运行。每次只领取一个任务，把原 PDF 提交到办公室的专用测试渠道。Mac 不需要安装打印机驱动。打印机由办公室打印助手接管。

## 接入前

- 使用 macOS 和 Python 3.10 以上版本，只用标准库。Mac 需要能解析两个站点的主机名并通过 HTTPS 访问。
- 源站的 `/test-health` 须返回 `environment=warehouse-test`。只允许连接仓库测试站，禁止填写正式业务渠道。源站须支持标准助手的 `channels`、`heartbeat`、`claim`、`finish`，领取结果须提供任务编号、64 位小写十六进制回执和 Base64 编码的 PDF。请停用源站同一渠道原来的打印端，避免设备争用。
- 在办公室建立专用测试渠道，使用 1.2.0 或更新版打印助手连接打印机，恢复渠道并确认设备在线。给 Mac 单独签发此渠道的**提交密钥**。办公室的打印端密钥和管理密钥都不交给 Mac。
- 源站的 `QR1.key` 是源站打印端密钥。办公室的提交密钥以 `src_` 开头，后接 64 位小写十六进制字符。两个密钥文件都只放密钥本身。两端渠道代码可以不同，均须为自定义渠道。

## 首次配置和只读检查

以下命令从本目录执行。程序只需 `relay.py`，可与配置样板一同复制到 Mac。仅首次创建配置时运行下面这组命令。

```sh
python3 --version
umask 077
mkdir -p "$HOME/.ark-print-relay"
cp -n config.example.json "$HOME/.ark-print-relay/config.json"
# 如果接入包已包含核对过的测试证书，可直接复制到私有目录。
if [ -f Ark-Test-CA.cer ]; then cp -n Ark-Test-CA.cer "$HOME/.ark-print-relay/"; fi
open "$HOME/.ark-print-relay"
```

核对测试负责人提供的证书指纹。将源站证书 `Ark-Test-CA.cer`、源站渠道密钥 `QR1.key` 和办公室提交密钥 `center-submit.key` 放在打开的私有目录内，勿放入代码仓库或共享目录。核对配置后执行检查。

```sh
chmod 700 "$HOME/.ark-print-relay"
chmod 600 "$HOME/.ark-print-relay/config.json" "$HOME/.ark-print-relay/QR1.key" "$HOME/.ark-print-relay/center-submit.key"
nano "$HOME/.ark-print-relay/config.json"
python3 relay.py check
```

- `source_origin` 样板为 `https://maxmoudemacbook-air.local:18443`，`target_origin` 默认使用 `https://lan.leshine.cloud`。只允许 HTTPS 根地址，不跟随跳转。源站只信任配置的测试 CA（PEM 或 DER），办公室连接使用 Python 的默认可信证书。
- `source_instance` 标识一套源站任务编号。源站重启、网络地址变更或密钥更换时保留该值。若重建源站数据并从头编号，先处理完旧回执，再给新数据设置不同的实例名。每个实例使用独立私有目录。
- `source_channel` 与 `target_channel` 分别对应源站渠道及办公室测试渠道。密钥文件和证书的相对路径以配置目录为准。
- `check` 只请求源站 `/test-health`、`channels` 和中心 `source`，核对身份、渠道、暂停情况和中心就绪状态。它不会上报心跳、领取、提交、回写或创建本地记录。预检通过仍需现场用一张已获准的测试标签验证源站是否实际提供 PDF、中心打印结果和出纸尺寸。

## 运行和恢复

确认允许实际打印后运行，按 Ctrl+C 停止。也可加 `--config /absolute/path/config.json` 指定其他私有目录。同一配置目录只允许一个转发进程。

```sh
python3 relay.py run
```

- 程序从请求领取起算，30 秒内才允许发起一次提交。中心排队上限为 2 分钟，打印端领取后有 7 分钟回报结果。源站回执窗口为 10 分钟。只有中心返回 `sent` 才回报成功，这表示助手已发送给打印机，仍需现场核实出纸。
- 提交前把源任务号、回执、原文件摘要、稳定编号及配置指纹等写入私有的 `pending.json`，PDF 只在转发进程内存中处理。稳定编号由源站实例、源渠道和源任务号生成。提交响应丢失时只带稳定编号和原文件摘要查询。回写源站中断时只重试同一回执。恢复时使用原配置重新运行，无需重新提交。
- 中心返回失败或取消时向源站回报失败。源站缺少有效 PDF、中心明确拒收、回执冲突或 570 秒后仍无法确认结果时，程序保留核对记录并停止领取。遇到领取响应丢失时，源站可能已领出任务且本机没有回执，请在源站核对超时记录。程序不会自动补打。
- 已确认回执后，私有目录内的 `history.jsonl` 记录源站实例、两端渠道和任务编号、幂等号及成功标记，便于核对，不含密钥、回执和标签。若程序提示人工核对，先按源任务号和记录中的中心任务号比对两边状态及实际出纸。不要公开或传送 `pending.json`，其中含回执。只有确认不再需要自动恢复后，才将该文件移到同一私有目录中另名归档，再重新运行。需要补打时由操作人确认后在源站创建新任务。

## 本地隔离测试

从仓库根目录运行。测试使用模拟接口和临时目录，不连接真实站点或打印机。

```sh
python3 -B -m unittest discover -s services/ark-print-relay -v
```
