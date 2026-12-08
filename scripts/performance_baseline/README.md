# 方舟性能基线

从仓库根目录运行。结果为 JSON，每条请求只保存状态、计时、字节数和缓存事件。业务响应正文、凭据、SQL 内容和明细单号均不落盘。将结果写到 `tmp/`。对比时保留同一个测量点、脚本版本、账号权限和数据范围，复用日期、关键词、分页、明细单和请求顺序，并记录各次实际发布版本。

## 北京公网及本机 HTTP

需要 `httpx`。在有权访问指定数据的环境中，通过 `ARK_BASELINE_ACCESS_TOKEN` 注入已有访问令牌。脚本只发送允许的 GET，串行执行，遇到鉴权失败结束该用例，遇到限流或服务不可用结束该轮。匿名连通性探测用 `--anonymous`。工作台问候与登录续期会发送 POST。内贸详情可能补写行号，客户事项摘要会对账并提交，发票编辑库存核验可能向小满签发访问令牌。这五项均跳过线上采样。

```powershell
python scripts/performance_baseline/api.py --origin https://leshine.cloud --boundary beijing-public --as-of 2026-12-08 --scope <scope-label> --output tmp/performance-baseline/beijing-public.json
python scripts/performance_baseline/api.py --origin http://127.0.0.1:8001 --boundary loopback-http --as-of 2026-12-08 --scope <scope-label> --output tmp/performance-baseline/loopback.json
```

- `--scope` 记录角色与可见范围标签。默认每个用例 12 次，请求之间间隔 0.5 秒。可用 `--case` 选用例或用 `--samples` 调整样本数。
- `total_ms` 从测量机发请求到收完整响应，包含连接复用差异、传输和客户端读取。`headers_ms` 到响应头可用。HTTP/1.1 使用单连接池，首个请求可能包含 DNS、TCP 和 TLS 建连。公网测点是测量机到 `leshine.cloud`，本机 HTTP 测点是测量机到环回服务。插件、系统网络路径和代理变更均需记录。
- `response_bytes` 为解码后的正文，`encoded_bytes` 为客户端读取的内容编码后正文。两者均不含协议头。仅成功的 JSON 业务样本参与分位数。采用最近秩法 `ceil(n × p)`，小样本的 P95、P99 往往都等于最大值。403 等失败与成功样本分开保存。
- 经营分析、发票汇总和工作台回款等使用 `--as-of` 生成固定日期。风向标、备货及页面自身使用当天或当前镜像的数据，复跑时记录北京时间、数据水位和交易模式。HTTP 请求无法观察生产进程内三种业务缓存的命中情况。

## 隔离环境的接口内部

使用项目后端依赖、已准备的脱敏 MySQL 双库和已有测试账号访问令牌。显式指定一份隔离配置文件，并通过 `ARK_BASELINE_FIXTURE_TOKEN` 注入令牌。配置使用项目已有 `COMMISSION_DB_*`、`BUSINESS_DB_NAME`、`TRANSACTION_MODE` 和 `COMMERCE_PHASE` 等键。脚本仅接受 `127.0.0.1` 上的 `ark_baseline_*` 主库，要求服务端连接会话只读，绕过应用启动及后台任务，并禁用小满实查凭据。请使用本地隔离数据库的只读账号。

```powershell
python scripts/performance_baseline/internal.py --fixture-config <fixture-config> --as-of 2026-12-08 --scope <scope-label> --invoice-id <id> --order-id <id> --output tmp/performance-baseline/internal.json
```

- `app_ms` 覆盖应用 ASGI 请求，包含依赖、路由、响应与清理。`total_ms` 另包含测试客户端开销。SQL 条数按 SQLAlchemy 游标执行次数计量，`db_ms` 为驱动执行累计时间，含往返及驱动在执行阶段取回的数据。连接探活不计入业务 SQL。`checkout_ms` 单独覆盖应用连接池取连接、连接初始化及预探活。`serialization_ms` 覆盖 FastAPI 响应校验/编码及 JSON 渲染，业务代码较早完成的对象组装留在应用总耗时内。
- `--invoice-id` 选镜像足以支撑核验的发票，`--order-id` 选一张明细已编号的内贸订单，复跑时复用。省略 ID 会跳过对应详情。隔离样本遇到业务写入被数据库拒绝时记为失败，库存需实查的返回不能替代真实小满路径。
- 回款快照以索引复用或重建计，订单画像以缓存查询后复用或回扫计，风向标以明细复用或读取计。命中率分母为成功请求内可判定的缓存访问次数，同一发票汇总可发生多次访问。访问不可用、绕过、未触发、请求内混合、HTTP 边界未知分开记录。新进程自然从空缓存开始，不主动清缓存或拼随机参数，风向标与驾驶舱可能共用缓存。要测某用例的冷启动，用新进程单独运行该用例并记录此口径。

## 前端生产构建

需要 Python `playwright`（1.48+）、`brotli`、`httpx` 和 Edge 或 Chrome。`--origin` 使用公开 GET 读取部署中的静态产物，`--dist` 使用本地 `npm run build` 产物。Chromium 每条路径用独立冷上下文，禁用 Service Worker，并拦截 WebSocket。页面指定元素可见并等待 500 毫秒无网络活动后结束。登录、工作台用桌面视口，两个扫码入口用移动视口，均停在页面初次打开、不启动相机。

```powershell
python scripts/performance_baseline/frontend.py --origin https://leshine.cloud --output tmp/performance-baseline/frontend-beijing-build.json
python scripts/performance_baseline/frontend.py --dist frontend/dist --output tmp/performance-baseline/frontend-local-build.json
```

模拟登录账号拥有完整权限，业务请求与外部资源在浏览器拦截，生产只收到白名单内静态文件的 GET。请求数包括 HTML 和实际加载的同源静态资源，另记模拟接口与第三方尝试数量。原始字节为文件正文，gzip 级别 6、Brotli 质量 11 均按文件独立重算，供构建间比较。资源摘要记录同轮复核用的 SHA-256。若新增首屏接口或产物目录，先核对其用途，再完善模拟数据或静态边界。

## 本地检查

```powershell
python -m unittest discover -s scripts/performance_baseline -v
```

## 北京生产进程内只读采样

仅在得到生产只读采样授权时使用 `beijing.py`。通过既有 SSH 连接，在 `/tmp` 建立权限为 `0700` 的临时目录，将 `api.py`、`internal.py` 和 `beijing.py` 复制到该目录。用线上已安装的解释器从临时目录运行。结果复制回本地 `tmp/` 后删除该临时目录。保留发布版本号和 `same_backend_pid_and_revision`，以确认采样期间后端没有切换。

```bash
PYTHONDONTWRITEBYTECODE=1 /home/ubuntu/commission-system/backend/.venv/bin/python3 beijing.py --as-of 2026-12-08 --scope existing-full-read --samples 10 --interval 0.5 --output "$PWD/result.json"
```

- 使用正在运行的北京后端配置，但在独立进程中加载当前发布代码。已有 `super_admin` 的实际权限仅传给进程内路由依赖，账号和令牌无需创建。跳过清单中已识别的 3 个有副作用的 GET，禁用应用生命周期，每条新连接先设为并验证 MySQL 会话只读。应用侧拒绝写入、表锁定所需的读语句和向数据库地址之外发起的连接。
- 每个用例按冷、热配对。冷样本前释放本采样进程的连接池，并清除此进程的回款索引、订单画像与筛选、风向标四处应用缓存。热样本复用前一个冷请求形成的连接和应用缓存。生产服务缓存、数据库缓冲池、磁盘和镜像状态保持其自然状态。无上述应用缓存的用例仍区分连接池首次取用与复用。
- 生产现场有超时、权限、条件分支或业务错误时，保留问题对应的状态和已取得的样本。缓存结果按实际访问计，冷热标记表示测量环境准备方式，具体命中、未命中和未触发仍以探针观察为准。
- `--receipt-snapshot-metadata` 在采样结束后另查回款快照是否存在及水位年龄。它不读取快照明细，不改变采样计时或缓存命中统计。
