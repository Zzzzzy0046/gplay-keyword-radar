# Google Play Keyword Radar

面向出海 C 端产品经理的**零成本 Google Play 选品热词监控、跨国黑马追踪与可视化决策系统**。

无付费 API 依赖，纯 Python CLI + 本地 SQLite 时序快照 + 零依赖互动 HTML 决策看板，每日通过 GitHub Actions **3 分片并行**扫描 **6 大区 24 国**，自动更新在线看板并推送**钉钉金字塔晨报**。

## 覆盖市场（6 大区 · 24 国 · T1/T2/T3 eCPM 分层）

| 大区 (`--region`) | 国家与语言 | eCPM 梯队与定位 |
|---|---|---|
| **北美 (`na`)** | 美国 `us(en)` | T1 高 eCPM 深度扫描（含 `a-z` 轮转扩展） |
| **欧洲 (`eu`)** | 德国 `de(de)` · 法国 `fr(fr)` · 西班牙 `es(es)` · 波兰 `pl(pl)` | T1 高价值非英语区 + 中东欧放量引擎 |
| **东南亚 (`sea`)** | 印尼 `id(id)` · 越南 `vn(vi)` · 泰国 `th(th)` · 菲律宾 `ph(en)` · 马来西亚 `my(en)` · 新加坡 `sg(en)` | 低 CPI 广告变现放量池 + 泰/马/新变现梯度 |
| **拉美 (`latam`)** | 巴西 `br(pt)` · 墨西哥 `mx(es)` · 哥伦比亚 `co(es)` · 阿根廷 `ar(es)` · 智利 `cl(es)` · 秘鲁 `pe(es)` | 安卓绝对体量与广告/混合变现主战场 |
| **中东北非 (`mena`)** | 沙特 `sa(ar)` · 阿联酋 `ae(ar)` · 埃及 `eg(ar)` · 摩洛哥 `ma(ar)` · 土耳其 `tr(tr)` | 海湾高 ARPU/高 eCPM + 北非/土耳其增量市场 |
| **南亚 (`south_asia`)** | 印度 `in(en)` · 巴基斯坦 `pk(en)` | 超大安卓低 CPI 放量验证池 |

## 核心能力

1. **双源广度发现**
   - **Google Play 原生搜索联想词（`IJ4APc` RPC）**：覆盖 11 种本地化语言词库（`en/de/fr/es/pt/id/vi/th/pl/tr/ar`）+ 意图前缀，捕捉新冒头与顺位跃升词。
   - **Google Play 分类榜单黑马反推（`vyAe2` RPC）**：监控 5 大品类 Top Free 100 / Top Grossing 50，揪出低安装冲榜或飙升 ≥15 名的黑马 App，反哺联想词验证。
2. **D7 ROI 选品评分引擎（0-100 分）**
   - **热度异动分（40 分）**：同 `seed_query` 严格对比去伪 + 7 日滚动中位数跃升 + 词群去重聚类 + 黑马共现。
   - **竞争可切入度与变现适配（45 分）**：自动识别竞品发布时间、日均安装流速、免费提取的 **`containsAds` / `offersIAP` / 内购价位**，过滤低量僵尸词，标注版权/医疗/硬件伴侣/重订阅慢回本风险。
   - **Google Trends 交叉验证（15 分）**：近 30 天日级斜率加成，按市场隔离 429 降级。
   - **自动中文译意**：免费批量翻译缓存至 SQLite，报表与看板全部中文化展示。
3. **三层汇报体系（盯盘 → 晨会 → 立项）**
   - **钉钉 3 层金字塔晨报**：Top 3 D7 友好拆解词 + 六大区机会速览 + 跨国起量黑马 Top 5 + 一键直达在线可视化看板链接。
   - **零依赖互动 HTML 选品决策看板**（`data/reports/dashboard/index.html`）：支持大区/eCPM 梯队/国家/D7 友好/隐藏红线实时快筛、2D 机会象限气泡图、右侧竞品流速拆解，内置 **「📋 复制晨会 Top 5 摘要」**、**「📋 复制一页立项汇报卡」** 与 **「📥 导出筛选 CSV（Excel 直开）」**。
   - **Markdown 日报/周报/全球总览**与单关键词 CLI 实时验词卡片（`inspect`）。

## 快速使用

```bash
# 1. 安装（Python 3.10+）
pip install -e .

# 2. 检查 4 个公开数据源连通性
gplay-radar check-health

# 3. 扫描指定大区或国家（支持 na / eu / sea / latam / mena / south_asia）
gplay-radar run daily --region sea
gplay-radar run daily --market us,vn,th,br,ae

# 4. 合并多分片 SQLite 并发布总览 + 可视化看板 + 钉钉卡片
gplay-radar merge-db --target data/radar.db shard1.db shard2.db shard3.db
gplay-radar run publish --weekly

# 5. 单独重绘看板或实时深挖任意国家/语言关键词
gplay-radar run dashboard
gplay-radar inspect "coin identifier" --country us --lang en
gplay-radar inspect "quét pdf" --country vn --lang vi
gplay-radar inspect "สแกน pdf" --country th --lang th
```

## 每日自动更新 + 在线看板 + 钉钉推送（2 步开启）

仓库已内置 [.github/workflows/daily_radar.yml](.github/workflows/daily_radar.yml)，每天北京时间 **09:00**（`01:00 UTC`）自动启动 **3 个并行区域分片**（`na,eu` / `sea,south_asia` / `latam,mena`），约 15 分钟内完成全部 24 国采集、SQLite 合并、看板生成并回存至 `data` 分支：

1. **开启在线可视化决策看板（GitHub Pages，永久免费）**：
   - 进入仓库 `Settings → Pages`
   - `Build and deployment → Source` 选 **Deploy from a branch**
   - `Branch` 选 **`data`**、目录选 **`/ (root)`**，点击 Save
   - 之后每天早上自动更新，直接打开 `https://<你的GitHub用户名>.github.io/gplay-keyword-radar/` 即可看最新交互看板（无需下载文件）。
2. **开启每日钉钉晨报推送**：
   - 进入仓库 `Settings → Secrets and variables → Actions` 新增：
     - `DINGTALK_WEBHOOK_URL`：钉钉群自定义机器人 Webhook 地址
     - `DINGTALK_SECRET`：钉钉机器人加签密钥（`SEC...`）
   - 推送卡片会自动附带在线可视化看板链接；若使用自定义域名，可在 Repository Variables 中设置 `DASHBOARD_PUBLIC_URL`。
