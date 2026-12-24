import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Card, Col, Empty, Row, Segmented, Space, Spin, Statistic, Table, Tag, Typography, message } from 'antd';
import { ReloadOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { apiFetch } from '../api';
import { DeclarativeBlock, DeclarativeCardEngine, DeclarativeCardSpec } from './DeclarativeCardEngine';

const { Text } = Typography;

export const VerificationLedgerPanel: React.FC = () => {
  const [days, setDays] = useState<number>(30);
  const [loading, setLoading] = useState<boolean>(false);
  const [ledger, setLedger] = useState<any>(null);

  const loadLedger = useCallback(async (targetDays: number) => {
    setLoading(true);
    try {
      const res = await apiFetch<any>(`/api/review/verification-ledger?days=${targetDays}`);
      setLedger(res);
    } catch (e: any) {
      message.error(e?.message || '加载投研印证台账失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadLedger(days);
  }, [days, loadLedger]);

  const cardSpec: DeclarativeCardSpec | null = useMemo(() => {
    const tc = ledger?.transparency_card;
    const stats = ledger?.stats || {};
    if (!tc) return null;

    const blocks: DeclarativeBlock[] = (tc.blocks || []).map((b: any): DeclarativeBlock => {
      if (b.type === 'kpi_grid') {
        return { type: 'kpi_grid', title: b.title, items: b.items || [] };
      }
      if (b.type === 'verdict_box') {
        return { type: 'verdict_box', title: b.title, verdict: b.text || b.verdict || '' };
      }
      if (b.type === 'metric_table') {
        return {
          type: 'metric_table',
          title: b.title || '近期定调 vs 实际收盘',
          headers: b.columns || b.headers || [],
          rows: b.rows || [],
        };
      }
      return { type: 'callout', title: b.title, content: b.text || b.content || '' };
    });

    const timeline: any[] = ledger?.timeline || [];
    const wechatLines = [
      `【投研定调客观印证台账 · 近${ledger.days}日】`,
      `累计留痕 ${stats.tracked_days ?? 0} 个交易日，客观收盘印证 ${stats.verified_days ?? 0} 日（投顾精修/AI占比 ${stats.manual_or_ai_ratio ?? 0}%）。`,
      ...timeline.slice(0, 5).map(
        (it) =>
          `· ${it.date.slice(5)}（${it.source_label}）：${(it.prior_verdict || '--').slice(0, 26)} → ${it.actual_regime}`,
      ),
      '（坚持事前留痕、事后客观对照，仅供投研交流参考）',
    ];

    return {
      elementId: 'verification-transparency-card',
      filename: `投研印证透明度卡_近${ledger.days}日.png`,
      cardLabel: '投研定调印证透明度卡片',
      eyebrow: 'ASTOCK LENS · RESEARCH TRACK RECORD',
      wechatEyebrow: '投研定调客观留痕',
      metaRight: `近 ${ledger.days} 日统计`,
      headline: tc.title || `投研定调客观印证台账（近 ${ledger.days} 日）`,
      subtitle: tc.subtitle || '',
      heroStats: [
        { label: '留痕交易日', value: `${stats.tracked_days ?? 0} 天`, tone: 'neutral' },
        { label: '客观收盘印证', value: `${stats.verified_days ?? 0} 天`, tone: 'up' },
        { label: '精修/AI占比', value: `${stats.manual_or_ai_ratio ?? 0}%`, tone: 'neutral' },
      ],
      wechatCopyText: wechatLines.join('\n'),
      complianceFooter: '以上定调记录均由本地数据库事前自动留痕，仅供投研过程复盘与交流参考，不构成任何投资建议或收益承诺。',
      blocks,
    };
  }, [ledger]);

  const stats = ledger?.stats || {};
  const timeline: any[] = ledger?.timeline || [];

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Card
          size="small"
          title={
            <Space>
              <SafetyCertificateOutlined style={{ color: '#059669' }} />
              <span>投研定调客观印证台账（事前留痕 · 事后自动对照收盘）</span>
            </Space>
          }
          extra={
            <Space>
              <Segmented
                size="small"
                value={days}
                onChange={(v) => setDays(Number(v))}
                options={[
                  { label: '近 15 日', value: 15 },
                  { label: '近 30 日', value: 30 },
                  { label: '近 45 日', value: 45 },
                ]}
              />
              <Button size="small" icon={<ReloadOutlined />} onClick={() => loadLedger(days)}>
                刷新
              </Button>
            </Space>
          }
        >
          <Row gutter={12}>
            <Col xs={12} sm={6}>
              <Statistic title="留痕交易日" value={stats.tracked_days ?? 0} suffix="天" />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic title="客观收盘印证" value={stats.verified_days ?? 0} suffix="天" valueStyle={{ color: '#059669' }} />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic title="投顾精修 / AI 占比" value={stats.manual_or_ai_ratio ?? 0} suffix="%" />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic
                title="实际状态分布（涨/轮/调）"
                value={`${stats.regime_counts?.optimistic ?? 0} / ${stats.regime_counts?.base ?? 0} / ${stats.regime_counts?.cautious ?? 0}`}
              />
            </Col>
          </Row>
        </Card>

        {!timeline.length ? (
          <Card>
            <Empty description="暂无定调留痕记录。每次在『盘前速递』或『盘后复盘』保存阶段定调后，这里会自动累计并对照收盘印证。" />
          </Card>
        ) : (
          <Row gutter={[16, 16]} align="top">
            <Col xs={24} xl={12}>
              <Card size="small" title={`逐日定调与收盘客观回溯（共 ${timeline.length} 条）`}>
                <Table
                  size="small"
                  rowKey="date"
                  dataSource={timeline}
                  pagination={{ pageSize: 10 }}
                  scroll={{ x: 560 }}
                  columns={[
                    { title: '日期', dataIndex: 'date', width: 96 },
                    {
                      title: '来源',
                      width: 86,
                      render: (_: any, r: any) => (
                        <Tag color={r.source_type === 'morning' ? 'blue' : 'purple'} bordered={false}>
                          {r.source_label}
                        </Tag>
                      ),
                    },
                    {
                      title: '事前阶段定调与观察信号',
                      render: (_: any, r: any) => (
                        <div>
                          <div style={{ fontSize: 12.5, fontWeight: 600, color: '#0f172a' }}>{r.prior_verdict || '--'}</div>
                          {(r.watch_signals || []).length > 0 && (
                            <Text type="secondary" style={{ fontSize: 11.5 }}>
                              路标：{(r.watch_signals || []).slice(0, 2).join('；')}
                            </Text>
                          )}
                        </div>
                      ),
                    },
                    {
                      title: '客观收盘印证',
                      width: 170,
                      render: (_: any, r: any) => (
                        <div>
                          <Tag style={{ borderColor: r.actual_color, color: r.actual_color, background: '#fff' }}>
                            {r.actual_regime}
                          </Tag>
                          <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 3 }}>{r.actual_summary}</div>
                        </div>
                      ),
                    },
                  ]}
                />
              </Card>
            </Col>

            <Col xs={24} xl={12}>
              {cardSpec && <DeclarativeCardEngine facts={ledger} spec={cardSpec} defaultTemplate="classic" />}
            </Col>
          </Row>
        )}
      </Space>
    </Spin>
  );
};
