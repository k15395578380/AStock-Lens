# AStock Lens 模块索引表（MODULE_MAP）

> 后期修改任意局部功能时，直接按此表打开对应 1~2 个文件即可，无需全局扫描整个项目。

## 0. 项目硬性开发规则
- 规则文件：[PROJECT_RULES.md](./PROJECT_RULES.md)（数据源专一自洽、遇故障先上报、禁止死板代码锁死新闻、模块化拆分）

## 1. 盘后复盘与写作（Review）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 页面总容器（日期切换/刷新/布局） | `frontend/src/pages/ReviewPage.tsx` | `backend/app/services/review_service.py` |
| 六大核心指数 + 点击展开分时图 + 两市量能 | `frontend/src/pages/review/ReviewIndexPanel.tsx` | `backend/app/services/intraday_mini_chart_service.py` |
| 领涨主线 + 领涨行业展开成分股 | `frontend/src/pages/review/ReviewIndustryPanel.tsx` | `backend/app/services/ths_industry_service.py`、`review_service.py` |
| 涨停阶梯（板块/原因/悬停分时） | `frontend/src/pages/review/ReviewLadderPanel.tsx` | `backend/app/services/review_service.py` |
| 对客长图汇报卡 + 今日盘面因果归因 | `frontend/src/pages/review/ReviewClientCard.tsx` | `backend/app/services/review_catalyst_service.py` |
| AI 多场景对客写作（盘后/晚报/午报/早报/盘前） | `frontend/src/pages/review/ReviewAiWriter.tsx` | `backend/app/services/client_writer_service.py` |
| 宽基 ETF 资金观察 | `frontend/src/components/EtfFlowPanel.tsx` | `backend/app/services/etf_flow_service.py` |
| 多源催化资讯池 | `frontend/src/pages/review/ReviewNewsPool.tsx` | `backend/app/services/news_service.py` |

## 2. 盘中看盘驾驶舱（Intraday，已完成拆分至 `frontend/src/pages/intraday/`）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 盘中主页面（顶部控制/快照/AI简评触发） | `frontend/src/pages/IntradayCockpitPage.tsx` | `backend/app/services/intraday_cockpit_service.py` |
| 核心指数点击分时 + 权重股拉升/拖累拆解 | `frontend/src/pages/intraday/IntradayIndexDrivers.tsx` | `backend/app/services/intraday_cockpit_service.py`、`intraday_mini_chart_service.py` |
| 大盘晴雨表 · 情绪看板（短线情绪） · 资金 · 行业看板 | `frontend/src/pages/intraday/IntradayFourPanels.tsx` | `backend/app/services/intraday_cockpit_service.py` |
| 宽基分时叠加（拐点圆点悬停）+ 20cm涨跌分布 | `frontend/src/pages/intraday/IntradayChartsPanel.tsx` | `backend/app/services/intraday_markers_service.py` |
| 多平台热股（状态透明+长缓存）+ 三大重点板块 | `frontend/src/pages/intraday/IntradayHotAndQuadrants.tsx` | `backend/app/services/hot_aggregator_service.py` |
| 《盘中快报》对客长卡 + 历史快照对比 | `frontend/src/pages/intraday/IntradayFlashCard.tsx` | `backend/app/services/intraday_snapshot_service.py`、`intraday_brief_curator.py` |
| 个股/指数悬浮分时组件（全局复用） | `frontend/src/components/StockHoverMiniChart.tsx` | `backend/app/services/intraday_mini_chart_service.py` |

## 3. 盘前速递（Morning，已完成拆分至 `frontend/src/pages/morning/`）
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| 盘前主页面（栏目配置/定时邮件/布局） | `frontend/src/pages/MorningBriefPage.tsx` | `backend/app/services/morning_brief_service.py` |
| 隔夜全球指数分时与跨市场锚 | `frontend/src/pages/morning/MorningOverseasPanel.tsx` | `backend/app/services/morning_brief_service.py` |
| 30条可滚动资讯池 + 关键词实时联网搜与AI润色 | `frontend/src/pages/morning/MorningNewsPool.tsx` | `backend/app/services/morning_news_curator.py`、`morning_news_search_service.py`、`news_sources_adapter.py` |
| 对客图文晨报长卡 + 微信文字版 + 分层1对1话术 | `frontend/src/pages/morning/MorningClientCard.tsx` | `backend/app/services/morning_brief_service.py` |
| 共享 SVG 分时迷你图与重点文本高亮 | `frontend/src/pages/morning/MorningShared.tsx` | — |

## 4. 系统设置与公共底座
| 功能块 | 前端文件 | 后端文件 |
| --- | --- | --- |
| AI 模型、预算与系统状态 | `frontend/src/pages/SettingsPage.tsx` | `backend/app/services/llm.py`、`data_watchdog.py` |
| 后端路由总入口 | — | `backend/app/main.py` |
| 数据源基础适配层 | — | `backend/app/datasource/akshare_source.py` |
