import React, { useEffect, useState } from 'react';
import { ConfigProvider, Layout, Menu, Space, Tag, Typography } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {
  AimOutlined,
  DashboardOutlined,
  SettingOutlined,
  SoundOutlined,
} from '@ant-design/icons';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from './api';
import { IntradayCockpitPage } from './pages/IntradayCockpitPage';
import { MorningBriefPage } from './pages/MorningBriefPage';
import { ReviewPage } from './pages/ReviewPage';
import { SettingsPage } from './pages/SettingsPage';

const { Header, Sider, Content, Footer } = Layout;
const { Text } = Typography;

const MainShell: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [health, setHealth] = useState<any>(null);

  useEffect(() => {
    apiFetch('/api/health')
      .then(setHealth)
      .catch(() => {});
  }, [location.pathname]);

  const routePrefixes = ['/morning-brief', '/intraday-cockpit', '/review', '/settings'];
  const activeKey = routePrefixes.find((p) => location.pathname.startsWith(p)) || '/review';

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        width={210}
        style={{ background: '#0f172a' }}
      >
        <div
          style={{
            height: 60,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 20px',
            borderBottom: '1px solid rgba(255,255,255,0.08)',
            color: '#fff',
            fontWeight: 700,
            fontSize: 16,
            letterSpacing: 0.4,
            cursor: 'pointer',
          }}
          onClick={() => navigate('/review')}
        >
          <span style={{ color: '#ef4444', marginRight: collapsed ? 0 : 8, fontSize: 20 }}>◈</span>
          {!collapsed && <span>AStock Lens</span>}
        </div>

        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[activeKey]}
          style={{ background: '#0f172a', marginTop: 6 }}
          onClick={({ key }) => navigate(key)}
          items={[
            { key: '/morning-brief', icon: <SoundOutlined />, label: '盘前速递' },
            { key: '/intraday-cockpit', icon: <AimOutlined />, label: '盘中看盘' },
            { key: '/review', icon: <DashboardOutlined />, label: '盘后复盘与写作' },
            { key: '/settings', icon: <SettingOutlined />, label: '系统设置' },
          ]}
        />
      </Sider>

      <Layout>
        <Header
          style={{
            background: '#fff',
            padding: '0 24px',
            height: 56,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            boxShadow: '0 1px 4px rgba(0,21,41,0.06)',
            zIndex: 10,
          }}
        >
          <Text strong style={{ fontSize: 15, color: '#0f172a' }}>
            {activeKey === '/morning-brief'
              ? '盘前速递（对客）'
              : activeKey === '/intraday-cockpit'
              ? '盘中看盘驾驶舱'
              : activeKey === '/settings'
              ? '系统设置与监控'
              : '盘后复盘与辅助写作'}
          </Text>

          <Space size={10}>
            {health?.market && (
              <>
                <Tag color={health.market.is_market_open ? 'processing' : 'default'}>
                  {health.market.status_label}
                </Tag>
                <Text type="secondary" style={{ fontSize: 13 }}>
                  基准日：{health.market.benchmark_date}
                </Text>
              </>
            )}
            <Tag
              color={health?.ai_configured ? 'success' : 'warning'}
              style={{ cursor: 'pointer' }}
              onClick={() => navigate('/settings')}
            >
              {health?.ai_configured ? 'AI 模型已就绪' : '点击配置 AI Key'}
            </Tag>
          </Space>
        </Header>

        <Content style={{ margin: '18px 20px 0', minHeight: 360 }}>
          <Routes>
            <Route path="/" element={<Navigate to="/review" replace />} />
            <Route path="/morning-brief" element={<MorningBriefPage />} />
            <Route path="/intraday-cockpit" element={<IntradayCockpitPage />} />
            <Route path="/review" element={<ReviewPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/review" replace />} />
          </Routes>
        </Content>

        <Footer style={{ textAlign: 'center', color: '#94a3b8', fontSize: 12, padding: '16px 24px' }}>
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
          colorPrimary: '#1677ff',
          borderRadius: 8,
        },
      }}
    >
      <BrowserRouter>
        <MainShell />
      </BrowserRouter>
    </ConfigProvider>
  );
};
