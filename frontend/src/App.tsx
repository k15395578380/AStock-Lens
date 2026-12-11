import React, { Suspense, lazy, useEffect, useState } from 'react';
import { ConfigProvider, Layout, Menu, Space, Spin, Tag, Typography } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {
  AimOutlined,
  CalendarOutlined,
  CompassOutlined,
  DashboardOutlined,
  FundProjectionScreenOutlined,
  LineChartOutlined,
  RadarChartOutlined,
  SettingOutlined,
  SoundOutlined,
} from '@ant-design/icons';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from './api';

const loadMorningBrief = () => import('./pages/MorningBriefPage').then((m) => ({ default: m.MorningBriefPage }));
const loadIntradayCockpit = () => import('./pages/IntradayCockpitPage').then((m) => ({ default: m.IntradayCockpitPage }));
const loadReview = () => import('./pages/ReviewPage').then((m) => ({ default: m.ReviewPage }));
const loadPeriodicReports = () => import('./pages/PeriodicReportPage').then((m) => ({ default: m.PeriodicReportPage }));
const loadSimPortfolio = () => import('./pages/SimPortfolioPage').then((m) => ({ default: m.SimPortfolioPage }));
const loadSectorLens = () => import('./pages/SectorLensPage').then((m) => ({ default: m.SectorLensPage }));
const loadStockResearch = () => import('./pages/StockResearchPage').then((m) => ({ default: m.StockResearchPage }));
const loadIpoRadar = () => import('./pages/IpoRadarPage').then((m) => ({ default: m.IpoRadarPage }));
const loadSettings = () => import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage }));

const MorningBriefPage = lazy(loadMorningBrief);
const IntradayCockpitPage = lazy(loadIntradayCockpit);
const ReviewPage = lazy(loadReview);
const PeriodicReportPage = lazy(loadPeriodicReports);
const SimPortfolioPage = lazy(loadSimPortfolio);
const SectorLensPage = lazy(loadSectorLens);
const StockResearchPage = lazy(loadStockResearch);
const IpoRadarPage = lazy(loadIpoRadar);
const SettingsPage = lazy(loadSettings);

const PREFETCH_MAP: Record<string, () => Promise<any>> = {
  '/morning-brief': loadMorningBrief,
  '/intraday-cockpit': loadIntradayCockpit,
  '/review': loadReview,
  '/periodic-reports': loadPeriodicReports,
  '/sim-portfolio': loadSimPortfolio,
  '/sector-lens': loadSectorLens,
  '/stock-research': loadStockResearch,
  '/ipo-radar': loadIpoRadar,
  '/settings': loadSettings,
};

const ROUTE_META: Record<string, { title: string; subtitle: string }> = {
  '/morning-brief': { title: '盘前速递（对客）', subtitle: '隔夜外盘 · 精选催化 · 微信长卡' },
  '/intraday-cockpit': { title: '盘中看盘驾驶舱', subtitle: '实时分时 · 五维情绪 · 盘中快评' },
  '/review': { title: '盘后复盘与辅助写作', subtitle: '量能情绪 · 梯队催化 · 宽基ETF' },
  '/periodic-reports': { title: '周期战略研报（周/月/年）', subtitle: '谁涨谁跌 · 为什么 · 看什么 · 操作思路' },
  '/sim-portfolio': { title: '知行合一 · 公开模拟盘', subtitle: '实时净值曲线 · A股T+1撮合 · 调仓理由留痕' },
  '/sector-lens': { title: '行业与主题透视镜', subtitle: '多篮子 PK · 单行业深潜 · 多模板长图' },
  '/stock-research': { title: '跨市场个股与估值透视', subtitle: 'A+H 名单解析 · 分行业估值范式 · 历史分位水位' },
  '/ipo-radar': { title: '每周打新雷达', subtitle: 'A股/北交所 · 可转债 · 港股IPO · 周日20:00自动推送' },
  '/settings': { title: '系统设置与监控', subtitle: '多模型路由 · 代理分流 · 费用审计' },
};

const { Header, Sider, Content, Footer } = Layout;
const { Text } = Typography;

const MainShell: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [health, setHealth] = useState<any>(null);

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
  }, []);

  const routePrefixes = ['/morning-brief', '/intraday-cockpit', '/review', '/periodic-reports', '/sim-portfolio', '/sector-lens', '/stock-research', '/ipo-radar', '/settings'];
  const activeKey = routePrefixes.find((p) => location.pathname.startsWith(p)) || '/review';
  const meta = ROUTE_META[activeKey] || ROUTE_META['/review'];

  const makeMenuLabel = (key: string, text: string) => (
    <span onMouseEnter={() => PREFETCH_MAP[key]?.().catch(() => {})}>{text}</span>
  );

  return (
    <Layout style={{ minHeight: '100vh', background: '#F4F6FA' }}>
      <Sider
        className="astock-sider"
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        width={220}
      >
        <div
          style={{
            height: 64,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 18px',
            borderBottom: '1px solid rgba(255,255,255,0.07)',
            cursor: 'pointer',
            userSelect: 'none',
          }}
          onClick={() => navigate('/review')}
        >
          <span
            style={{
              color: '#D4B46A',
              marginRight: collapsed ? 0 : 10,
              fontSize: 21,
              lineHeight: 1,
              textShadow: '0 0 12px rgba(212, 180, 106, 0.35)',
            }}
          >
            ◈
          </span>
          {!collapsed && (
            <div style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.2 }}>
              <span style={{ color: '#F8FAFC', fontWeight: 700, fontSize: 15.5, letterSpacing: 0.5 }}>
                AStock Lens
              </span>
              <span style={{ color: 'rgba(212, 180, 106, 0.8)', fontSize: 10.5, letterSpacing: 1.1, marginTop: 2 }}>
                投研工作台 · PRO
              </span>
            </div>
          )}
        </div>

        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[activeKey]}
          onClick={({ key }) => navigate(key)}
          items={[
            { key: '/morning-brief', icon: <SoundOutlined />, label: makeMenuLabel('/morning-brief', '盘前速递') },
            { key: '/intraday-cockpit', icon: <AimOutlined />, label: makeMenuLabel('/intraday-cockpit', '盘中看盘') },
            { key: '/review', icon: <DashboardOutlined />, label: makeMenuLabel('/review', '盘后复盘与写作') },
            { key: '/periodic-reports', icon: <CompassOutlined />, label: makeMenuLabel('/periodic-reports', '周期战略研报') },
            { key: '/sim-portfolio', icon: <LineChartOutlined />, label: makeMenuLabel('/sim-portfolio', '模拟盘(知行合一)') },
            { key: '/sector-lens', icon: <FundProjectionScreenOutlined />, label: makeMenuLabel('/sector-lens', '行业与主题透视') },
            { key: '/stock-research', icon: <RadarChartOutlined />, label: makeMenuLabel('/stock-research', '个股与估值透视') },
            { key: '/ipo-radar', icon: <CalendarOutlined />, label: makeMenuLabel('/ipo-radar', '打新雷达') },
            { key: '/settings', icon: <SettingOutlined />, label: makeMenuLabel('/settings', '系统设置') },
          ]}
        />
      </Sider>

      <Layout style={{ background: '#F4F6FA' }}>
        <Header
          className="astock-header"
          style={{
            padding: '0 24px',
            height: 58,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <Space size={10} align="baseline">
            <Text strong style={{ fontSize: 15.5, color: '#0F172A', letterSpacing: 0.2 }}>
              {meta.title}
            </Text>
            <Text type="secondary" style={{ fontSize: 12, color: '#64748B' }}>
              {meta.subtitle}
            </Text>
          </Space>

          <Space size={10}>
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
            <Tag
              bordered={false}
              style={{
                cursor: 'pointer',
                marginInlineEnd: 0,
                padding: '2px 10px',
                borderRadius: 999,
                fontWeight: 500,
                background: health?.ai_configured ? 'rgba(29, 78, 216, 0.1)' : 'rgba(217, 119, 6, 0.12)',
                color: health?.ai_configured ? '#1D4ED8' : '#B45309',
              }}
              onClick={() => navigate('/settings')}
            >
              {health?.ai_configured ? '● AI 引擎就绪' : '点击配置 AI Key'}
            </Tag>
          </Space>
        </Header>

        <Content style={{ margin: '18px 22px 0', minHeight: 360 }}>
          <div key={activeKey} className="astock-page-stage">
            <Suspense
              fallback={
                <div style={{ textAlign: 'center', padding: '90px 0' }}>
                  <Spin size="large" tip="页面模块加载中..." />
                </div>
              }
            >
              <Routes>
                <Route path="/" element={<Navigate to="/review" replace />} />
                <Route path="/morning-brief" element={<MorningBriefPage />} />
                <Route path="/intraday-cockpit" element={<IntradayCockpitPage />} />
                <Route path="/review" element={<ReviewPage />} />
                <Route path="/periodic-reports" element={<PeriodicReportPage />} />
                <Route path="/sim-portfolio" element={<SimPortfolioPage />} />
                <Route path="/sector-lens" element={<SectorLensPage />} />
                <Route path="/stock-research" element={<StockResearchPage />} />
                <Route path="/ipo-radar" element={<IpoRadarPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<Navigate to="/review" replace />} />
              </Routes>
            </Suspense>
          </div>
        </Content>

        <Footer style={{ textAlign: 'center', color: '#94A3B8', fontSize: 12, padding: '16px 24px', background: 'transparent' }}>
          AStock Lens 投研与对客内容工作台 · 本工具数据与分析仅供投研参考，不构成任何投资建议
        </Footer>
      </Layout>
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
      <BrowserRouter>
        <MainShell />
      </BrowserRouter>
    </ConfigProvider>
  );
};
