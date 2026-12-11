import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Input,
  Row,
  Segmented,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  DatabaseOutlined,
  ReloadOutlined,
  RobotOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';
import { PeriodicFiveLensCard } from './periodic/PeriodicFiveLensCard';
import { PeriodicMetricsPanel } from './periodic/PeriodicMetricsPanel';

const { Text } = Typography;

type Granularity = 'weekly' | 'monthly' | 'annual';

export const PeriodicReportPage: React.FC = () => {
  const [granularity, setGranularity] = useState<Granularity>('weekly');
  const [endDate, setEndDate] = useState<string | undefined>(undefined);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [macroSyncing, setMacroSyncing] = useState(false);
  const [customFocus, setCustomFocus] = useState('');

  const loadWorkspace = useCallback(
    async (g: Granularity, targetEnd?: string, force = false) => {
      setLoading(true);
      try {
        const params = new URLSearchParams({ granularity: g });
        if (targetEnd) params.set('end_date', targetEnd);
        if (force) params.set('force', 'true');
        const res = await apiFetch(`/api/periodic-reports?${params.toString()}`);
        setData(res);
      } catch (e: any) {
        message.error(e.message || '加载周期战略研报失败');
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    loadWorkspace(granularity, endDate, false);
  }, [granularity, endDate, loadWorkspace]);

  const handleGranularityChange = (val: string | number) => {
    const next = val as Granularity;
    setEndDate(undefined);
    setGranularity(next);
  };

  const handleSyncMacro = async () => {
    setMacroSyncing(true);
    try {
      const res = await apiFetch('/api/periodic-reports/sync-macro', {
        method: 'POST',
        body: JSON.stringify({ force: true }),
      });
      const syncedCount = (res.sync?.synced || []).length;
      const errCount = (res.sync?.errors || []).length;
      message.success(`宏观与 ERP 台账同步完成（更新 ${syncedCount} 项${errCount ? `，${errCount} 项跳过` : ''}）`);
      await loadWorkspace(granularity, endDate, false);
    } catch (e: any) {
      message.error(e.message || '同步宏观台账失败');
    } finally {
      setMacroSyncing(false);
    }
  };

  const handleGenerateAi = async () => {
    setAiLoading(true);
    try {
      const res = await apiFetch('/api/periodic-reports/ai', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          end_date: data?.period_key_date || data?.period_end || endDate,
          custom_focus: customFocus,
        }),
      });
      setData((prev: any) =>
        prev
          ? {
              ...prev,
              report: res.report,
              history: res.history || prev.history,
            }
          : prev,
      );
      message.success(`AI 深度${data?.meta?.short_label || '周期'}战略研报已生成并归档（${res.model}）`);
    } catch (e: any) {
      message.error(e.message || 'AI 深度研报生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const bounds = data?.bounds || {};
  const availablePeriods: Array<{ value: string; label: string }> = bounds.available_periods || [];
  const historyOptions = (data?.history || []).map((h: any) => ({
    value: h.date,
    label: `${h.date} ${h.has_ai ? '· AI/定稿' : ''}`,
  }));
  const periodSelectorOptions = availablePeriods.length > 0 ? availablePeriods : historyOptions;

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {/* 顶部控制栏 */}
      <Card size="small" bodyStyle={{ padding: '12px 16px' }}>
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          <Space size={10} wrap>
            <Segmented
              value={granularity}
              onChange={handleGranularityChange}
              options={[
                { label: '📅 周报（上周→下周）', value: 'weekly' },
                { label: '📆 月报（上月→下月）', value: 'monthly' },
                { label: '🏔️ 年报（去年→下年）', value: 'annual' },
              ]}
            />
            {periodSelectorOptions.length > 0 && (
              <Select
                size="small"
                allowClear
                placeholder="切换自然周期"
                style={{ width: 220 }}
                value={endDate || data?.period_key_date}
                onChange={(v) => setEndDate(v)}
                options={periodSelectorOptions}
              />
            )}
            {data?.elapsed_ms != null && (
              <Tag icon={<ThunderboltOutlined />} color="cyan" style={{ margin: 0 }}>
                DuckDB 聚合 {data.elapsed_ms} ms
              </Tag>
            )}
          </Space>

          <Space size={8} wrap>
            <Button
              size="small"
              icon={<DatabaseOutlined />}
              loading={macroSyncing}
              onClick={handleSyncMacro}
            >
              同步宏观与 ERP
            </Button>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={loading}
              onClick={() => loadWorkspace(granularity, endDate, true)}
            >
              刷新事实基线
            </Button>
          </Space>
        </div>

        {/* 自然周期双锚点展示条 */}
        {bounds.review_label && bounds.forecast_label && (
          <div
            style={{
              marginTop: 10,
              padding: '6px 10px',
              borderRadius: 6,
              background: '#F8FAFC',
              border: '1px solid #E2E8F0',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: 8,
              fontSize: 12.5,
            }}
          >
            <Space size={8} wrap>
              <Tag color="blue" style={{ margin: 0 }}>复盘期</Tag>
              <Text strong style={{ fontSize: 12.5 }}>{bounds.review_label}</Text>
              <Text type="secondary">→</Text>
              <Tag color="gold" style={{ margin: 0 }}>展望期</Tag>
              <Text strong style={{ fontSize: 12.5 }}>{bounds.forecast_label}</Text>
            </Space>
            <Text type="secondary" style={{ fontSize: 11.5 }}>
              自然日历双锚点 · 严格对齐回顾与前瞻窗口
            </Text>
          </div>
        )}

        {/* AI 深度周期战略研报生成条 */}
        <div
          style={{
            marginTop: 10,
            paddingTop: 10,
            borderTop: '1px solid #F1F5F9',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            flexWrap: 'wrap',
          }}
        >
          <Input
            size="middle"
            style={{ flex: '1 1 320px' }}
            value={customFocus}
            onChange={(e) => setCustomFocus(e.target.value)}
            placeholder="可选：输入下周/下月/下年客户最关心的问题（如：红利与AI科技怎么切？汇率波动对A股和港股有何影响？）"
            onPressEnter={() => {
              if (!aiLoading) handleGenerateAi();
            }}
          />
          <Button
            type="primary"
            icon={<RobotOutlined />}
            loading={aiLoading}
            disabled={!data?.ai_available}
            onClick={handleGenerateAi}
          >
            AI 生成深度{data?.meta?.short_label || '周期'}战略研报
          </Button>
        </div>
      </Card>

      {data && !data.ai_available && (
        <Alert
          type="info"
          showIcon
          message="当前未配置 AI Key，已基于 DuckDB 本地台账与宏观二阶导自动生成四幕战略研报基线，可直接精修、复制微信文字或导出高清长图。"
        />
      )}

      <Spin spinning={loading && !data} tip="正在从 DuckDB 台账聚合周期事实与宏观 ERP...">
        {data ? (
          <Row gutter={[16, 16]} align="top">
            <Col xs={24} xl={11}>
              <PeriodicMetricsPanel data={data} />
            </Col>
            <Col xs={24} xl={13}>
              <PeriodicFiveLensCard
                data={data}
                onReportUpdated={(nextReport) =>
                  setData((prev: any) => (prev ? { ...prev, report: nextReport } : prev))
                }
              />
            </Col>
          </Row>
        ) : (
          <div style={{ minHeight: 320, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <Text type="secondary">正在加载周期战略研报工作台...</Text>
          </div>
        )}
      </Spin>
    </Space>
  );
};
