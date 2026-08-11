# TraderOS V5.0

AI 个人职业交易操作系统。当前已完成基础行情、交易日志、OCR、复盘与策略规则引擎，并进入 Phase 5 行情接入开发。

> 当前真实行情链路为同花顺→东方财富→QuantDash→腾讯/新浪→Tushare，tdx-api 可作为本地最终补充源。fixture 默认关闭；各数据源的使用必须符合其授权条款。系统输出不构成投资建议。

## 目录

```text
backend/        Java 21 + Spring Boot 3 业务后端
quant-service/  Python + FastAPI 数据中台
frontend/       Vue 3 + TypeScript + Vite Web 终端
docs/           架构与接口设计
```

## 快速启动

1. 复制 `.env.example` 为 `.env`，替换所有 `YOUR_*_HERE` 占位符。JWT 密钥至少 32 个字符。
2. 启动全栈并执行冒烟测试：

```bash
./scripts/start_local.sh
```

3. 打开 `http://localhost:5173`。

脚本会执行 `docker compose up --build --detach --wait`，等待 MySQL、Redis、MinIO、量化服务、后端和前端全部健康，再验证前端、后端数据库健康状态、量化服务、登录、刷新令牌轮换、退出撤销、前端 API 代理及受保护的证券查询。重复验证可单独运行：

```bash
./scripts/smoke_test.sh
```

实时行情依赖外部数据源，默认不作为启动成功条件。需要同时检查实时行情时运行 `TRADEROS_SMOKE_CHECK_MARKET_DATA=true ./scripts/smoke_test.sh`。

真实行情的报价、5/15 分钟、2 小时和日线契约可通过
`./scripts/validate_live_market_data.sh` 重复验收。默认覆盖沪深股票、北交所股票和 ETF，
并检查价格、OHLCV、时间顺序、来源及质量标记；通过
`TRADEROS_MARKET_VALIDATION_SYMBOLS` 可替换空格分隔的测试标的。

本地 MySQL、Redis 和 MinIO 的备份恢复命令及覆盖操作注意事项见 [本地备份恢复运行手册](docs/02-本地备份恢复运行手册.md)。恢复脚本必须显式传入 `--confirm`，并会在修改数据前验证备份校验和。

发布前安全检查、残余风险和无破坏故障演练步骤见 [安全加固与故障演练](docs/03-安全加固与故障演练.md)。

开发种子账户为 `admin`，密码为 `password`。该账户只用于本地 fixture 环境，接入任何共享环境前必须删除或更换。

行情源连接超时可通过 `MARKET_DATA_TIMEOUT_SECONDS` 配置。连续失败的数据源按报价和各 K 线周期独立熔断，阈值与冷却时间由 `MARKET_DATA_CIRCUIT_*` 配置。返回数据统一为元和股，并携带来源、观测时间、降级状态与质量门控结果。

每个上游数据源独立执行非突发限流，报价和各周期行情共享该数据源的请求额度；默认每秒 5 次，通过 `MARKET_DATA_PROVIDER_REQUESTS_PER_SECOND` 调整。超过额度的请求排队等待而非丢弃，等待次数与累计等待时间计入数据源指标，`/health` 返回当前限流配置。

量化服务在配置 `REDIS_URL` 时使用 Redis 共享缓存标准化行情响应，TTL 由 `MARKET_DATA_CACHE_TTL_SECONDS` 控制。Redis 暂时不可用时自动降级到进程内存缓存，不阻断行情请求；`/health` 会显示当前缓存后端及可用状态。

`GET /internal/v1/metrics/market-data` 按数据源和能力返回上游尝试次数、成功/失败次数、成功率、平均/最大/累计耗时、熔断跳过次数和最后请求时间。指标不包含证券代码、密钥、响应正文或交易信息；缓存命中不计作上游请求。每轮健康扫描后，聚合指标和告警转换历史会写入 Redis，并在量化服务重启时恢复；Redis 不可用时自动保留进程内状态，不阻断行情请求。

指标同时返回固定延迟桶与 `latencyP95Ms`，用于跨重启累计的近似 P95 服务等级观测。缓存命中性能可通过 `python scripts/benchmark_market_data.py` 复测；脚本先预热一条报价，只并发访问量化服务缓存，默认执行 100 次请求、并发 10，并以 P95 小于 300ms 且零错误为通过条件。

`GET /internal/v1/alerts/market-data` 根据真实请求成功率、平均延迟和熔断状态返回 `OK/WARNING/CRITICAL`。默认至少累计 5 次请求才评估成功率和延迟，熔断开启则立即生成严重告警。供应商明确不支持的能力只记录 `unsupportedSkips`，不计入失败率。阈值通过 `MARKET_DATA_ALERT_*` 环境变量配置。

行情健康扫描默认关闭，通过 `MARKET_DATA_MONITOR_ENABLED=true` 启用；扫描标的、周期和间隔由 `MARKET_DATA_MONITOR_*` 配置。扫描绕过缓存以验证真实上游，但不读取用户自选或交易数据。`POST /internal/v1/monitoring/market-data/scan` 可手工执行一轮，`GET /internal/v1/monitoring/market-data/status` 查询扫描及持久化状态，`GET /internal/v1/alerts/market-data/history` 查询告警开启和恢复事件。扫描间隔内尚未落盘的普通请求指标在异常退出时可能丢失。

量化服务接受并返回 `X-Request-ID`，可选接受并返回 `X-Task-ID`；缺少或格式不安全的请求标识会自动替换。每个请求输出一条 JSON 结构化日志，只包含链路标识、HTTP 方法、路径、状态码和耗时，不记录查询参数、请求正文、凭证或行情响应。

配置 `INTERNAL_SERVICE_TOKEN` 后，量化服务的 `/internal/v1/*` 接口只接受携带匹配 `X-Internal-Service-Token` 的请求；Java 后端使用专用 `RestClient` 自动添加该请求头，令牌不会发送给 TDX 或其他数据源。令牌至少需要 32 个字符，禁止提交到 Git；`/health` 始终保持匿名访问，便于容器健康检查。未配置时保留本地开发兼容模式。

策略规则内置三个待校验草稿：“七维动态评分系统（抽象版）”“三级周期门控策略（抽象版）”和“多周期量价共振策略（抽象版）”。它们只提炼多维评价、递进门控和交叉验证思想，采用 TraderOS 独立指标与阈值，不复制参考资料中的具体业务逻辑，也不会自动发布。

## 本地开发

量化服务：

```bash
cd quant-service
python3 -m uvicorn app.main:app --reload
python3 -m unittest discover -s tests -v
```

前端：

```bash
cd frontend
npm install
npm run dev
npm run build
```

Java 后端需要 JDK 21 与 Maven 3.9：

```bash
cd backend
mvn test
mvn spring-boot:run
```

## Phase 1 API

- `POST /api/v1/auth/login`
- `POST /api/v1/auth/refresh`：使用 HttpOnly Cookie 轮换刷新令牌并签发新访问令牌
- `POST /api/v1/auth/logout`：撤销当前刷新令牌并清除 Cookie
- `GET /api/v1/users/me`：查询当前访问令牌对应的用户资料和角色
- `GET /api/v1/stocks?keyword=`
- `POST /api/v1/stocks/sync`：从配置的 TDX 适配器同步全量 A 股主数据，仅 `ADMIN` 角色可调用
- `GET /api/v1/stocks/sync/latest`：查询最近一次主数据同步结果
- `GET /api/v1/admin/users`：管理员查询用户列表
- `POST /api/v1/admin/users`：管理员新增用户，默认授予 `USER` 角色
- `PATCH /api/v1/admin/users/{id}/status`：管理员启用或停用账号
- `PUT /api/v1/admin/users/{id}/roles`：管理员调整用户角色
- `PUT /api/v1/admin/users/{id}/password`：管理员重置用户密码并撤销其刷新令牌
- `GET|POST|DELETE /api/v1/watchlist`
- `GET /api/v1/market-data/{symbol}/quote`
- `GET /api/v1/market-data/{symbol}/klines?period=1d&limit=60`
- `GET /api/v1/data-quality/{symbol}`：汇总报价及 5/15 分钟、2 小时和日线的数据源与质量状态
- `GET /internal/v1/market-data/{symbol}/quote`（量化服务内部接口）
- `GET /internal/v1/market-data/{symbol}/klines`（量化服务内部接口）

响应中的 `evidence` 和 `quality` 会记录降级、熔断及质量信息。仅在显式设置 `ENABLE_FIXTURE_FALLBACK=true` 时才允许 fixture 兜底。

股票主数据同步仍可通过 `TDX_BASE_URL` 指向独立 tdx-api。同步会先校验完整结果再批量更新；上游异常时保留现有主数据。

## Phase 2 API

- `POST /api/v1/analyses/{symbol}`：运行当前发布的示例策略并保存结果
- `GET /api/v1/analyses`：查询当前用户的分析历史
- `GET /api/v1/stocks/{symbol}/analyses`：按标的查询当前用户的分析历史
- `GET /api/v1/analyses/{id}`：查询本人分析详情及是否支持重放
- `GET /api/v1/analyses/{id}/explanation`：查询本人分析的质量、指标和规则解释
- `POST /api/v1/analyses/{id}/replay`：使用原策略和原标准化行情快照确定性重放
- `POST|GET /api/v1/trade-plans`：创建和查询交易计划
- `POST|GET /api/v1/trade-records`：创建和查询手工成交记录
- `GET /api/v1/trade-records/stats`：成交次数、买卖金额和费用摘要
- `POST /api/v1/trade-records/imports`：上传 1–4 张交易截图，识别并按置信度自动保存或生成草稿
- `GET /api/v1/trade-records/imports/{id}`：查询本人一次 OCR 导入的完整多笔草稿、告警与关联成交
- `GET /api/v1/trade-records/imports`：查询本人最近 20 次 OCR 导入批次摘要
- `POST /api/v1/trade-records/imports/{id}/confirm`：修订低置信识别草稿后确认入账
- `GET /internal/v1/engine/capabilities`：查询量化插件能力
- `POST /internal/v1/configs/validate`：校验指标引用、插件和依赖 DAG
- `POST /internal/v1/analyses`：执行配置快照

Phase 2 内置 `sma`、`rate_of_change`、`normalized_range` 插件和线性评分变换。示例策略仅用于验证配置执行框架，不来源于参考附件，也不构成交易建议。策略管理和规则 DSL 发布界面属于 Phase 4。

手工创建交易计划和成交记录支持可选 `Idempotency-Key` 请求头；同一用户以相同键重试相同请求会返回原记录 ID，复用该键提交不同内容会返回 `409 CONFLICT`。

截图导入使用 RapidOCR 的本地 ONNX 模型，不把图片发送给第三方 OCR 服务。图片在内存中识别后丢弃，只保留 SHA-256 摘要、结构化字段与置信度；重复图片集合会被拒绝，低置信结果必须人工确认。

## Phase 3 API

- `POST /api/v1/holding-snapshots/imports`：识别并保存持仓快照
- `GET /api/v1/holding-snapshots`：查询本人持仓快照历史
- `POST /api/v1/reviews/daily?date=`：根据脱敏结构化事实生成并保存每日复盘
- `GET /api/v1/reviews/daily?date=`：查询指定日期复盘
- `GET /api/v1/reviews/daily/history`：查询最近复盘历史
- `POST /internal/v1/review-tasks`：生成带模型、提示版本和事实引用的复盘结果
- `GET /api/v1/trading-profile`：根据本人近 90 日成交与计划生成描述性交易画像

当前默认复盘 Provider 为本地确定性引擎，不需要外部密钥；它用于验证事实汇总、纪律规则、版本追踪和持久化链路，不提供行情预测。后续接入大模型时必须继续使用脱敏事实契约，且不得把密钥、截图或其他用户数据写入日志。

## Phase 4 API

- `GET|POST /api/v1/strategies`：查询或新建本人策略草稿
- `GET /api/v1/strategies/{id}`：读取本人策略草稿
- `PUT /api/v1/strategies/{id}/draft`：保存可编辑草稿
- `POST /api/v1/strategies/{id}/validate`：校验指标 DAG 与白名单规则 DSL
- `POST /api/v1/strategies/{id}/publish`：发布不可变新版本
- `GET /api/v1/strategies/{id}/versions`：查询历史发布版本
- `POST /api/v1/strategies/{id}/simulate?symbol=`：使用草稿模拟运行，不写正式分析历史
- `GET /api/v1/strategies/{id}/diff?fromVersion=&toVersion=`：比较两个发布版本
- `POST /api/v1/strategies/{id}/versions/{version}/rollback`：复制旧快照并发布为新版本
- `GET /api/v1/strategies/{id}/audit`：查询策略操作审计日志
- `POST /api/v1/analyses/{symbol}?strategyId=`：使用本人指定的最新已发布策略执行分析

规则 DSL 只允许文档约定的比较、逻辑操作符和风险动作，不执行 Python、JavaScript、SQL 或动态表达式。规则按优先级执行，阻断结论不可逆，多条仓位限制取最严格值；每次分析保存条件真假值、执行动作和风险修正轨迹。发布版本不可修改，回滚通过复制旧快照形成新版本，所有策略变更均保留用户隔离的审计记录。

## 安全说明

- 不要提交 `.env`、真实行情密钥、Token、Cookie、交易截图或个人交易数据。
- 刷新令牌只通过 `HttpOnly + SameSite=Strict` Cookie 传输，数据库只保存 SHA-256 摘要；HTTPS 环境必须设置 `JWT_SECURE_COOKIE=true`。
- 登录默认连续失败 5 次后锁定 15 分钟，限制状态在数据库中共享，且只保存规范化用户名的 SHA-256 摘要。阈值可通过 `MAXIMUM_LOGIN_ATTEMPTS` 和 `LOGIN_LOCK_SECONDS` 调整。
- 当前内置 `ADMIN`、`USER` 两个角色。访问令牌携带短期角色快照；刷新令牌轮换时会重新读取数据库角色，因此权限调整会在下一次刷新后生效。普通用户不会看到全量证券同步入口，后端同时对该接口执行管理员权限校验。
- 每次认证请求都会校验账号当前状态；管理员停用账号后，该账号已有的访问令牌和刷新令牌都会立即失效。
- 浏览器可传入安全的 `X-Request-ID`；缺失或格式不合法时后端自动生成。该标识同时返回在响应头、标准 JSON 的 `requestId` 字段，并透传给量化服务用于跨服务排障。
- 每个 API 调用同时使用独立 `X-Task-ID`；前端生成或后端补齐后，会在响应头返回并透传给量化服务，供分析、复盘和 OCR 任务关联日志。
- 分析和复盘把 `taskId` 保存在结果 JSON；交易截图导入与持仓快照保存独立任务字段，历史详情页可在服务重启后继续查询该编号。
- 业务校验、认证、授权和上游异常统一返回 `{code,message,data,requestId}`；未知服务端异常不会把堆栈、SQL 或内部凭证暴露给客户端。
- Java 后端是唯一面向浏览器的业务 API；量化服务的 `/internal` 接口在生产环境不得直接暴露公网。
- 行情共享缓存已支持 Redis；尚未配置 Redis 持久化和高可用方案。
