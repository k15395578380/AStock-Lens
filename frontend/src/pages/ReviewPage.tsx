import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Progress,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CopyOutlined,
  FileImageOutlined,
  GlobalOutlined,
  HistoryOutlined,
  ReloadOutlined,
  RobotOutlined,
} from '@ant-design/icons';
import ReactECharts from 'echarts-for-react';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, pctColor } from '../api';
import { EtfFlowPanel } from '../components/EtfFlowPanel';
import { ReviewIndexPanel } from './review/ReviewIndexPanel';
import { ReviewIndustryPanel } from './review/ReviewIndustryPanel';
import { ReviewLadderPanel } from './review/ReviewLadderPanel';
import { ReviewClientCard } from './review/ReviewClientCard';
import { ReviewAiWriter } from './review/ReviewAiWriter';
import { ReviewNewsPool } from './review/ReviewNewsPool';

const { Title, Text } = Typography;

export const ReviewPage: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [aiLoading, setAiLoading] = useState(false);
  const [exportingImg, setExportingImg] = useState(false);
  const [selectedDate, setSelectedDate] = useState<string | undefined>(undefined);
  const [historyDates, setHistoryDates] = useState<string[]>([]);
  const [archivedMap, setArchivedMap] = useState<Record<string, boolean>>({});
  const [data, setData] = useState<any>(null);
  const [activeTab, setActiveTab] = useState<string>('main');

  const [cardTitle, setCardTitle] = useState<string>('盘后大盘复盘');
  const [authorTag, setAuthorTag] = useState<string>('@dakang');
  const [wechatDraft, setWechatDraft] = useState<string>('');
  const pollTimerRef = React.useRef<number | null>(null);

  const loadHistory = async () => {
    try {
      const h = await apiFetch('/api/review/history');
      setHistoryDates(h.recent_trade_dates || []);
      const amap: Record<string, boolean> = {};
      (h.archived_reports || []).forEach((r: any) => {
        if (r.has_ai) amap[r.date] = true;
      });
      setArchivedMap(amap);
    } catch {
      // ignore
    }
  };

  const loadReview = async (dateStr?: string, force = false, silent = false, pollAttempt = 0) => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (!silent) setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (dateStr) qs.set('date', dateStr);
      if (force) qs.set('force', 'true');
      const res = await apiFetch(`/api/review?${qs.toString()}`);
      setData(res);
      setWechatDraft(res?.client_card?.wechat_text || '');
      if (!dateStr && res?.date) {
        setSelectedDate(res.date);
      }
      if (res?.ai_pending && pollAttempt < 2) {
        pollTimerRef.current = window.setTimeout(() => {
          loadReview(dateStr || res?.date, false, true, pollAttempt + 1);
        }, 4500);
      }
    } catch (e: any) {
      if (!silent) message.error(e.message || '加载复盘数据失败');
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    loadHistory();
    loadReview();
    return () => {
      if (pollTimerRef.current) window.clearTimeout(pollTimerRef.current);
    };
  }, []);

  const handleGenerateAI = async (force = true) => {
    if (!data?.date) return;
    setAiLoading(true);
    try {
      const rep = await apiFetch('/api/review/ai', {
        method: 'POST',
        body: JSON.stringify({ date: data.date, force }),
      });
      setData((prev: any) => ({ ...prev, ai_report: rep }));
      message.success('AI 盘后对客复盘已生成');
      loadHistory();
    } catch (e: any) {
      message.warning(e.message || 'AI 报告生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const copyText = async (txt: string, label: string) => {
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      message.success(`已复制「${label}」`);
    } catch {
      message.warning('复制受限，请手动选中复制');
    }
  };

  const handleExportPng = async (copyToClipboard = false) => {
    const el = document.getElementById('clean-review-card');
    if (!el) return;
    setExportingImg(true);
    try {
      const rect = el.getBoundingClientRect();
      const w = Math.ceil(rect.width);
      const h = Math.ceil(rect.height);
      const scale = 2;
      const clone = el.cloneNode(true) as HTMLElement;
      clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
      const serialized = new XMLSerializer().serializeToString(clone);
      const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><foreignObject width="100%" height="100%">${serialized}</foreignObject></svg>`;
      const dataUrl = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);

      const img = new Image();
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve();
        img.onerror = (err) => reject(err);
        img.src = dataUrl;
      });

      const canvas = document.createElement('canvas');
      canvas.width = w * scale;
      canvas.height = h * scale;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('Canvas 初始化失败');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(scale, scale);
      ctx.drawImage(img, 0, 0);

      const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      if (!blob) throw new Error('生成图片失败');

      if (copyToClipboard && navigator.clipboard && (window as any).ClipboardItem) {
        await navigator.clipboard.write([new (window as any).ClipboardItem({ 'image/png': blob })]);
        message.success('高清长图已复制到剪贴板，微信按 Command+V 即可发送！');
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${cardTitle}_${data?.date || '盘后'}.png`;
        a.click();
        URL.revokeObjectURL(url);
        message.success(`已下载高清长图：${cardTitle}_${data?.date || ''}.png`);
      }
    } catch {
      message.warning('导出长图受限，可尝试复制文字版');
    } finally {
      setExportingImg(false);
    }
  };

  if (loading && !data) {
    return (
      <div style={{ textAlign: 'center', padding: '90px 0' }}>
        <Spin size="large" tip="正在聚合大盘指数、两市量能对比、涨跌停情绪与宽基 ETF 动向..." />
      </div>
    );
  }

  if (!data) {
    return <Empty description="暂无盘后复盘数据" />;
  }

  const sent = data.sentiment || {};
  const breadth = data.breadth || {};
  const totalStocks = Math.max(1, (breadth.up || 0) + (breadth.down || 0) + (breadth.flat || 0));
  const upPct = Math.round(((breadth.up || 0) / totalStocks) * 100);
  const etfSum = data.etf_flow_summary || {};

  const gaugeOption = {
    series: [
      {
        type: 'gauge',
        min: 0,
        max: 100,
        radius: '95%',
        center: ['50%', '62%'],
        startAngle: 200,
        endAngle: -20,
        axisLine: {
          lineStyle: {
            width: 14,
            color: [
              [0.28, '#1677ff'],
              [0.45, '#13c2c2'],
              [0.65, '#fa8c16'],
              [0.82, '#f5222d'],
              [1, '#a8071a'],
            ],
          },
        },
        pointer: { width: 4, length: '60%' },
        axisTick: { show: false },
        splitLine: { length: 8, lineStyle: { width: 2, color: '#999' } },
        axisLabel: { distance: 16, fontSize: 10 },
        detail: {
          valueAnimation: true,
          formatter: '{value}℃',
          fontSize: 22,
          fontWeight: 700,
          offsetCenter: [0, '25%'],
          color: sent.color || '#cf1322',
        },
        data: [{ value: sent.temperature ?? 50 }],
      },
    ],
  };

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {/* 顶部控制条 */}
      <Card bodyStyle={{ padding: '12px 18px' }}>
        <Row justify="space-between" align="middle" gutter={[12, 12]}>
          <Col>
            <Space wrap align="center">
              <Title level={4} style={{ margin: 0 }}>
                盘后大盘复盘与对客写作
              </Title>
              <Tag color={data.market_status?.is_market_open ? 'processing' : 'default'}>
                {data.market_status?.status_label || '收盘快照'}
              </Tag>
              <Text type="secondary" style={{ fontSize: 12.5 }}>
                基准日：{data.date}（更新 {data.generated_at?.slice(11, 16) || '--'}）
              </Text>
            </Space>
          </Col>
          <Col>
            <Space wrap>
              <HistoryOutlined style={{ color: '#64748b' }} />
              <Select
                size="small"
                style={{ width: 165 }}
                value={selectedDate || data.date}
                onChange={(val) => {
                  setSelectedDate(val);
                  loadReview(val, false);
                }}
                options={historyDates.map((d) => ({
                  value: d,
                  label: `${d}${archivedMap[d] ? ' · 含AI' : ''}`,
                }))}
              />
              <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => loadReview(selectedDate, true)}>
                刷新大盘数据
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<RobotOutlined />}
                loading={aiLoading}
                onClick={() => handleGenerateAI(true)}
              >
                {data.ai_report?.content ? '重新生成 AI 复盘' : '生成 AI 对客复盘'}
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      {/* 二级导航 */}
      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        type="card"
        items={[
          {
            key: 'main',
            label: '📊 盘后大盘复盘 & 对客长卡',
            children: (
              <Row gutter={[16, 16]} align="top">
                <Col xs={24} lg={10}>
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    <ReviewIndexPanel
                      indices={data.indices || []}
                      totalTurnoverYi={data.total_turnover_yi}
                      prevTurnoverYi={data.prev_turnover_yi}
                      diffYi={data.turnover_diff_yi}
                      diffPct={data.turnover_diff_pct}
                    />

                    <Card size="small" title="② 市场情绪与涨跌停梯队">
                      <Row align="middle" gutter={8}>
                        <Col span={10}>
                          <ReactECharts option={gaugeOption} style={{ height: 155 }} />
                        </Col>
                        <Col span={14}>
                          <Tag color="volcano" style={{ marginBottom: 6, whiteSpace: 'normal' }}>
                            {sent.stage || '--'}
                          </Tag>
                          <div style={{ fontSize: 12.5, marginBottom: 4 }}>
                            上涨 <b style={{ color: A_UP_COLOR }}>{breadth.up ?? 0}</b> 家 / 下跌{' '}
                            <b style={{ color: A_DOWN_COLOR }}>{breadth.down ?? 0}</b> 家
                          </div>
                          <Progress
                            percent={100}
                            success={{ percent: upPct, strokeColor: A_UP_COLOR }}
                            strokeColor={A_DOWN_COLOR}
                            showInfo={false}
                            size="small"
                          />
                          <Row gutter={[6, 6]} style={{ marginTop: 6 }}>
                            <Col span={12}>
                              <Statistic title="涨停 / 炸板 / 跌停" value={`${breadth.limit_up ?? 0} / ${breadth.broken ?? 0} / ${breadth.limit_down ?? 0}`} valueStyle={{ fontSize: 13.5 }} />
                            </Col>
                            <Col span={12}>
                              <Statistic title="封板率 / 连板" value={`${breadth.seal_rate_pct ?? '--'}% / ${breadth.max_board ?? 1}板`} valueStyle={{ fontSize: 13.5 }} />
                            </Col>
                            <Col span={24}>
                              <Statistic
                                title="赚钱效应 · 昨涨停今溢价"
                                value={breadth.prev_zt_premium_pct !== null && breadth.prev_zt_premium_pct !== undefined ? `${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%` : '--'}
                                valueStyle={{ fontSize: 15, color: pctColor(breadth.prev_zt_premium_pct) }}
                              />
                            </Col>
                          </Row>
                        </Col>
                      </Row>
                    </Card>

                    <ReviewIndustryPanel mainThemes={data.main_themes || []} topInds={data.industry_top || []} />

                    <Card
                      size="small"
                      title="④ 宽基 ETF 份额资金摘要"
                      extra={
                        <Button size="small" type="link" style={{ padding: 0 }} onClick={() => setActiveTab('etf')}>
                          展开走势图 ↗
                        </Button>
                      }
                    >
                      {etfSum.available ? (
                        <div style={{ fontSize: 12.5, lineHeight: 1.65 }}>
                          <div>
                            最新合计份额（{etfSum.latest_date}）：<b>{etfSum.latest_shares_yi} 亿份</b>
                            {etfSum.latest_diff_yi !== null && etfSum.latest_diff_yi !== undefined && (
                              <Tag color={etfSum.latest_diff_yi >= 0 ? 'red' : 'green'} style={{ marginLeft: 8 }}>
                                较前日 {etfSum.latest_diff_yi >= 0 ? `+${etfSum.latest_diff_yi}` : etfSum.latest_diff_yi} 亿份
                              </Tag>
                            )}
                          </div>
                          <div style={{ color: '#475569', marginTop: 4 }}>{etfSum.summary_text}</div>
                        </div>
                      ) : (
                        <Text type="secondary" style={{ fontSize: 12 }}>宽基 ETF 份额数据加载中或暂未更新</Text>
                      )}
                    </Card>

                    <ReviewLadderPanel ladder={data.ladder || []} />
                  </Space>
                </Col>

                <Col xs={24} lg={14}>
                  <Card bodyStyle={{ padding: '10px 18px 18px' }}>
                    <Tabs
                      defaultActiveKey="card"
                      items={[
                        {
                          key: 'card',
                          label: (
                            <span>
                              <FileImageOutlined /> ① 对客长图汇报卡（大盘核心版）
                            </span>
                          ),
                          children: (
                            <ReviewClientCard
                              data={data}
                              cardTitle={cardTitle}
                              setCardTitle={setCardTitle}
                              authorTag={authorTag}
                              setAuthorTag={setAuthorTag}
                              exportingImg={exportingImg}
                              onExportPng={handleExportPng}
                              onCopyWechat={() => copyText(wechatDraft, '文字版复盘')}
                            />
                          ),
                        },
                        {
                          key: 'text',
                          label: '② 纯文字可编辑底稿',
                          children: (
                            <Space direction="vertical" size={10} style={{ width: '100%' }}>
                              <Alert
                                type="success"
                                showIcon
                                message="已自动汇总大盘指数、较昨日放缩量、情绪涨跌停、主线板块与宽基 ETF 数据，可直接微调后复制"
                                action={
                                  <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => copyText(wechatDraft, '文字版复盘')}>
                                    一键复制
                                  </Button>
                                }
                              />
                              <Input.TextArea
                                rows={16}
                                value={wechatDraft}
                                onChange={(e) => setWechatDraft(e.target.value)}
                                style={{ fontSize: 13.5, lineHeight: 1.7 }}
                              />
                            </Space>
                          ),
                        },
                        {
                          key: 'ai',
                          label: '③ AI 多场景对客写作',
                          children: (
                            <ReviewAiWriter
                              dateStr={data.date}
                              aiReport={data.ai_report}
                              aiLoading={aiLoading}
                              onCopy={copyText}
                            />
                          ),
                        },
                      ]}
                    />
                  </Card>
                </Col>
              </Row>
            ),
          },
          {
            key: 'etf',
            label: '📊 宽基 ETF 资金观察',
            children: <EtfFlowPanel />,
          },
          {
            key: 'news',
            label: (
              <span>
                <GlobalOutlined /> 多源催化资讯池
              </span>
            ),
            children: <ReviewNewsPool />,
          },
        ]}
      />
    </Space>
  );
};
