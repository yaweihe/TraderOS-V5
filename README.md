# TraderOS V5.0

AI 个人职业交易操作系统。当前已完成基础行情、交易日志、OCR、复盘与策略规则引擎，并进入 Phase 5 行情接入开发。

> 开发环境可通过 `TDX_BASE_URL` 接入本地 tdx-api；上游异常时降级到确定性 fixture。社区接口仅用于开发验证，生产使用前需确认数据许可。系统输出不构成投资建议。

## 目录

```text
backend/        Java 21 + Spring Boot 3 业务后端
quant-service/  Python + FastAPI 数据中台
frontend/       Vue 3 + TypeScript + Vite Web 终端
docs/           架构与接口设计
```

## 快速启动

1. 复制 `.env.example` 为 `.env`，替换所有 `YOUR_*_HERE` 占位符。JWT 密钥至少 32 个字符。
2. 启动全栈：

```bash
docker compose up --build
```

3. 打开 `http://localhost:5173`。

开发种子账户为 `admin`，密码为 `password`。该账户只用于本地 fixture 环境，接入任何共享环境前必须删除或更换。

行情源连接超时可通过 `TDX_TIMEOUT_SECONDS` 配置。返回数据会统一换算为元和股，并携带数据源、观测时间、降级状态与质量门控结果；过期数据不会获得交易决策许可。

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
- `GET /api/v1/stocks?keyword=`
- `POST /api/v1/stocks/sync`：从配置的 TDX 适配器同步全量 A 股主数据
- `GET /api/v1/stocks/sync/latest`：查询最近一次主数据同步结果
- `GET|POST|DELETE /api/v1/watchlist`
- `GET /api/v1/market-data/{symbol}/quote`
- `GET /api/v1/market-data/{symbol}/klines?period=1d&limit=60`
- `GET /internal/v1/market-data/{symbol}/quote`（量化服务内部接口）
- `GET /internal/v1/market-data/{symbol}/klines`（量化服务内部接口）

Fixture 主数据源会为 `000002` 模拟失败，以验证自动降级到第二数据源。响应中的 `evidence` 和 `quality` 会记录降级及质量信息。

股票主数据同步通过 `TDX_BASE_URL` 指向独立的 `tdx-api` 服务，本地 Docker 默认使用 `http://host.docker.internal:8090`。同步会先校验完整结果，再批量更新；上游不可用或返回数量异常时保留现有主数据。该社区数据源适合本地研发，生产环境应换成具有明确授权和服务保障的数据源。

## Phase 2 API

- `POST /api/v1/analyses/{symbol}`：运行当前发布的示例策略并保存结果
- `GET /api/v1/analyses`：查询当前用户的分析历史
- `POST|GET /api/v1/trade-plans`：创建和查询交易计划
- `POST|GET /api/v1/trade-records`：创建和查询手工成交记录
- `GET /api/v1/trade-records/stats`：成交次数、买卖金额和费用摘要
- `POST /api/v1/trade-records/imports`：上传 1–4 张交易截图，识别并按置信度自动保存或生成草稿
- `POST /api/v1/trade-records/imports/{id}/confirm`：修订低置信识别草稿后确认入账
- `GET /internal/v1/engine/capabilities`：查询量化插件能力
- `POST /internal/v1/configs/validate`：校验指标引用、插件和依赖 DAG
- `POST /internal/v1/analyses`：执行配置快照

Phase 2 内置 `sma`、`rate_of_change`、`normalized_range` 插件和线性评分变换。示例策略仅用于验证配置执行框架，不来源于参考附件，也不构成交易建议。策略管理和规则 DSL 发布界面属于 Phase 4。

截图导入使用 RapidOCR 的本地 ONNX 模型，不把图片发送给第三方 OCR 服务。图片在内存中识别后丢弃，只保留 SHA-256 摘要、结构化字段与置信度；重复图片集合会被拒绝，低置信结果必须人工确认。

## Phase 3 API

- `POST /api/v1/holding-snapshots/imports`：识别并保存持仓快照
- `GET /api/v1/holding-snapshots`：查询本人持仓快照历史
- `POST /api/v1/reviews/daily?date=`：根据脱敏结构化事实生成并保存每日复盘
- `GET /api/v1/reviews/daily?date=`：查询指定日期复盘
- `GET /api/v1/reviews/daily/history`：查询最近复盘历史
- `POST /internal/v1/review-tasks`：生成带模型、提示版本和事实引用的复盘结果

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
- Java 后端是唯一面向浏览器的业务 API；量化服务的 `/internal` 接口在生产环境不得直接暴露公网。
- Phase 1 的内存缓存将在后续替换为 Redis 适配器；其接口和质量证据模型保持不变。
