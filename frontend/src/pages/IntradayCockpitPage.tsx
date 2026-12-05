import React, { useEffect, useState } from 'react';
import { Button, Card, Col, Row, Space, Spin, Tag, Typography, message } from 'antd';
import { AimOutlined, CameraOutlined, ReloadOutlined, RobotOutlined } from '@ant-design/icons';
import { apiFetch } from '../api';
import { WatchdogBanner, WatchdogTag } from '../components/WatchdogBanner';
import { IntradayChartsPanel } from './intraday/IntradayChartsPanel';
import { IntradayFlashCard } from './intraday/IntradayFlashCard';
import { IntradayFourPanels } from './intraday/IntradayFourPanels';
import { IntradayHotAndQuadrants } from './intraday/IntradayHotAndQuadrants';
import { IntradayIndexDrivers } from './intraday/IntradayIndexDrivers';

const { Title, Text } = Typography;

export const IntradayCockpitPage: React.FC = () => {
  const [loading, setLoading] = useState<boolean>(true);
  const [data, setData] = useState<any>(null);
  const [savingSnap, setSavingSnap] = useState<boolean>(false);
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [aiBrief, setAiBrief] = useState<any>(null);
  const [compareSnapTime, setCompareSnapTime] = useState<string>('');
  const pollTimerRef = React.useRef<number | null>(null);

  const loadData = async (force = false, silent = false, pollAttempt = 0) => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (!silent) setLoading(true);
    try {
      const res = await apiFetch(`/api/intraday/cockpit?force=${force ? 'true' : 'false'}`);
      setData(res);
      const snaps = res?.saved_snapshots || [];
      if (snaps.length > 0 && !compareSnapTime) {
        setCompareSnapTime(snaps[0].snap_time);
      }
      if (res?.ai_pending && pollAttempt < 2) {
        pollTimerRef.current = window.setTimeout(() => {
          loadData(false, true, pollAttempt + 1);
        }, 4500);
      }
    } catch (e: any) {
      if (!silent) message.error(e.message || '加载盘中看盘驾驶舱失败');
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    loadData(false);
    return () => {
      if (pollTimerRef.current) window.clearTimeout(pollTimerRef.current);
    };
  }, []);

  const handleSaveSnapshot = async () => {
    setSavingSnap(true);
    try {
      const res = await apiFetch('/api/intraday/cockpit/snapshot', { method: 'POST' });
      const snaps = res.snapshots || [];
      setData((prev: any) => (prev ? { ...prev, saved_snapshots: snaps } : prev));
      if (res.latest?.snap_time) {
        setCompareSnapTime(res.latest.snap_time);
      }
      message.success(`已定格 ${res.latest?.snap_time || '当前'} 盘中快照`);
    } catch (e: any) {
      message.error(e.message || '保存快照失败');
    } finally {
      setSavingSnap(false);
    }
  };

  const handleGenerateAiBrief = async () => {
    setAiLoading(true);
    try {
      const res = await apiFetch('/api/intraday/cockpit/ai-brief', { method: 'POST' });
      setAiBrief(res);
      message.success(`已由 ${res.model || 'AI'} 生成当前时刻盘中简评`);
    } catch (e: any) {
      message.warning(e.message || '生成 AI 盘中简评失败');
    } finally {
      setAiLoading(false);
    }
  };

  if (loading && !data) {
    return (
      <div style={{ textAlign: 'center', padding: '90px 0' }}>
        <Spin size="large" tip="正在聚合指数涨跌、权重拆解、20cm分布与多平台热股..." />
      </div>
    );
  }

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      <Card bodyStyle={{ padding: '12px 18px' }}>
        <Row justify="space-between" align="middle" gutter={[12, 12]}>
          <Col>
            <Space align="center" wrap>
              <Title level={4} style={{ margin: 0 }}>
                <AimOutlined style={{ color: '#cf1322', marginRight: 8 }} />
                盘中看盘驾驶舱
              </Title>
              <Tag color={data?.market_status?.is_market_open ? 'processing' : 'default'}>
                {data?.market_status?.status_label}
              </Tag>
              <WatchdogTag watchdog={data?.watchdog} />
              <Text type="secondary" style={{ fontSize: 12.5 }}>更新于 {data?.updated_at}</Text>
            </Space>
          </Col>
          <Col>
            <Space wrap>
              <Button size="small" icon={<CameraOutlined />} loading={savingSnap} onClick={handleSaveSnapshot}>
                定格当前快照
              </Button>
              <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={aiLoading} onClick={handleGenerateAiBrief}>
                生成 AI 盘中简评
              </Button>
              <Button size="small" type="primary" icon={<ReloadOutlined />} loading={loading} onClick={() => loadData(true)}>
                刷新实时数据
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      <WatchdogBanner watchdog={data?.watchdog} />

      <IntradayIndexDrivers
        indicesBar={data?.indices_bar || []}
        indexDrivers={data?.index_drivers || {}}
      />

      <IntradayFourPanels
        fiveGauges={data?.five_gauges || {}}
        cockpitPanels={data?.cockpit_panels || {}}
      />

      <IntradayChartsPanel
        intradayChart={data?.intraday_chart || {}}
        breadth={data?.breadth || {}}
      />

      <IntradayHotAndQuadrants
        hotAggregation={data?.hot_aggregation || {}}
        quadrants={data?.quadrants || []}
      />

      <IntradayFlashCard
        instantBrief={data?.instant_brief || {}}
        savedSnapshots={data?.saved_snapshots || []}
        compareSnapTime={compareSnapTime}
        onChangeCompareSnapTime={setCompareSnapTime}
        aiBrief={aiBrief}
      />
    </Space>
  );
};
