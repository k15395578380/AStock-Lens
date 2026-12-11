import React, { useEffect, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Row,
  Segmented,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  BellOutlined,
  CalendarOutlined,
  CopyOutlined,
  ReloadOutlined,
  RobotOutlined,
  SendOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';
import { copyTextWithComplianceCheck } from '../utils/cardExport';
import { IpoWeeklyClientCard } from './ipo/IpoWeeklyClientCard';

const { Text } = Typography;

const riskTag = (level: string, label: string) => {
  if (level === 'high') return <Tag color="red">{label}</Tag>;
  if (level === 'medium') return <Tag color="gold">{label}</Tag>;
  return <Tag color="green">{label}</Tag>;
};

const valTag = (status: string, label: string) => {
  if (status === 'green') return <Tag color="success">{label}</Tag>;
  if (status === 'yellow') return <Tag color="warning">{label}</Tag>;
  if (status === 'red') return <Tag color="error">{label}</Tag>;
  return <Tag>{label}</Tag>;
};

const stageTag = (stage: string, label: string) => {
  if (stage === 'apply_today') return <Tag color="blue">{label}</Tag>;
  if (stage === 'pay_today') return <Tag color="volcano">{label}</Tag>;
  if (stage === 'listing_today') return <Tag color="magenta">{label}</Tag>;
  if (stage === 'apply_upcoming' || stage === 'pay_upcoming') return <Tag color="cyan">{label}</Tag>;
  if (stage === 'listing_soon') return <Tag color="purple">{label}</Tag>;
  if (stage === 'listing_tbd') return <Tag color="orange">{label}</Tag>;
  return <Tag color="default">{label}</Tag>;
};

export const IpoRadarPage: React.FC = () => {
  const [ws, setWs] = useState<any>(null);
  const [weekOffset, setWeekOffset] = useState<number | undefined>(undefined);
  const [loading, setLoading] = useState<boolean>(true);
  const [savingCfg, setSavingCfg] = useState<boolean>(false);
  const [pushing, setPushing] = useState<boolean>(false);
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [aiItemsIntro, setAiItemsIntro] = useState<Record<string, { plain_intro?: string; watch_point?: string }>>({});
  const [wechatDraft, setWechatDraft] = useState<string>('');
  const [aiModel, setAiModel] = useState<string>('');

  const loadData = async (offset?: number, force = false) => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (offset !== undefined) params.set('week_offset', String(offset));
      if (force) params.set('force', 'true');
      const qs = params.toString() ? `?${params.toString()}` : '';
      const data = await apiFetch(`/api/ipo-radar${qs}`);
      setWs(data);
      if (typeof data?.week_offset === 'number') {
        setWeekOffset(data.week_offset);
      }
    } catch (e: any) {
      message.error(e?.message || '打新雷达数据加载失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData(undefined, false);
  }, []);

  const handleWeekChange = (val: number) => {
    setWeekOffset(val);
    setAiItemsIntro({});
    setWechatDraft('');
    loadData(val, false);
  };

  const handleToggleAutoPush = async (checked: boolean) => {
    setSavingCfg(true);
    try {
      const res = await apiFetch('/api/ipo-radar/config', {
        method: 'PUT',
        body: JSON.stringify({ auto_sunday_push: checked }),
      });
      setWs((prev: any) => (prev ? { ...prev, config: res.config } : prev));
      message.success(checked ? '已开启周日晚 20:00 自动推送下周打新清单' : '已关闭周日自动推送');
    } catch (e: any) {
      message.error(e?.message || '配置保存失败');
    } finally {
      setSavingCfg(false);
    }
  };

  const handleSendPush = async () => {
    setPushing(true);
    try {
      const res = await apiFetch('/api/ipo-radar/send-push', {
        method: 'POST',
        body: JSON.stringify({ week_offset: weekOffset }),
      });
      message.success(`已推送「${res.week_label}」打新周报至已配置通道`);
      loadData(weekOffset, false);
    } catch (e: any) {
      message.error(e?.message || '打新周报推送失败，请检查系统设置中的邮箱/飞书通道');
    } finally {
      setPushing(false);
    }
  };

  const handleGenerateAi = async () => {
    setAiLoading(true);
    try {
      const res = await apiFetch('/api/ipo-radar/ai-digest', {
        method: 'POST',
        body: JSON.stringify({ week_offset: weekOffset }),
      });
      setAiItemsIntro(res.items_intro || {});
      setWechatDraft(res.wechat_draft || '');
      setAiModel(res.model || '');
      if (res.compliance && !res.compliance.passed) {
        message.warning('AI 底稿检测到潜在合规敏感词，请检查后再发送');
      } else {
        message.success('已生成主营白话翻译与合规微信提醒底稿');
      }
    } catch (e: any) {
      message.error(e?.message || 'AI 生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const thermo = ws?.thermometer || {};
  const counts = ws?.summary_counts || {};
  const todayAlerts: any[] = ws?.today_alerts || [];
  const sourcesStatus = ws?.sources_status || {};
  const cfg = ws?.config || {};

  const aColumns = [
    {
      title: '新股 / 板块 / 代码',
      key: 'name',
      width: 165,
      render: (_: any, r: any) => (
        <div>
          <Space size={4} wrap>
            <b>{r.name}</b>
            <Tag bordered={false} color={r.board === '北交所' ? 'gold' : r.board === '科创板' ? 'purple' : r.board === '创业板' ? 'cyan' : 'blue'} style={{ fontSize: 11, marginInlineEnd: 0 }}>{r.board}</Tag>
          </Space>
          <div style={{ fontSize: 11.5, color: '#64748B', marginTop: 2 }}>
            申购 {r.apply_code || r.code} · 代码 {r.code}
          </div>
        </div>
      ),
    },
    {
      title: '所属行业与主营简介',
      key: 'industry_biz',
      width: 245,
      render: (_: any, r: any) => (
        <div>
          <Tag color="geekblue" bordered={false} style={{ fontSize: 11, marginBottom: 3 }}>
            {r.industry || '制造业 / 综合'}
          </Tag>
          <div style={{ fontSize: 12, color: '#334155', lineHeight: 1.45 }}>
            {aiItemsIntro[r.code]?.plain_intro || r.main_business || '主营业务待披露'}
          </div>
          {aiItemsIntro[r.code]?.watch_point && (
            <div style={{ fontSize: 11, color: '#1D4ED8', marginTop: 2 }}>
              看点：{aiItemsIntro[r.code].watch_point}
            </div>
          )}
        </div>
      ),
    },
    {
      title: '状态',
      key: 'stage',
      width: 105,
      render: (_: any, r: any) => stageTag(r.stage, r.stage_label),
    },
    {
      title: '发行价',
      dataIndex: 'issue_price',
      width: 90,
      render: (v: any) => (v ? <b>¥{v}</b> : <Text type="secondary">待定价</Text>),
    },
    {
      title: '发行PE vs 行业PE（折溢价灯）',
      key: 'pe',
      width: 210,
      render: (_: any, r: any) => (
        <div>
          <div style={{ fontSize: 12, marginBottom: 3 }}>
            发行 <b>{r.issue_pe ?? '--'}x</b> / 行业 {r.industry_pe ?? '--'}x
          </div>
          {valTag(r.val_status, r.val_label)}
        </div>
      ),
    },
    {
      title: '白盒破发风险',
      key: 'risk',
      width: 150,
      render: (_: any, r: any) => (
        <div>
          {riskTag(r.risk_level, r.risk_label)}
          {(r.risk_reasons || []).length > 0 && (
            <div style={{ fontSize: 11, color: '#64748B', marginTop: 2 }}>
              {r.risk_reasons[0]}
            </div>
          )}
        </div>
      ),
    },
    {
      title: '关键日期（申购 / 缴款 / 上市）',
      key: 'dates',
      width: 185,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          <div>申购：{r.apply_date || '--'}</div>
          <div style={{ color: '#B45309' }}>缴款：{r.pay_date || '--'}</div>
          <div style={{ color: '#64748B' }}>上市：{r.listing_date || '待定'}</div>
        </div>
      ),
    },
    {
      title: '账户权限与资金门槛（白话）',
      dataIndex: 'account_rule',
      render: (v: string) => <span style={{ fontSize: 12 }}>{v}</span>,
    },
  ];

  const kzzColumns = [
    {
      title: '可转债 / 申购代码',
      key: 'name',
      width: 170,
      render: (_: any, r: any) => (
        <div>
          <b>{r.name}</b>
          <div style={{ fontSize: 12, color: '#64748B' }}>
            申购 {r.apply_code} · 正股 {r.stock_name}({r.stock_code})
          </div>
        </div>
      ),
    },
    {
      title: '状态',
      key: 'stage',
      width: 96,
      render: (_: any, r: any) => stageTag(r.stage, r.stage_label),
    },
    {
      title: '信用评级',
      dataIndex: 'rating',
      width: 90,
      render: (v: string) => <Tag color="blue">{v || '待披露'}</Tag>,
    },
    {
      title: '发行规模(亿)',
      dataIndex: 'issue_scale_yi',
      width: 110,
      render: (v: any) => (v ? `${v} 亿` : '--'),
    },
    {
      title: '转股价值 / 溢价率',
      key: 'tv',
      width: 140,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12 }}>
          <div>价值：{r.transfer_value ?? '--'}</div>
          <div style={{ color: '#64748B' }}>
            溢价：{r.premium_pct !== null && r.premium_pct !== undefined ? `${r.premium_pct}%` : '--'}
          </div>
        </div>
      ),
    },
    {
      title: '风险定性',
      key: 'risk',
      width: 165,
      render: (_: any, r: any) => riskTag(r.risk_level, r.risk_label),
    },
    {
      title: '申购 / 缴款 / 上市',
      key: 'dates',
      width: 170,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          <div>申购：{r.apply_date || '--'}</div>
          <div style={{ color: '#B45309' }}>缴款：{r.pay_date || '--'}</div>
          <div style={{ color: '#64748B' }}>上市：{r.listing_date || '待定'}</div>
        </div>
      ),
    },
  ];

  const hkColumns = [
    {
      title: '港股新股',
      key: 'name',
      width: 180,
      render: (_: any, r: any) => (
        <div>
          <b>{r.name}</b>
          <div style={{ fontSize: 12, color: '#64748B' }}>{r.canonical}</div>
        </div>
      ),
    },
    {
      title: '状态',
      key: 'stage',
      width: 110,
      render: (_: any, r: any) => stageTag(r.stage, r.stage_label),
    },
    {
      title: '招股价 (HK$)',
      dataIndex: 'price_range_hkd',
      width: 130,
      render: (v: string) => <b>{v}</b>,
    },
    {
      title: '招股数 (股)',
      dataIndex: 'offer_shares',
      width: 130,
    },
    {
      title: '募资额 (港元)',
      dataIndex: 'raise_hkd',
      width: 130,
    },
    {
      title: '招股日 / 上市日',
      key: 'dates',
      width: 160,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          <div>招股：{r.apply_date || '--'}</div>
          <div style={{ color: '#64748B' }}>上市：{r.listing_date || '待定'}</div>
        </div>
      ),
    },
    {
      title: '参与提示',
      dataIndex: 'account_rule',
      render: (v: string) => <span style={{ fontSize: 12 }}>{v}</span>,
    },
  ];

  const sourceDot = (label: string, st: string) => {
    const ok = st === 'ok';
    return (
      <Badge
        status={ok ? 'success' : st === 'empty' ? 'warning' : 'error'}
        text={<span style={{ fontSize: 12, color: '#475569' }}>{label}</span>}
      />
    );
  };

  return (
    <Spin spinning={loading && !ws} tip="正在并发拉取 A股/北交所/可转债/港股 打新数据...">
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        {/* 顶部控制栏 */}
        <Card bodyStyle={{ padding: '12px 16px' }}>
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 10,
            }}
          >
            <Space wrap size={10}>
              <Segmented
                value={weekOffset ?? 0}
                onChange={(v) => handleWeekChange(Number(v))}
                options={[
                  { label: '本周打新', value: 0 },
                  { label: '下周预览', value: 1 },
                ]}
              />
              <Tag icon={<CalendarOutlined />} color="blue" style={{ marginInlineEnd: 0 }}>
                {ws?.week_label || '加载中...'}
              </Tag>
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={loading}
                onClick={() => loadData(weekOffset, true)}
              >
                刷新实盘
              </Button>
            </Space>

            <Space wrap size={12}>
              <Space size={6}>
                <BellOutlined style={{ color: '#1D4ED8' }} />
                <Text style={{ fontSize: 12.5 }}>周日 20:00 自动推送</Text>
                <Switch
                  size="small"
                  checked={Boolean(cfg.auto_sunday_push)}
                  loading={savingCfg}
                  onChange={handleToggleAutoPush}
                />
              </Space>
              <Button
                size="small"
                icon={<SendOutlined />}
                loading={pushing}
                onClick={handleSendPush}
              >
                立即推送测试
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<RobotOutlined />}
                loading={aiLoading}
                onClick={handleGenerateAi}
              >
                AI 生成白话与微信提醒
              </Button>
            </Space>
          </div>
        </Card>

        {/* 今日申购 / 缴款紧急提醒 */}
        {todayAlerts.length > 0 && (
          <Alert
            type="warning"
            showIcon
            message={
              <b>
                今日共有 {todayAlerts.length} 项打新/中签缴款节点（盘前速递已同步挂载提醒）
              </b>
            }
            description={
              <Space direction="vertical" size={4} style={{ width: '100%', marginTop: 4 }}>
                {todayAlerts.map((a, idx) => (
                  <div key={idx} style={{ fontSize: 12.5 }}>
                    <Tag color={a.kind === 'pay' ? 'volcano' : 'blue'}>{a.tag}</Tag>
                    <b>{a.name}</b>（{a.code}）— {a.detail}
                  </div>
                ))}
              </Space>
            }
          />
        )}

        {/* 近30日打新温度计 KPI + 数据源健康度 */}
        <Row gutter={[12, 12]}>
          <Col xs={12} md={6}>
            <Card size="small">
              <Text type="secondary" style={{ fontSize: 12 }}>目标周排期统计</Text>
              <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
                A股 {counts.week_a_apply ?? 0} · 转债 {counts.week_kzz_apply ?? 0} · 港股 {counts.week_hk_apply ?? 0}
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                中签缴款节点：{counts.week_a_pay ?? 0} 项
              </Text>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card size="small">
              <Text type="secondary" style={{ fontSize: 12 }}>近 30 日 A 股首日破发率</Text>
              <div
                style={{
                  fontSize: 22,
                  fontWeight: 700,
                  marginTop: 2,
                  color:
                    thermo.break_rate_pct !== null && thermo.break_rate_pct > 20
                      ? '#15803D'
                      : '#DC2626',
                }}
              >
                {thermo.break_rate_pct !== null && thermo.break_rate_pct !== undefined
                  ? `${thermo.break_rate_pct}%`
                  : '--'}
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                样本 {thermo.sample_count ?? 0} 只 · 破发 {thermo.break_count ?? 0} 只
              </Text>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card size="small">
              <Text type="secondary" style={{ fontSize: 12 }}>首日涨幅中位数 / 单签盈利</Text>
              <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4, color: '#DC2626' }}>
                {thermo.median_first_day_pct !== null && thermo.median_first_day_pct !== undefined
                  ? `${thermo.median_first_day_pct > 0 ? '+' : ''}${thermo.median_first_day_pct}%`
                  : '--'}
                <span style={{ fontSize: 13, color: '#475569', fontWeight: 500, marginLeft: 8 }}>
                  {thermo.median_profit_yuan ? `¥${Number(thermo.median_profit_yuan).toLocaleString()}` : ''}
                </span>
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                水温：{thermo.temp_label || '客观统计中'}
              </Text>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card size="small">
              <Text type="secondary" style={{ fontSize: 12 }}>东财四通道数据源健康度</Text>
              <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                {sourceDot('沪深新股', sourcesStatus.a_hs)}
                {sourceDot('北交所', sourcesStatus.a_bj)}
                {sourceDot('可转债', sourcesStatus.kzz)}
                {sourceDot('港股IPO', sourcesStatus.hk)}
              </div>
              <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: 4 }}>
                更新：{ws?.updated_at || '--'}
              </Text>
            </Card>
          </Col>
        </Row>

        {/* 主体 Tabs */}
        <Card bodyStyle={{ padding: '8px 18px 18px' }}>
          <Tabs
            defaultActiveKey="calendar_card"
            items={[
              {
                key: 'calendar_card',
                label: '① 周度周历 & 三模板对客卡',
                children: (
                  <Row gutter={[16, 16]}>
                    <Col xs={24} lg={14}>
                      <IpoWeeklyClientCard ws={ws} aiItemsIntro={aiItemsIntro} />
                    </Col>
                    <Col xs={24} lg={10}>
                      <Space direction="vertical" size={12} style={{ width: '100%' }}>
                        <Card
                          size="small"
                          title="📱 合规对客微信提醒底稿（点击顶部 AI 按钮生成）"
                          extra={
                            <Button
                              size="small"
                              type="primary"
                              icon={<CopyOutlined />}
                              disabled={!wechatDraft}
                              onClick={() => copyTextWithComplianceCheck(wechatDraft, '每周打新微信提醒')}
                            >
                              一键复制
                            </Button>
                          }
                        >
                          {wechatDraft ? (
                            <Space direction="vertical" size={6} style={{ width: '100%' }}>
                              {aiModel && (
                                <Text type="secondary" style={{ fontSize: 11.5 }}>
                                  生成模型：{aiModel} · 已过证券合规词检测
                                </Text>
                              )}
                              <Input.TextArea
                                rows={14}
                                value={wechatDraft}
                                onChange={(e) => setWechatDraft(e.target.value)}
                                style={{ fontSize: 13, lineHeight: 1.65 }}
                              />
                            </Space>
                          ) : (
                            <Empty
                              image={Empty.PRESENTED_IMAGE_SIMPLE}
                              description="点击右上角「AI 生成白话与微信提醒」，自动为本周新股补齐 1 句话主营白话 + 合规群发底稿"
                            />
                          )}
                        </Card>

                        <Card size="small" title="🔥 近期已上市 A 股新股首日表现（实证参考）">
                          {(thermo.recent_listed || []).length > 0 ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                              {(thermo.recent_listed || []).slice(0, 8).map((r: any) => (
                                <div
                                  key={r.code}
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    fontSize: 12.5,
                                    padding: '4px 0',
                                    borderBottom: '1px dashed #E2E8F0',
                                  }}
                                >
                                  <span>
                                    <b>{r.name}</b>{' '}
                                    <Text type="secondary" style={{ fontSize: 11.5 }}>
                                      {r.board} · {r.listing_date}
                                    </Text>
                                  </span>
                                  <span>
                                    <b
                                      style={{
                                        color: (r.first_day_pct ?? 0) >= 0 ? '#DC2626' : '#15803D',
                                      }}
                                    >
                                      {(r.first_day_pct ?? 0) >= 0 ? '+' : ''}
                                      {r.first_day_pct}%
                                    </b>
                                    {r.profit_per_lot ? (
                                      <Text type="secondary" style={{ fontSize: 11.5, marginLeft: 8 }}>
                                        ¥{Number(r.profit_per_lot).toLocaleString()}
                                      </Text>
                                    ) : null}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无近期上市样本" />
                          )}
                        </Card>
                      </Space>
                    </Col>
                  </Row>
                ),
              },
              {
                key: 'a_ipos',
                label: `② A股新股白盒明细（${(ws?.a_ipos || []).length}）`,
                children: (
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={{ pageSize: 12 }}
                    scroll={{ x: 1280 }}
                    columns={aColumns}
                    dataSource={ws?.a_ipos || []}
                  />
                ),
              },
              {
                key: 'kzz',
                label: `③ 可转债打新（${(ws?.kzz_items || []).length}）`,
                children: (
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={{ pageSize: 12 }}
                    scroll={{ x: 960 }}
                    columns={kzzColumns}
                    dataSource={ws?.kzz_items || []}
                  />
                ),
              },
              {
                key: 'hk_ipos',
                label: `④ 港股打新（${(ws?.hk_ipos || []).length}）`,
                children: (
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={{ pageSize: 12 }}
                    scroll={{ x: 960 }}
                    columns={hkColumns}
                    dataSource={ws?.hk_ipos || []}
                  />
                ),
              },
            ]}
          />
        </Card>
      </Space>
    </Spin>
  );
};
