# Google Play Keyword Radar — 系统设计文档

## 1. 背景与目标

本系统面向出海 C 端产品经理的**赛道选品与新热词发现**场景：
- **核心目标**：以零 API 订阅成本，持续监控 Google Play（首期聚焦 US / 英文，架构天然支持多国扩展）重点品类榜单与核心种子词，捕捉「**新起量 + 非品牌 + 竞争可切入**」的蓝海需求词。
- **运行形态**：无前端 Web 界面，纯 Python CLI 脚本定时运行，数据持久化至本地 SQLite 时序库，每日/每周产出可执行的 Markdown 简报，并支持可选钉钉自定义机器人 Webhook 推送。

## 2. 整体架构与模块边界

采用四段式漏斗流水线，每个模块职责单一、可独立单测：

```text
config.yaml -> [1. Discovery] -> SQLite -> [2. Filter & Diff] -> [3. Enrich] -> SQLite -> [4. Scoring] -> [5. Reporting]
```

| 模块 | 路径 | 职责 |
|---|---|---|
| 配置加载 | `src/gplay_radar/config.py` | 读取与校验 `config.yaml`，处理环境变量与代理继承 |
| 数据模型 | `src/gplay_radar/models.py` | 全链路强类型 Dataclass 定义 |
| 采集层 | `src/gplay_radar/collectors/` | 统一限频客户端 + `suggest` / `charts` / `serp` / `app_detail` / `trends` 五个独立适配器 |
| 存储层 | `src/gplay_radar/storage/` | SQLite 建表、当日幂等写入、7d/30d 历史窗口查询、App 详情 7 天本地缓存 |
| 分析与评分 | `src/gplay_radar/pipeline/` | 词形清洗、标题 n-gram 拆词、历史 Diff 与防抖、可切入度评分、自动品牌识别 |
| 简报与推送 | `src/gplay_radar/reporting/` | 日报/周报 Markdown 渲染、钉钉加签 Webhook 推送 |
| 命令行入口 | `src/gplay_radar/cli.py` | `run daily` / `run weekly` / `inspect <kw>` / `init-db` / `check-health` |

## 3. 公开数据源与抗限流降级

1. **Google Play 联想词（Suggest）**：调用 Google Play Web 原生 `batchexecute` RPC `IJ4APc`（`hl=en&gl=us`），采集核心种子词、按日轮转的 `a-z` 扩展以及榜单黑马 App 反推词根。
2. **Google Play 分类榜单（Charts）**：调用原生 `batchexecute` RPC `vyAe2`（精简请求体），每日拉取关注品类的 Top Free（前 100）和 Top Grossing（前 50），直接获取排名、包名、标题、安装量级与简介，识别**榜单黑马 App**（排名跃升 `>=15`、新进榜或安装量 `<=100 万` 却进前排的 App），并对其标题拆词反哺到 Suggest。
3. **搜索结果与竞品详情（SERP & Detail）**：在 Stage 2 先做**词群去重聚类**（合并高度重叠的近义/子串 n-gram，避免单一黑马占满大半席位），再对 Top 35（US）/ Top 15（其他 9 国）代表词执行搜索（自研多区 HTML 解析器，兼容 EU/DMA 布局）与详情补齐（`google_play_scraper.app`），免费一并提取精确安装数 `realInstalls`、首次发布时间 `released`、评分数、**含广告标记 `containsAds`、含内购标记 `offersIAP` 与内购价格区间 `inAppProductPrice`**；详情缓存在 `apps_cache` 7 天，读取时按 `ref_date` 动态重算 `age_days`，跨国复用英文元数据并自动兼容旧库迁移。
4. **Google Trends 交叉验证**：对 SERP 筛选后的 Top 非品牌词单条自归一化抓取近 30 天日级曲线，过滤 `hasData=false` 缺口与前期零值截断伪影，并内置**稀疏/单日毛刺保护**（至少 4 个活跃日、近 7 天至少 3 个活跃日才允许判定正向飙升，并对单日极端毛刺做缩尾处理）。设为**可降级加分项**：按市场重置 429 计数（仅连续 3 个市场均触发 429 时全局熔断），不阻塞出报。

**稳定性保障**：
- 按域名独立节流与线程安全随机抖动（Google Play `0.35s–0.85s`，Google Trends 独立 `1.0s–2.0s`）、429/5xx 指数退避重试、每日请求预算上限（默认 3000 次，预算耗尽时整层干净退出）。
- SQLite 主键包含 `(run_date, country, lang, ...)`，支持同日重跑幂等跳过已抓条目；`init_db` 自动执行增量字段迁移。

## 4. SQLite Schema 与选品机会评分模型

### 4.1 核心数据表
- `runs`：运行记录、状态、请求消耗、降级源列表。
- `suggest_snapshots`：每日每种子词的联想结果与顺位。
- `chart_snapshots`：每日每品类每榜单的 App 排名、安装量级与标题。
- `apps_cache`：App 详情元数据缓存（7 天 TTL，含 `contains_ads` / `offers_iap` / `iap_price_range` / `is_free` / `reviews_count`）。
- `serp_snapshots`：每日候选词的 SERP Top 10 结果。
- `trends_snapshots`：每日候选词的 Google Trends 7d/30d 斜率、状态（`ok`/`sparse`/`empty`/`unavailable`）与原始序列。
- `keyword_scores`：每日最终评分、分项得分、品牌标记、词群变体、变现适配、风险提示与 Top 竞品摘要。

### 4.2 机会评分模型（0–100 分）
- **热度异动分 `momentum_score`（0–40 分）**：
  - 有历史基线时（`diff` 模式）：**严格按同 `seed_query` 历史口径比对**，仅对「过去 7 天查过的同词根下首次冒头」的词标记为 `真·联想新冒头`（`is_new_in_suggest`）；每日轮转 `a-z` 或动态注入黑马新词根带来的首见词归类为 `新探索词`（`is_exploratory_new`），不再虚标新冒头；同时结合同词根顺位跃升、多词根共现、关联榜单黑马与词群覆盖度计分。
  - 冷启动首日（`baseline` 模式）：明确标记为「基线扫描」，依据联想前排占位、多种子共现与榜单低装高排黑马信号排序，不虚报涨幅。
- **竞争可切入度与商业化适配分 `entry_score`（0–45 分）**：
  - **有效新包占比与增速爆发**：SERP Top 10 中新发布（`<365 天` / `<180 天`）且非僵尸包（安装 `>=1万` 或日均增速 `>=100/天`）的占比，以及高增速起量新包（`>=300/天`）加成；
  - **有效中小包占比**：Top 10 / Top 5 中 `<100 万` 且非僵尸包占比；
  - **非巨头垄断空间**：Top 5 中 `>=5000 万` 巨头越少分越高；
  - **ASO 供给缺口**：Top 10 标题未精确覆盖该词的比例；
  - **D7 ROI 变现结构适配**：统计竞品 `containsAds` / `offersIAP` 比例，区分「纯广告主导」「Ads+IAP 混合」「重订阅/IAP」「无明显变现（公用/硬件）」并做轻量加减权；
  - **需求底线保护**：若 Top 5 最大安装 `<5 万` 且无榜单黑马且 Trends 稀疏/为空，折半降权并打上 `低量疑似死词` 标签。
- **外部趋势加成 `trends_score`（0–15 分）**：
  - 近 7 天（缩尾防单日毛刺）对比前 21 天活跃段均值的涨幅斜率；`sparse`/`empty` 给 4 分，429 降级给中性基准分 5 分并在报告标注。
- **自动品牌词识别与商业风险标签**：
  - 结合静态大厂黑名单 + **全泛需求词防误杀保护** + **SERP Top 3 无空格/前后缀/开发商匹配** + **榜单来源造词核验**，自动分流真品牌词并保留泛需求词；
  - 同步输出非阻断式商业风险标签（版权/侵权高封号风险、医疗健康合规敏感、硬件伴侣依赖、纯订阅回本偏慢、低量疑似死词），多国总览与钉钉卡片按 **eCPM 价值梯队（T1 / T2 / T3）** 分层展示。
