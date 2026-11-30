# 织梭纹样·多综织机错综复穿

按织台和优先级交接需要复穿的样片，签发后提供第一轮可返拆编号。

织梭工坊 · 5 人负责三台多综小织机的打样复穿。换梭后操作员录入经线张力、开口空隙与织纹重复长度。上一班按单项超线挑样，错综样需要反向找回穿线路径。

- 高张力和窄开口联动，单阈值反复漏报。
- 历史返拆标签和新批样片需分开。
- 仅能返拆两组，班长需要按风险分配织台。

**上游** 试织样片编号、织台、张力、开口与花纹周期，历史样片附拆解真值。

**下游** 按织台和优先级交接需要复穿的样片，签发后提供第一轮可返拆编号。

## 业务接口

| 模块 | 接口 |
|---|---|
| 试织批 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 错综校验 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 返穿优先次序 | `GET /api/domain/rethread-board/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 织台返穿单 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 回传拆解标签 | `GET/POST /api/datasets/{id}/labels` 登记晚到的拆解真值 |
| 按织台重校准 | `POST /api/runs/{id}/recalibrate` 依据回传标签重算复穿风险 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**显式对角特征交叉与独立温标校准逻辑回归**

对张力、开口和重复长度保留主项，同时加入张力×开口和开口×重复的中心化交叉项。仅训练历史样片拟合缩放与分类，在独立校准批对分类 logit 拟合一元 sigmoid。留出比较交叉模型与主项基线的 Brier 与 ROC AUC。待复穿样按校准概率排序，每台最多签入两个建议工位。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 记录编号 | text |
| `split` | 用途 | 训练 / 校准 / 留出 / 待处理 |
| `loom` | 织台 | ZS-1 / ZS-2 / ZS-3 |
| `tension` | 经线张力相对值 | 0–12 |
| `opening` | 开口间隙 mm | 1–25 |
| `repeat` | 纹样周期 cm | 1–30 |
| `fault` | 历史错综标签 | 0–1 · 可空 |

运行参数 `risk` 默认 0.7，范围 0.5–0.99。达到阈值且处于织台首两位时列入当班复穿。

### 晚到拆解标签与按织台重校准

换梭后的拆解标签常晚一班才回来，因此复穿风险按织台重新校准：

- 只有回传到待处理样的拆解真值参与拟合；没拆的样片没有真值，不按正常样处理，也不会被静默置为 0。
- 每台用该台标签的抽检样（未参与拟合）比较新旧校准的概率误差（Brier）。误差下降才切换该台，标签不足或误差未下降的织台继续用旧版；结果在 `result.calibration` 中标注每台版本与原因。
- 重算期间旧返穿单照常签发。新结果保留已签样片的原风险与席位，再按新风险补空位；每台两席包含保留下来的席位。
- 重校准是独立的计算单，不改写旧单。切换或计算失败时保留旧单，重跑失败或结果被新的重算取代都不会重复占用席位；同一基础单已有重算在排队或计算中时，再次提交返回 `409`。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19525/healthz
```

API `http://127.0.0.1:19525`，OpenAPI 入口 `/docs`，数据库端口 `18025`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19525/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `织梭纹样_rethread-board_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 07:45 交班导入 织梭纹样_rethread-board_2026-11-29.csv 与历史拆解标签。
2. 08:00 批内核对训练、校准与留出来源。
3. 08:10 按 70% 概率线开始计算。
4. 08:12 对照仅主效应模型的留出表现。
5. 08:20 复核高张力窄开口与低风险对照样。
6. 08:30 签发返穿，织台按每台两席安排。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
