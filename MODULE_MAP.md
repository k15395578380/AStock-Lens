# AStock Lens 模块索引表（MODULE_MAP）

> 后期修改任意局部功能时，直接按此表打开对应 1~2 个文件即可，无需全局扫描整个项目。

## 0. 项目硬性开发规则
- 规则文件：[PROJECT_RULES.md](./PROJECT_RULES.md)（数据源专一自洽、遇故障先上报、禁止死板代码锁死新闻、模块化拆分）

## 1. 盘后复盘与写作（Review）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 事实门与输出前数字出处核验 | — | `backend/app/services/fact_gate.py`、`fact_guard.py` |
| 页面总容器（日期切换/刷新/布局） | `frontend/src/pages/ReviewPage.tsx` | `backend/app/services/review_service.py` |
| 六大核心指数 + 点击展开分时图 + 两市量能 | `frontend/src/pages/review/ReviewIndexPanel.tsx` | `backend/app/services/intraday_mini_chart_service.py` |
| 领涨主线 + 近5日持续性热力 + 展开成分股 | `frontend/src/pages/review/ReviewIndustryPanel.tsx` | `backend/app/services/ths_industry_service.py`、`review_service.py` |
| 涨停阶梯（板块/原因/悬停分时） | `frontend/src/pages/review/ReviewLadderPanel.tsx` | `backend/app/services/review_service.py` |
| 对客长图汇报卡（3 模板切换） + 前序路标验真 + 因果归因 | `frontend/src/pages/review/ReviewClientCard.tsx` | `backend/app/services/review_catalyst_service.py`、`scenario_tracker_service.py` |
| AI 多场景流式对客写作 + 满意范文库 | `frontend/src/pages/review/ReviewAiWriter.tsx`、`components/StyleSampleActions.tsx` | `backend/app/services/client_writer_service.py`、`style_memory_service.py` |
| 周度复盘汇总 + 下周重磅财经日历 | `frontend/src/pages/review/ReviewWeeklyPanel.tsx` | `backend/app/services/weekly_review_service.py` |
| 宽基 ETF 资金观察（含沪深核心实时矩阵） | `frontend/src/components/EtfFlowPanel.tsx` | `backend/app/services/etf_flow_service.py` |
| 多源催化资讯池 | `frontend/src/pages/review/ReviewNewsPool.tsx` | `backend/app/services/news_service.py` |

## 1.5 周期战略研报（见微 2.0：周报 / 月报 / 年报 · 读写分离 + 版本化快照 + 两阶段推理 + 研报投喂 + 三轨对客交付）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 周期战略研报主页面（周/月/年切换、主笔定调与外部素材箱、后台异步刷新 `/refresh`、SSE 两阶段流式 AI `/ai/stream`） | `frontend/src/pages/PeriodicReportPage.tsx`、`frontend/src/pages/periodic/PeriodicMaterialBox.tsx` | `backend/app/services/periodic_report_service.py`、`backend/app/services/periodic_materials_service.py`、`backend/app/main.py` |
| 批量 SQL 单遍聚合 + 历史 `as_of` 隔离 + 宏观滞后检测 + 90 行业五档覆盖率分级 + 逻辑库跟踪主线 | `frontend/src/pages/periodic/PeriodicMetricsPanel.tsx` | `backend/app/services/periodic_data_ledger.py`、`backend/app/market_store.py` |
| 三轨对客发布台（微信破冰短文 1v1/群发 + 手机轻简报 PNG + 私行杂志版 A4 PDF 与独立数据附录 + VIP 专页） | `frontend/src/pages/periodic/PeriodicFiveLensCard.tsx`、`PeriodicWechatOutreachBox.tsx`、`periodicPdfBuilder.ts` | `backend/app/services/pdf_export_service.py`、`backend/app/db.py`（`PeriodicFactSnapshot`） |

## 2. 盘中看盘驾驶舱（Intraday，已完成拆分至 `frontend/src/pages/intraday/`）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 盘中主页面（顶部控制/快照/AI简评触发） | `frontend/src/pages/IntradayCockpitPage.tsx` | `backend/app/services/intraday_cockpit_service.py` |
| 09:25 竞价定调速报 + 宽基 ETF 分时脉冲雷达 | `frontend/src/pages/intraday/IntradayAuctionAndEtfRadar.tsx` | `backend/app/services/intraday_p2_enhancements.py` |
| 核心指数点击分时 + 权重股拉升/拖累拆解 | `frontend/src/pages/intraday/IntradayIndexDrivers.tsx` | `backend/app/services/intraday_cockpit_service.py`、`intraday_mini_chart_service.py` |
| 大盘晴雨表 · 情绪看板（短线情绪） · 资金 · 行业看板 | `frontend/src/pages/intraday/IntradayFourPanels.tsx` | `backend/app/services/intraday_cockpit_service.py` |
| 宽基分时叠加（拐点圆点悬停）+ 20cm涨跌分布 | `frontend/src/pages/intraday/IntradayChartsPanel.tsx` | `backend/app/services/intraday_markers_service.py` |
| 多平台热股（状态透明+长缓存）+ 三大重点板块 | `frontend/src/pages/intraday/IntradayHotAndQuadrants.tsx` | `backend/app/services/hot_aggregator_service.py` |
| 《盘中快报》对客长卡（3 模板切换） + 历史快照对比 | `frontend/src/pages/intraday/IntradayFlashCard.tsx` | `backend/app/services/intraday_snapshot_service.py`、`intraday_brief_curator.py` |
| 个股/指数悬浮分时组件（全局复用） | `frontend/src/components/StockHoverMiniChart.tsx` | `backend/app/services/intraday_mini_chart_service.py` |

## 3. 盘前速递（Morning，已完成拆分至 `frontend/src/pages/morning/`）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 盘前主页面（栏目配置/定时邮件/布局） | `frontend/src/pages/MorningBriefPage.tsx` | `backend/app/services/morning_brief_service.py` |
| 隔夜全球指数分时与跨市场锚 | `frontend/src/pages/morning/MorningOverseasPanel.tsx` | `backend/app/services/morning_brief_service.py` |
| 30条可滚动资讯池 + 联网搜 + 长文纪要脱水 | `frontend/src/pages/morning/MorningNewsPool.tsx` | `backend/app/services/morning_news_curator.py`、`morning_news_search_service.py`、`morning_brief_service.py` |
| 对客图文晨报长卡（3 模板切换 · 含前日路标验真） + 范文收藏 | `frontend/src/pages/morning/MorningClientCard.tsx` | `backend/app/services/morning_brief_service.py`、`scenario_tracker_service.py` |
| 共享 SVG 分时迷你图与重点文本高亮 | `frontend/src/pages/morning/MorningShared.tsx` | — |

## 4. 行业与主题透视镜（Sector Lens，已拆分至 `frontend/src/pages/sector/`）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 透视镜主页面（多篮子 PK / 单行业深潜切换） | `frontend/src/pages/SectorLensPage.tsx` | `backend/app/services/sector_lens_service.py` |
| 走势剪刀差双联图 + 基本面中位数矩阵 + 成分股明细 | `frontend/src/pages/sector/SectorChartsAndFundamentals.tsx` | `backend/app/services/sector_lens_service.py`、`sector_lens_data.py` |
| 对客长图工作台（研报白 / 私行黑金 / 微信速览 3 模板 + 事件因果归因） | `frontend/src/pages/sector/SectorClientCard.tsx` | `backend/app/services/sector_lens_service.py`、`sector_lens_ai_service.py` |
| 自定义主题篮子管理与拼音搜股弹窗 | `frontend/src/pages/sector/SectorBasketEditorModal.tsx` | `backend/app/services/sector_lens_data.py`、`market_store.py` |

## 4.5 跨市场个股与基本面四层说服力透视（Stock Research · P2 升级）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| A+H 跨市场个股研究主页面与同赛道 PK | `frontend/src/pages/StockResearchPage.tsx` | `backend/app/services/stock_research_service.py`、`stock_research_analytics.py` |
| 单票一页纸深度体检卡（生意画布/宏观映射/三表FCF排雷/3×3矩阵/大白话建议） | `frontend/src/pages/stock/SingleStockTearSheetCard.tsx` | `backend/app/services/stock_deep_fundamentals.py`、`backend/app/market_store.py` |

## 5. 每周打新雷达（IPO Radar，A股/北交所 + 可转债 + 港股）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 打新雷达主页面（本周/下周切换、温度计、三赛道明细、自动推送开关） | `frontend/src/pages/IpoRadarPage.tsx` | `backend/app/services/ipo_radar_service.py`、`scheduler.py` |
| 三模板对客打新长卡（研报白 / 私行黑金 / 微信速览 · PNG 导出） | `frontend/src/pages/ipo/IpoWeeklyClientCard.tsx` | `backend/app/services/ipo_radar_service.py` |
| 盘前速递（08:25）当日申购/缴款静默提醒联动 | `frontend/src/pages/morning/MorningClientCard.tsx` | `backend/app/services/morning_brief_service.py`、`ipo_radar_service.py` |

## 6. 系统设置与公共底座
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| AI 模型、预算、Cookie 与系统状态 | `frontend/src/pages/SettingsPage.tsx` | `backend/app/services/llm.py`、`scheduler.py` |
| 全站运行时数据质检哨兵（晨报/盘中/复盘） | `frontend/src/components/WatchdogBanner.tsx` | `backend/app/services/data_watchdog.py` |
| 页面级错误隔离（防单页异常/ChunkLoadError 导致全站白屏）与标签保活 | `frontend/src/components/PageErrorBoundary.tsx`、`frontend/src/App.tsx` | — |
| 对客高清长图导出、3 套视觉模板主题底座与合规敏感词自检 | `frontend/src/utils/cardExport.ts`、`frontend/src/components/ClientCardTheme.tsx` | — |
| 后端路由总入口 | — | `backend/app/main.py` |
| 数据源节流与健康监控适配层 | — | `backend/app/datasource/akshare_source.py` |

## 7. 知行合一 · 公开模拟盘
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 模拟盘看板（净值 vs 沪深300曲线、T+1撮合下单、交割理由留痕、对客长卡） | `frontend/src/pages/SimPortfolioPage.tsx` | `backend/app/services/sim_portfolio_service.py`、`backend/app/db.py` |

## 8. 投研硬核增强引擎（统一事实总线 · 龙虎榜 / 硬防线 / 传导图谱 / 四维作战日历）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 盘后龙虎榜主力席位画像与同花顺行业上卷（SQLite WAL 永久冻结） | `frontend/src/pages/ReviewPage.tsx` | `backend/app/services/lhb_service.py`、`market_store.py`、`scheduler.py` |
| 次日硬防线（MA5/MA20/10日箱体/ATR14/量能分位）与次日确定性数字验真 | `frontend/src/pages/ReviewPage.tsx` | `backend/app/services/hard_defense_service.py`、`scenario_tracker_service.py` |
| 盘面四级因果传导图谱 + 连续化宏观传导评分矩阵 | `frontend/src/pages/ReviewPage.tsx`、`PeriodicReportPage.tsx` | `backend/app/services/market_transmission_service.py`、`periodic_data_ledger.py` |
| 四维合一《下周作战日历》（宏观 + A股制度窗口 + 打新抽血 + 自选提醒） | `frontend/src/pages/review/ReviewWeeklyPanel.tsx`、`PeriodicReportPage.tsx` | `backend/app/services/unified_calendar_service.py`、`weekly_review_service.py` |

## 性能与数据完整性
- 旧市场库升级由 `backend/app/market_migration.py` 分批补缺。只读 DuckDB，SQLite 同主键已有值优先，核验成功才写入 `duckdb_verified_v2`。该标记只证明升级时的主键覆盖。
- 复盘、行业与资讯流的标题相似度索引位于 `backend/app/services/news_similarity.py`，行业阈值 0.50，复盘和资讯流 0.55。
- `backend/app/services/scheduler.py` 记录有新增或失败的轮询起止时间。无新增的正常轮询沿用原策略，不写任务表。
- `backend/app/services/llm.py` 和 `backend/app/db.py` 在 ai_usage 中按通道记录输入摘要、总耗时（含重试等待）、流式首段正文耗时和外层尝试次数。旧记录为空。摘要仅供重复度统计，不能作为模型结果缓存键。
- 不可变每日成品与读写分离（Phase 1）：`review_service.py` 对休市日/历史日复盘启用 `_artifact_version=2` 物化成品 + 进程内 LRU（`ETag`/`304`），`review_extras_service.py` 支持 `persist=False` 杜绝 GET 写库；`morning_brief_service.py` 在非盘前窗口（交易日 07:00-09:40 外）启用签名校验冻结快照；`sim_portfolio_service.py` 在休市只读路径复用缓存并跳过冗余净值写库。
- LLM 原子引擎与慢读缓存（Phase 2）：`llm.py` 新增配置/月度花费热路径内存短缓存、确定性 `chat_json` 本地 Prompt 缓存（`llm:resp_v1:`）、并发 Single-Flight 去重、`finish_reason=length` 自动扩容自愈，并在 `get_usage_summary().prompt_cache` 暴露节省统计；`periodic_report_service.py`、`periodic_data_ledger.py` 与 `sector_lens_data.py` 新增读穿缓存、写入失效与 `ETag`/`304` 协商。
- 盘后流水线非阻塞超时与存储瘦身（Phase 3）：`periodic_data_ledger.py`（`sync_macro_and_erp_ledger`）、`scheduler.py`（`sync_after_market_job` + 分步耗时观测）与 `review_extras_service.py`（ETF/硬防线/龙虎榜并发化）全面采用全局 deadline + `shutdown(wait=False, cancel_futures=True)` 根除单接口挂起拖死主流程；`market_store.py` 暴露 `legacy_duckdb_mb`/`legacy_duckdb_verified` 并提供 `cleanup_verified_legacy_duckdb()`（仅在 `_store_meta` 确认 `duckdb_verified_v2='1'` 时安全清理），已接入 `POST /api/system/cache/clear`。
- 周期研报 V2 架构升级（5 阶段闭环）：`GET /api/periodic-reports` 严格 0 外网 / 0 写库并支持前置轻量 ETag/304；`market_store.get_daily_bars_batch` 单次 SQL 保留昨收基准口径；`PeriodicFactSnapshot`（`app.db`）实现版本化封账且永不覆盖 `custom`/`published` 手工定稿；`scheduler.py` 盘后自动预计算并兼容节假日提前收官周；AI 采用极简事实包 + `TitleIndex` 新闻语义去重 + 指纹缓存 + `POST /api/periodic-reports/ai/stream` SSE 流式与后置核验；`pdf_export_service.py` 实现内容寻址磁盘 LRU 缓存、原子写盘、并发 Single-Flight 去重与 VIP 短 TTL；`market_calendar.py` 增加内存 `frozenset` 缓存与离线兜底退避。
- 周期研报 V2 验收与基准命令：`ASTOCK_DATA_DIR="$(mktemp -d)" PYTHONPATH=backend .venv/bin/python backend/tests/test_periodic_v2.py` 与 `.venv/bin/python backend/tests/bench_periodic_v2.py`。
- 隔离回归命令为 `ASTOCK_DATA_DIR="$(mktemp -d)" PYTHONPATH=backend .venv/bin/python -m unittest backend/tests/test_phase3_sync_and_storage.py backend/tests/test_phase2_llm_and_reads.py backend/tests/test_phase1_immutable_reads.py backend/tests/test_catalyst_and_brief_cache.py backend/tests/test_performance_foundation.py backend/tests/test_shared_reads.py -v`。

## 行情并发读取与批量个股研究
- `backend/app/datasource/inflight.py` 只合并相同实例、接口、规范化参数的在途读取。腾讯行情保留股票顺序，同花顺摘要和 EPS 独立。异常同时传给等待者，成功或失败都不缓存结果。
- `backend/app/services/stock_research_service.py` 每批最多 8 个研究线程，共享按 A 股数量分配的 F10 线程池，最多 32 个数据源线程。不同批次独立，沿用原域名限速。
- `backend/app/services/stock_deep_fundamentals.py` 复用同一次研究取得的 EPS 原表。基本面台账比对摘要报告期、金融行业标志，源异常的结果不覆盖台账。三表跨表指标使用相同报告期，同比按上年同期查找。
- 离线基准命令为 `ASTOCK_DATA_DIR="$(mktemp -d)" PYTHONPATH=backend .venv/bin/python backend/tests/bench_research_pool.py --throttle`，去掉 `--throttle` 可对照不启用域名限速的结果。两组都使用本地替身和相同解析函数。
- 回归命令为 `ASTOCK_DATA_DIR="$(mktemp -d)" PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -p test_shared_reads.py`。

### 见微周期研究（schema_version 3）

- 研究切片、证据、样本覆盖和市场广度验证由 `backend/app/services/jianwei.py` 负责。无模型正文见同目录 `jianwei_narrative.py`，AI、SSE、快照及定稿仍由 `periodic_report_service.py` 调度。
- `research_observations.py` 负责财务、估值、派息观察及旧版 F10 的局部读取。写入沿用 `market_store.py` 的 fundamental_ledger，不改变表结构。
- `frontend/src/pages/periodic/JianweiIssue.tsx` 与 `jianwei.css` 负责三种阅读版、证据展开、复制及打印。原编辑台、VIP 和完整版 PDF 继续独立保留。
- [复测、数据源与回退说明](JIANWEI.md)。离线脚本位于 `backend/tools`，测试见 `backend/tests/test_jianwei.py` 和 `frontend/tests/jianwei.cjs`。

- `backend/app/services/research_metrics.py` — 可选 HTTP 连接池和周期生成服务进程统计，由 http_pool、periodic_report_service 与系统状态接口复用。测试见 `backend/tests/test_research_metrics.py`。
