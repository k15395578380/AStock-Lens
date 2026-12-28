import React, { Suspense, lazy, useEffect, useState } from 'react';
import { Button, ConfigProvider, Input, Layout, Menu, Modal, Segmented, Space, Spin, Tag, Typography, message } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {
  AimOutlined,
  CalendarOutlined,
  CompassOutlined,
  DashboardOutlined,
  EyeOutlined,
  FireOutlined,
  FontSizeOutlined,
  FundProjectionScreenOutlined,
  LineChartOutlined,
  LockOutlined,
  LogoutOutlined,
  RadarChartOutlined,
  SettingOutlined,
  SoundOutlined,
} from '@ant-design/icons';
import { BrowserRouter, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from './api';
import { DailyOpsBar } from './components/DailyOpsBar';
import { PageErrorBoundary } from './components/PageErrorBoundary';
import { AccessModeProvider, useAccessMode } from './utils/accessMode';
import { getRecommendedDailyPath } from './utils/dailyOpsStore';

type PageLoader = () => Promise<{ default: React.ComponentType<any> }>;

function withChunkRetry(loader: PageLoader, delays = [350, 900]): PageLoader {
  return async () => {
    let lastErr: any;
    for (let i = 0; i <= delays.length; i += 1) {
      try {
        return await loader();
      } catch (err) {
        lastErr = err;
        if (i < delays.length) {
          await new Promise((r) => window.setTimeout(r, delays[i]));
        }
      }
    }
    throw lastErr;
  };
}

const PAGE_LOADERS: Record<string, PageLoader> = {
  '/client-watch': () => import('./pages/ClientWatchPage').then((m) => ({ default: m.ClientWatchPage })),
  '/morning-brief': () => import('./pages/MorningBriefPage').then((m) => ({ default: m.MorningBriefPage })),
  '/intraday-cockpit': () => import('./pages/IntradayCockpitPage').then((m) => ({ default: m.IntradayCockpitPage })),
  '/review': () => import('./pages/ReviewPage').then((m) => ({ default: m.ReviewPage })),
  '/ipo-radar': () => import('./pages/IpoRadarPage').then((m) => ({ default: m.IpoRadarPage })),
  '/etf-heat': () => import('./pages/EtfHeatPage').then((m) => ({ default: m.EtfHeatPage })),
  '/periodic-reports': () => import('./pages/PeriodicReportPage').then((m) => ({ default: m.PeriodicReportPage })),
  '/sim-portfolio': () => import('./pages/SimPortfolioPage').then((m) => ({ default: m.SimPortfolioPage })),
  '/sector-lens': () => import('./pages/SectorLensPage').then((m) => ({ default: m.SectorLensPage })),
  '/stock-research': () => import('./pages/StockResearchPage').then((m) => ({ default: m.StockResearchPage })),
  '/settings': () => import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage })),
};

function createLazyPage(path: string): React.LazyExoticComponent<React.ComponentType<any>> {
  const loader = PAGE_LOADERS[path];
  return lazy(withChunkRetry(loader));
}

const PAGE_COMPONENTS: Record<string, React.LazyExoticComponent<React.ComponentType<any>>> = Object.fromEntries(
  Object.keys(PAGE_LOADERS).map((p) => [p, createLazyPage(p)])
);

const PREFETCH_MAP: Record<string, () => Promise<any>> = Object.fromEntries(
  Object.entries(PAGE_LOADERS).map(([p, loader]) => [p, () => loader().catch(() => {})])
);

interface WorkbenchTab {
  path: string;
  label: string;
  icon: React.ReactNode;
  title: string;
  subtitle: string;
}

interface WorkbenchGroup {
  key: 'daily' | 'research' | 'ops';
  label: string;
  icon: React.ReactNode;
  defaultPath: string;
  tabs: WorkbenchTab[];
}

// 主理人工作台（极简聚焦版）：盘前/盘中/盘后出稿 + 打新雷达 + 个股/行业透视 + 系统设置（已隐藏低频周期研报与模拟盘）
const ADVISOR_WORKBENCHES: WorkbenchGroup[] = [
  {
    key: 'daily',
    label: '每日对客台',
    icon: <DashboardOutlined />,
    defaultPath: '/morning-brief',
    tabs: [
      {
        path: '/morning-brief',
        label: '盘前速递',
        icon: <SoundOutlined />,
        title: '盘前对客速递',
        subtitle: '隔夜外盘 · 精选催化 · 质检门控与对客晨报',
      },
      {
        path: '/intraday-cockpit',
        label: '盘中看盘',
        icon: <AimOutlined />,
        title: '盘中看盘驾驶舱',
        subtitle: 'SSE 实时推送 · 五维情绪 · 盘中快评',
      },
      {
        path: '/review',
        label: '盘后复盘',
        icon: <DashboardOutlined />,
        title: '盘后大盘复盘与胜率台账',
        subtitle: '量能情绪 · 梯队催化 · 宽基ETF · 5年同温层真实胜率',
      },
      {
        path: '/ipo-radar',
        label: '打新雷达',
        icon: <CalendarOutlined />,
        title: '每周打新雷达',
        subtitle: 'A股/北交所 · 可转债 · 排雷算账与对客转化引擎',
      },
      {
        path: '/etf-heat',
        label: 'ETF热度',
        icon: <FireOutlined />,
        title: 'ETF 资产热度表',
        subtitle: '8大类资金温度 · 21只头部ETF · 扣费历史轮动测算与防凑巧体检',
      },
    ],
  },
  {
    key: 'research',
    label: '按需投研台',
    icon: <FundProjectionScreenOutlined />,
    defaultPath: '/stock-research',
    tabs: [
      {
        path: '/stock-research',
        label: '个股估值',
        icon: <RadarChartOutlined />,
        title: '跨市场个股与估值透视',
        subtitle: 'A+H 名单解析 · 分行业估值范式 · 历史分位与白盒证据链',
      },
      {
        path: '/sector-lens',
        label: '行业透视',
        icon: <FundProjectionScreenOutlined />,
        title: '行业与主题透视镜',
        subtitle: '多篮子 PK · 单行业深潜 · 多模板长图',
      },
    ],
  },
  {
    key: 'ops',
    label: '系统设置',
    icon: <SettingOutlined />,
    defaultPath: '/settings',
    tabs: [
      {
        path: '/settings',
        label: '系统设置',
        icon: <SettingOutlined />,
        title: '系统设置与监控',
        subtitle: '多模型路由 · 代理分流 · 费用审计',
      },
    ],
  },
];

// 客户看盘端（极简聚焦版）：看盘大厅 + 盘口/复盘 + 打新测算 + 个股/行业透视（已隐藏模拟盘）
const CLIENT_WORKBENCHES: WorkbenchGroup[] = [
  {
    key: 'daily',
    label: '私享看盘',
    icon: <AimOutlined />,
    defaultPath: '/client-watch',
    tabs: [
      {
        path: '/client-watch',
        label: '看盘大厅',
        icon: <DashboardOutlined />,
        title: '私享实时看盘大厅',
        subtitle: '核心指数温度 · 自选持仓盯盘与本地隐私盈亏 · 行业热力与7×24电报',
      },
      {
        path: '/intraday-cockpit',
        label: '深度盘口',
        icon: <AimOutlined />,
        title: '盘中分时与五维情绪',
        subtitle: 'SSE 实时分时 · 五维情绪指标 · 盘中量能节奏',
      },
      {
        path: '/review',
        label: '盘后复盘',
        icon: <CompassOutlined />,
        title: '盘后大盘复盘',
        subtitle: '量能情绪 · 涨跌梯队 · 宽基ETF资金观察',
      },
      {
        path: '/ipo-radar',
        label: '打新测算',
        icon: <CalendarOutlined />,
        title: '每周打新与北交测算',
        subtitle: 'A股/北交所 · 可转债排期 · 冻资效率计算器',
      },
      {
        path: '/etf-heat',
        label: 'ETF热度',
        icon: <FireOutlined />,
        title: 'ETF 资产热度表',
        subtitle: '8大类资金温度 · 21只头部ETF · 扣费历史轮动测算与防凑巧体检',
      },
    ],
  },
  {
    key: 'research',
    label: '自助投研',
    icon: <FundProjectionScreenOutlined />,
    defaultPath: '/stock-research',
    tabs: [
      {
        path: '/stock-research',
        label: '个股估值',
        icon: <RadarChartOutlined />,
        title: 'A+H 个股估值透视',
        subtitle: '分行业估值范式 · 历史分位 · 白盒财务体检',
      },
      {
        path: '/sector-lens',
        label: '行业透视',
        icon: <FundProjectionScreenOutlined />,
        title: '行业与主题透视镜',
        subtitle: '多篮子横向对比 · 单行业资金与估值深潜',
      },
    ],
  },
];

const { Header, Sider, Content, Footer } = Layout;
const { Text } = Typography;

const MainShell: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const {
    deployMode,
    serverRole,
    isClientView,
    canSwitchPreview,
    setPreviewClient,
    loginAdvisor,
    logoutAdvisor,
  } = useAccessMode();

  const [collapsed, setCollapsed] = useState(false);
  const [largeFont, setLargeFont] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false;
    return window.localStorage.getItem('astock_large_font_v1') === '1';
  });
  const [health, setHealth] = useState<any>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const [loginToken, setLoginToken] = useState('');
  const [loginBusy, setLoginBusy] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackText, setFeedbackText] = useState('');
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [feedbackListOpen, setFeedbackListOpen] = useState(false);
  const [feedbackItems, setFeedbackItems] = useState<any[]>([]);

  const submitFeedback = async () => {
    const text = feedbackText.trim();
    if (!text) {
      message.warning('请先填写体验建议');
      return;
    }
    setFeedbackBusy(true);
    try {
      const res: any = await apiFetch('/api/client/feedback', {
        method: 'POST',
        body: JSON.stringify({ text, page: location.pathname }),
      });
      if (!res?.ok) throw new Error('提交失败');
      message.success('感谢建议，主理人会尽快查看');
      setFeedbackText('');
      setFeedbackOpen(false);
    } catch {
      message.error('提交失败，请稍后再试');
    } finally {
      setFeedbackBusy(false);
    }
  };

  const loadFeedback = async () => {
    try {
      const res: any = await apiFetch('/api/advisor/feedback');
      setFeedbackItems(Array.isArray(res?.items) ? res.items : []);
    } catch {
      setFeedbackItems([]);
    }
  };

  const toggleLargeFont = () => {
    setLargeFont((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('astock_large_font_v1', next ? '1' : '0');
      } catch {
        // ignore
      }
      message.success(next ? '已开启大字护眼模式' : '已切回标准字号');
      return next;
    });
  };

  const workbenches = isClientView ? CLIENT_WORKBENCHES : ADVISOR_WORKBENCHES;
  const allTabs = workbenches.flatMap((w) => w.tabs);
  const tabByPath = Object.fromEntries(allTabs.map((t) => [t.path, t]));

  const matchedTab = allTabs.find((t) => location.pathname.startsWith(t.path));
  const activeTab = matchedTab || allTabs[0];
  const activeWorkbench =
    workbenches.find((w) => w.tabs.some((t) => t.path === activeTab.path)) || workbenches[0];

  const [remountVersions, setRemountVersions] = useState<Record<string, number>>({});

  useEffect(() => {
    if (!matchedTab) {
      navigate(isClientView ? '/client-watch' : getRecommendedDailyPath(), { replace: true });
      return;
    }
    const raf = window.requestAnimationFrame(() => {
      window.dispatchEvent(new Event('resize'));
    });
    return () => window.cancelAnimationFrame(raf);
  }, [activeTab.path, matchedTab, navigate]);

  useEffect(() => {
    const pullHealth = () => {
      if (document.visibilityState === 'hidden') return;
      apiFetch('/api/health')
        .then(setHealth)
        .catch(() => {});
    };
    pullHealth();
    const timer = window.setInterval(pullHealth, 60_000);
    return () => window.clearInterval(timer);
  }, [serverRole]);

  const prefetchWorkbench = (wb: WorkbenchGroup) => {
    PREFETCH_MAP[wb.defaultPath]?.().catch(() => {});
  };

  const bumpRemount = (path: string) => {
    if (PAGE_LOADERS[path]) {
      PAGE_COMPONENTS[path] = createLazyPage(path);
    }
    setRemountVersions((prev) => ({ ...prev, [path]: (prev[path] || 0) + 1 }));
  };

  const handleAdvisorLogin = async () => {
    if (!loginToken.trim()) {
      message.warning('请输入主理人口令');
      return;
    }
    setLoginBusy(true);
    try {
      await loginAdvisor(loginToken.trim());
      setLoginOpen(false);
      setLoginToken('');
      message.success('已切换为主理人完整工作台');
    } catch (e: any) {
      message.error(e?.message || '口令校验失败');
    } finally {
      setLoginBusy(false);
    }
  };

  const handleAdvisorLogout = async () => {
    try {
      await logoutAdvisor();
      message.success('已切回客户看盘端');
    } catch (e: any) {
      message.error(e?.message || '退出失败');
    }
  };

  return (
    <Layout className={largeFont ? 'astock-large-font' : ''} style={{ minHeight: '100vh', background: '#EEF2F6' }}>
      <Sider
        className="astock-sider"
        theme="light"
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        width={208}
      >
        <div
          style={{
            height: 64,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 18px',
            borderBottom: '1px solid #E2E8F0',
            cursor: 'pointer',
            userSelect: 'none',
          }}
          onClick={() => navigate(isClientView ? '/client-watch' : getRecommendedDailyPath())}
        >
          <span
            style={{
              color: '#1D4ED8',
              marginRight: collapsed ? 0 : 10,
              fontSize: 22,
              lineHeight: 1,
              fontWeight: 800,
            }}
          >
            ◈
          </span>
          {!collapsed && (
            <div style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.2 }}>
              <span style={{ color: '#0F172A', fontWeight: 800, fontSize: 16, letterSpacing: 0.4 }}>
                AStock Lens
              </span>
              <span style={{ color: '#1D4ED8', fontSize: 11, fontWeight: 700, letterSpacing: 0.8, marginTop: 2 }}>
                {isClientView ? '私享看盘端 · 护眼版' : '主理人工作台 · PRO'}
              </span>
            </div>
          )}
        </div>

        <Menu
          theme="light"
          mode="inline"
          selectedKeys={[activeWorkbench.key]}
          onClick={({ key }) => {
            const target = workbenches.find((w) => w.key === key);
            if (target) {
              navigate(target.tabs.some((t) => t.path === activeTab.path) ? activeTab.path : target.defaultPath);
            }
          }}
          items={workbenches.map((wb) => ({
            key: wb.key,
            icon: wb.icon,
            label: <span onMouseEnter={() => prefetchWorkbench(wb)}>{wb.label}</span>,
          }))}
        />

        {!collapsed && (
          <div style={{ padding: '14px 14px', marginTop: 'auto', borderTop: '1px solid #E2E8F0' }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: '#475569', marginBottom: 8 }}>
              {isClientView ? '功能直达' : '当前工作台直达'}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              {activeWorkbench.tabs.map((t) => {
                const isCur = t.path === activeTab.path;
                return (
                  <div
                    key={t.path}
                    onMouseEnter={() => PREFETCH_MAP[t.path]?.().catch(() => {})}
                    onClick={() => navigate(t.path)}
                    style={{
                      fontSize: 13.5,
                      padding: '6px 10px',
                      borderRadius: 6,
                      cursor: 'pointer',
                      color: isCur ? '#1D4ED8' : '#334155',
                      background: isCur ? '#EFF6FF' : 'transparent',
                      borderLeft: isCur ? '3px solid #1D4ED8' : '3px solid transparent',
                      fontWeight: isCur ? 700 : 500,
                    }}
                  >
                    {t.label}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </Sider>

      <Layout style={{ background: '#EEF2F6' }}>
        <Header
          className="astock-header"
          style={{
            padding: '0 20px',
            height: 58,
            lineHeight: 'normal',
            overflow: 'hidden',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0, flex: 1, overflow: 'hidden' }}>
            <Segmented
              key={`${isClientView ? 'client' : 'advisor'}_${activeWorkbench.key}`}
              value={activeTab.path}
              onChange={(val) => navigate(String(val))}
              options={activeWorkbench.tabs.map((t) => ({
                value: t.path,
                label: (
                  <span onMouseEnter={() => PREFETCH_MAP[t.path]?.().catch(() => {})}>
                    {t.icon} <span style={{ marginLeft: 4 }}>{t.label}</span>
                  </span>
                ),
              }))}
            />
            <Text
              type="secondary"
              style={{
                fontSize: 12,
                color: '#64748B',
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                minWidth: 0,
              }}
              title={activeTab.subtitle}
            >
              {activeTab.subtitle}
            </Text>
          </div>

          <Space size={8} style={{ flexShrink: 0 }}>
            {health?.market && (
              <>
                <Tag
                  bordered={false}
                  style={{
                    marginInlineEnd: 0,
                    padding: '2px 10px',
                    borderRadius: 999,
                    fontWeight: 500,
                    background: health.market.is_market_open ? 'rgba(16, 185, 129, 0.12)' : '#F1F5F9',
                    color: health.market.is_market_open ? '#047857' : '#475569',
                  }}
                >
                  {health.market.is_market_open && <span className="astock-live-dot" />}
                  {health.market.status_label}
                </Tag>
                <Text
                  className="financial-num"
                  style={{
                    fontSize: 12.5,
                    color: '#475569',
                    background: '#F8FAFC',
                    border: '1px solid rgba(15, 23, 42, 0.07)',
                    borderRadius: 999,
                    padding: '2px 10px',
                    lineHeight: '20px',
                  }}
                >
                  基准日 {health.market.benchmark_date}
                </Text>
              </>
            )}

            <Button
              size="small"
              icon={<FontSizeOutlined />}
              type={largeFont ? 'primary' : 'default'}
              onClick={toggleLargeFont}
            >
              {largeFont ? '大字护眼·开' : '大字护眼'}
            </Button>

            {canSwitchPreview && (
              <Button
                size="small"
                icon={<EyeOutlined />}
                type={isClientView ? 'primary' : 'default'}
                ghost={isClientView}
                onClick={() => {
                  const next = !isClientView;
                  setPreviewClient(next);
                  navigate(next ? '/client-watch' : getRecommendedDailyPath());
                }}
              >
                {isClientView ? '切回主理人台' : '客户看盘端'}
              </Button>
            )}

            {deployMode === 'cloud' && serverRole === 'advisor' && (
              <Button size="small" icon={<LogoutOutlined />} onClick={handleAdvisorLogout}>
                退出主理人
              </Button>
            )}

            {!isClientView && (
              <Tag
                bordered={false}
                style={{
                  cursor: 'pointer',
                  marginInlineEnd: 0,
                  padding: '2px 10px',
                  borderRadius: 999,
                  fontWeight: 500,
                  background:
                    health === null
                      ? '#F1F5F9'
                      : health.ai_configured
                        ? 'rgba(29, 78, 216, 0.1)'
                        : 'rgba(217, 119, 6, 0.12)',
                  color:
                    health === null ? '#64748B' : health.ai_configured ? '#1D4ED8' : '#B45309',
                }}
                onClick={() => navigate('/settings')}
              >
                {health === null
                  ? '状态检测中...'
                  : health.ai_configured
                    ? '● AI 引擎就绪'
                    : '点击配置 AI Key'}
              </Tag>
            )}
          </Space>
        </Header>

        <Content style={{ margin: '18px 22px 0', minHeight: 360 }}>
          {!isClientView && <DailyOpsBar />}
          {(() => {
            const path = activeTab.path;
            const PageComp = PAGE_COMPONENTS[path];
            const tab = tabByPath[path];
            if (!PageComp || !tab) return null;
            return (
              <div key={path} className="astock-page-stage">
                <PageErrorBoundary pageLabel={tab.label} onRetry={() => bumpRemount(path)}>
                  <Suspense
                    fallback={
                      <div style={{ textAlign: 'center', padding: '90px 0' }}>
                        <Spin size="large" tip="页面模块加载中..." />
                      </div>
                    }
                  >
                    <PageComp key={remountVersions[path] || 0} />
                  </Suspense>
                </PageErrorBoundary>
              </div>
            );
          })()}
        </Content>

        <Footer style={{ textAlign: 'center', color: '#94A3B8', fontSize: 12, padding: '16px 24px', background: 'transparent' }}>
          <span>
            {isClientView
              ? 'AStock Lens 私享看盘与投研观察 · 本平台数据与图表仅供信息参考，不构成任何投资建议'
              : 'AStock Lens 投研与对客内容工作台 · 本工具数据与分析仅供投研参考，不构成任何投资建议'}
          </span>
          {deployMode === 'cloud' && serverRole === 'client' && (
            <Button
              type="link"
              size="small"
              icon={<LockOutlined />}
              style={{ fontSize: 11.5, color: '#94A3B8', marginLeft: 8 }}
              onClick={() => setLoginOpen(true)}
            >
              主理人入口
            </Button>
          )}
          {deployMode === 'cloud' && serverRole === 'client' && (
            <Button
              type="link"
              size="small"
              style={{ fontSize: 11.5, color: '#94A3B8', marginLeft: 8 }}
              onClick={() => setFeedbackOpen(true)}
            >
              体验建议
            </Button>
          )}
          {!isClientView && (
            <Button
              type="link"
              size="small"
              style={{ fontSize: 11.5, color: '#94A3B8', marginLeft: 8 }}
              onClick={() => {
                setFeedbackListOpen(true);
                loadFeedback();
              }}
            >
              客户建议
            </Button>
          )}
        </Footer>
      </Layout>

      <Modal
        open={feedbackOpen}
        title="体验建议"
        okText="提交"
        cancelText="取消"
        confirmLoading={feedbackBusy}
        onOk={submitFeedback}
        onCancel={() => setFeedbackOpen(false)}
        width={420}
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            使用中遇到任何问题或改进想法都可以写在这里，主理人会逐条查看。
          </Text>
          <Input.TextArea
            rows={4}
            maxLength={500}
            showCount
            placeholder="例如：看盘大厅希望加一个自选股涨跌幅排序…"
            value={feedbackText}
            onChange={(e) => setFeedbackText(e.target.value)}
            autoFocus
          />
        </Space>
      </Modal>

      <Modal
        open={feedbackListOpen}
        title={`客户体验建议（${feedbackItems.length}）`}
        footer={null}
        onCancel={() => setFeedbackListOpen(false)}
        width={560}
      >
        {feedbackItems.length === 0 ? (
          <Text type="secondary" style={{ fontSize: 13 }}>
            暂无客户反馈。
          </Text>
        ) : (
          <Space direction="vertical" size={8} style={{ width: '100%' }}>
            {feedbackItems.map((it: any, i: number) => (
              <div key={i} style={{ fontSize: 13, lineHeight: 1.7, borderBottom: '1px solid #f1f5f9', paddingBottom: 8 }}>
                <div style={{ color: '#94A3B8', fontSize: 11.5 }}>
                  {it.ts} · {it.page || '未记录页面'}
                </div>
                {it.text}
              </div>
            ))}
          </Space>
        )}
      </Modal>

      <Modal
        open={loginOpen}
        title="主理人身份验证"
        okText="解锁工作台"
        cancelText="取消"
        confirmLoading={loginBusy}
        onOk={handleAdvisorLogin}
        onCancel={() => {
          setLoginOpen(false);
          setLoginToken('');
        }}
        width={380}
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Text type="secondary" style={{ fontSize: 12.5 }}>
            输入云端环境变量 `ASTOCK_ADVISOR_TOKEN` 即可解锁对客长文、话术库、运营闭环与系统设置。
          </Text>
          <Input.Password
            placeholder="请输入主理人口令"
            value={loginToken}
            onChange={(e) => setLoginToken(e.target.value)}
            onPressEnter={handleAdvisorLogin}
            autoFocus
          />
        </Space>
      </Modal>
    </Layout>
  );
};

export const App: React.FC = () => {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#1D4ED8',
          colorBgLayout: '#F4F6FA',
          colorText: '#0F172A',
          colorTextSecondary: '#475569',
          borderRadius: 10,
          borderRadiusLG: 12,
          fontFamily:
            "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
        },
        components: {
          Card: {
            headerBg: 'transparent',
            paddingLG: 18,
          },
          Button: {
            borderRadius: 8,
          },
          Input: {
            borderRadius: 8,
          },
          Select: {
            borderRadius: 8,
          },
        },
      }}
    >
      <AccessModeProvider>
        <BrowserRouter>
          <MainShell />
        </BrowserRouter>
      </AccessModeProvider>
    </ConfigProvider>
  );
};
