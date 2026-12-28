import React, { useEffect, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Modal,
  Result,
  Row,
  Segmented,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import {
  BellOutlined,
  CalendarOutlined,
  CopyOutlined,
  IdcardOutlined,
  ReloadOutlined,
  RobotOutlined,
  SendOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';
import { useAccessMode } from '../utils/accessMode';
import { copyTextWithComplianceCheck } from '../utils/cardExport';
import { recordOpsAction } from '../utils/dailyOpsStore';
import { BseIpoCalculator } from './ipo/BseIpoCalculator';
import { IpoSingleStockCard, IpoWeeklyClientCard } from './ipo/IpoWeeklyClientCard';

const { Text } = Typography;

const riskTag = (level: string, label: string) => {
  if (level === 'high') return <Tag color="red">{label}</Tag>;
  if (level === 'medium') return <Tag color="gold">{label}</Tag>;
  if (level === 'unknown') return <Tag color="default">{label}</Tag>;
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
  const { isClientView } = useAccessMode();
  const [ws, setWs] = useState<any>(null);
  const [weekOffset, setWeekOffset] = useState<number | undefined>(undefined);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string>('');
  const [savingCfg, setSavingCfg] = useState<boolean>(false);
  const [pushing, setPushing] = useState<boolean>(false);

  // 高净值话术优先 & AI 按需增强
  const [clientTier, setClientTier] = useState<string>('hnw');
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [aiItemsIntro, setAiItemsIntro] = useState<Record<string, { plain_intro?: string; watch_point?: string }>>({});
  const [tierDrafts, setTierDrafts] = useState<Record<string, string>>({});
  const [aiModel, setAiModel] = useState<string>('');

  // 单股 1 分钟对客卡弹窗
  const [singleCardItem, setSingleCardItem] = useState<any>(null);

  // 北交所打新资金计算器
  const [bseBudgetWan, setBseBudgetWan] = useState<number>(100);
  const [bsePlan, setBsePlan] = useState<any>(null);
  const [bseCalcLoading, setBseCalcLoading] = useState<boolean>(false);

  const loadData = async (offset?: number, force = false, budget = bseBudgetWan) => {
    setLoading(true);
    setLoadError('');
    try {
      const params = new URLSearchParams();
      if (offset !== undefined) params.set('week_offset', String(offset));
      if (force) params.set('force', 'true');
      params.set('bse_budget_wan', String(budget));
      const qs = params.toString() ? `?${params.toString()}` : '';
      const data = await apiFetch(`/api/ipo-radar${qs}`);
      setWs(data);
      setBsePlan(data?.bse_cash_plan || null);
      setTierDrafts(data?.tiered_wechat_drafts || {});
      setLoadError('');
      if (typeof data?.week_offset === 'number') {
        setWeekOffset(data.week_offset);
      }
    } catch (e: any) {
      const msg = e?.message || '打新雷达数据加载失败';
      setLoadError(msg);
      message.error(msg);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData(undefined, false, 100);
  }, []);

  const handleWeekChange = (val: number) => {
    setWeekOffset(val);
    setAiItemsIntro({});
    setAiModel('');
    loadData(val, false, bseBudgetWan);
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
      loadData(weekOffset, false, bseBudgetWan);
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
        body: JSON.stringify({ week_offset: weekOffset, client_tier: clientTier }),
      });
      setAiItemsIntro(res.items_intro || {});
      if (res.wechat_draft) {
        setTierDrafts((prev) => ({ ...prev, [clientTier]: res.wechat_draft }));
      }
      setAiModel(res.model || '');
      if (res.compliance && !res.compliance.passed) {
        message.warning('AI 底稿检测到潜在合规敏感词，请检查后再发送');
      } else {
        message.success('已用 AI 升级主营白话与当前客群合规话术');
      }
    } catch (e: any) {
      message.error(e?.message || 'AI 生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const handleRecalcBse = async (nextBudget: number) => {
    const cleanBudget = Math.max(1, Number(nextBudget || 100));
    setBseBudgetWan(cleanBudget);
    setBseCalcLoading(true);
    try {
      const res = await apiFetch('/api/ipo-radar/bse-calculator', {
        method: 'POST',
        body: JSON.stringify({ budget_wan: cleanBudget, week_offset: weekOffset }),
      });
      if (res?.bse_cash_plan) {
        setBsePlan(res.bse_cash_plan);
      }
      if (res?.hnw_wechat_draft) {
        setTierDrafts((prev) => ({ ...prev, hnw: res.hnw_wechat_draft }));
      }
      recordOpsAction({ milestone: 'ipo', label: `北交${cleanBudget}万冻资测算` });
    } catch (e: any) {
      message.error(e?.message || '北交所资金测算失败');
    } finally {
      setBseCalcLoading(false);
    }
  };

  const thermo = ws?.thermometer || {};
  const counts = ws?.summary_counts || {};
  const simLedger = ws?.sim_ledger || {};
  const listingRhythm = ws?.listing_rhythm || {};
  const todayAlerts: any[] = ws?.today_alerts || [];
  const sourcesStatus = ws?.sources_status || {};
  const cfg = ws?.config || {};
  const tierMeta = ws?.client_tier_meta || {};
  const currentDraft = tierDrafts[clientTier] || '';

  const aColumns = [
    {
      title: '新股 / 板块 / 代码',
      key: 'name',
      width: 165,
      render: (_: any, r: any) => (
        <div>
          <Space size={4} wrap>
            <b>{r.name}</b>
            <Tag
              bordered={false}
              color={
                r.board === '北交所'
                  ? 'gold'
                  : r.board === '科创板'
                    ? 'purple'
                    : r.board === '创业板'
                      ? 'cyan'
                      : 'blue'
              }
              style={{ fontSize: 11, marginInlineEnd: 0 }}
            >
              {r.board}
            </Tag>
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
      width: 230,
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
      width: 98,
      render: (_: any, r: any) => stageTag(r.stage, r.stage_label),
    },
    {
      title: '发行价 / 单签缴款 / 盘子',
      key: 'price_lot',
      width: 155,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.5 }}>
          <div>{r.issue_price ? <b>¥{r.issue_price}</b> : <Text type="secondary">待定价</Text>}</div>
          {r.lot_cost_yuan ? (
            <div style={{ color: '#475569' }}>
              单签约 <b>¥{Number(r.lot_cost_yuan).toLocaleString()}</b>（{r.lot_shares}股）
            </div>
          ) : null}
          {r.scale_tag ? (
            <Tag bordered={false} style={{ fontSize: 10.5, marginTop: 2 }}>
              {r.scale_tag}
            </Tag>
          ) : null}
        </div>
      ),
    },
    {
      title: '发行PE vs 行业PE',
      key: 'pe',
      width: 195,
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
      title: isClientView ? '破发排雷评估' : '白盒破发排雷 2.0',
      key: 'risk',
      width: 195,
      render: (_: any, r: any) => (
        <div>
          {riskTag(r.risk_level, r.risk_label)}
          {(r.profile_tags || []).length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 3, marginTop: 4 }}>
              {(r.profile_tags || []).slice(0, 3).map((t: string) => (
                <Tag key={t} bordered={false} style={{ fontSize: 10.5, marginInlineEnd: 0, lineHeight: '17px' }}>
                  {t}
                </Tag>
              ))}
            </div>
          )}
          {(r.risk_reasons || []).length > 0 && (
            <div style={{ fontSize: 11, color: '#64748B', marginTop: 2 }}>{r.risk_reasons[0]}</div>
          )}
        </div>
      ),
    },
    {
      title: '申购 / 缴款 / 上市',
      key: 'dates',
      width: 165,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          <div>申购：{r.apply_date || '--'}</div>
          <div style={{ color: '#B45309' }}>缴款：{r.pay_date || '--'}</div>
          <div style={{ color: '#64748B' }}>上市：{r.listing_date || '待定'}</div>
        </div>
      ),
    },
    {
      title: isClientView ? '新股速览' : '对客单股卡',
      key: 'action',
      width: 96,
      fixed: 'right' as const,
      render: (_: any, r: any) => (
        <Button size="small" icon={<IdcardOutlined />} onClick={() => setSingleCardItem(r)}>
          {isClientView ? '速览' : '单股卡'}
        </Button>
      ),
    },
  ];

  const kzzColumns = [
    {
      title: '可转债 / 申购代码 / 正股',
      key: 'name',
      width: 175,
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
      title: '评级 / 规模',
      key: 'rating_scale',
      width: 115,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12 }}>
          <Tag color="blue">{r.rating || '待披露'}</Tag>
          <div style={{ color: '#64748B', marginTop: 2 }}>
            {r.issue_scale_yi ? `${r.issue_scale_yi} 亿` : '--'}
          </div>
        </div>
      ),
    },
    {
      title: '转股价值 / 溢价率',
      key: 'tv',
      width: 135,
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
      title: '老股东抢权配售测算',
      key: 'rights',
      width: 235,
      render: (_: any, r: any) => {
        const ro = r.rights_offering || {};
        if (!ro.available) return <Text type="secondary" style={{ fontSize: 12 }}>待披露配售率</Text>;
        return (
          <div style={{ fontSize: 12, lineHeight: 1.5 }}>
            <div>
              <Tag color={ro.is_window_open ? 'green' : 'default'} style={{ fontSize: 10.5 }}>
                登记日 {ro.equity_record_date || '--'}
              </Tag>
              <b>百元含权 {ro.rights_pct_per_100}%</b>
            </div>
            <div style={{ color: '#334155' }}>
              配1手需 <b>{ro.shares_for_1_lot}股</b>（约 ¥{Number(ro.cost_for_1_lot_yuan || 0).toLocaleString()}）
            </div>
            <Tooltip title={ro.market_rule}>
              <div style={{ color: '#1D4ED8', fontSize: 11.5 }}>
                中性安全垫约 {ro.est_safety_cushion_pct}%（按20%首日溢价估）
              </div>
            </Tooltip>
          </div>
        );
      },
    },
    {
      title: '精细分层与画像',
      key: 'risk',
      width: 195,
      render: (_: any, r: any) => (
        <div>
          {riskTag(r.risk_level, r.risk_label)}
          {(r.profile_tags || []).length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 3, marginTop: 4 }}>
              {(r.profile_tags || []).slice(0, 3).map((t: string) => (
                <Tag key={t} bordered={false} style={{ fontSize: 10.5, marginInlineEnd: 0, lineHeight: '17px' }}>
                  {t}
                </Tag>
              ))}
            </div>
          )}
        </div>
      ),
    },
    {
      title: '申购 / 缴款 / 上市',
      key: 'dates',
      width: 160,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          <div>申购：{r.apply_date || '--'}</div>
          <div style={{ color: '#B45309' }}>缴款：{r.pay_date || '--'}</div>
          <div style={{ color: '#64748B' }}>上市：{r.listing_date || '待定'}</div>
        </div>
      ),
    },
  ];

  const bsePlanColumns = [
    {
      title: '北交所新股',
      key: 'name',
      width: 150,
      render: (_: any, r: any) => (
        <div>
          <b>{r.name}</b>
          <div style={{ fontSize: 11.5, color: '#64748B' }}>
            {r.code} · 发行价 {r.issue_price ? `¥${r.issue_price}` : '待定'}
          </div>
          {r.online_issue_wan_shares ? (
            <div style={{ fontSize: 11, color: '#64748B' }}>
              网上发行约 {r.online_issue_wan_shares} 万股
            </div>
          ) : null}
        </div>
      ),
    },
    {
      title: '中100股最少需冻资金（区间）',
      key: 'min100',
      width: 235,
      render: (_: any, r: any) => (
        <Tooltip title={r.min_cash_formula_note}>
          <div style={{ fontSize: 12, lineHeight: 1.5 }}>
            {r.threshold_mode === 'pending_price' ? (
              <div>
                <Tag color="default">发行价待披露 · 暂不测算</Tag>
              </div>
            ) : r.threshold_mode === 'fractional_cap' ? (
              <div>
                <Tag color="volcano">小盘顶格封顶 · 全员拼碎股</Tag>
                <div style={{ fontSize: 12, color: '#DC2626', fontWeight: 600, marginTop: 2 }}>
                  单户顶格约 {r.top_cash_wan ?? '--'} 万
                </div>
              </div>
            ) : (
              <div>
                <b style={{ fontSize: 14, color: '#DC2626' }}>
                  {r.min_cash_100_wan ? `约 ${r.min_cash_100_wan} 万` : '--'}
                </b>
                {r.min_cash_100_low_wan && r.min_cash_100_high_wan ? (
                  <span style={{ fontSize: 11.5, color: '#64748B', marginLeft: 5 }}>
                    ({r.min_cash_100_low_wan}~{r.min_cash_100_high_wan}万)
                  </span>
                ) : null}
              </div>
            )}
            <div style={{ fontSize: 11, color: '#64748B' }}>
              {r.ref_100share_source}
              {r.est_100_profit_yuan ? ` · 100股参考盈利约¥${Number(r.est_100_profit_yuan).toLocaleString()}` : ''}
            </div>
          </div>
        </Tooltip>
      ),
    },
    {
      title: '稳100冲200 / 稳200股门槛',
      key: 'tiers',
      width: 195,
      render: (_: any, r: any) => {
        if (r.threshold_mode === 'pending_price') {
          return <Text type="secondary" style={{ fontSize: 12 }}>待发行价公布</Text>;
        }
        if (r.threshold_mode === 'fractional_cap') {
          return <Text type="secondary" style={{ fontSize: 12 }}>无200股档位（顶格拼100股碎股）</Text>;
        }
        return (
          <div style={{ fontSize: 12, lineHeight: 1.55 }}>
            <div>
              稳100冲200：<b>{r.cash_100_plus_wan ? `约 ${r.cash_100_plus_wan} 万` : '超顶格上限'}</b>
            </div>
            <div style={{ color: '#475569' }}>
              稳拿200股：<b>{r.cash_200_wan ? `约 ${r.cash_200_wan} 万` : '超顶格上限'}</b>
            </div>
          </div>
        );
      },
    },
    {
      title: '冻资日历（占款天数）',
      key: 'window',
      width: 170,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.5 }}>
          <div>申购：{r.apply_label || r.apply_date}</div>
          <div style={{ color: '#15803D' }}>
            解冻：{r.unfreeze_label || r.unfreeze_date}（占 {r.freeze_days} 天）
          </div>
        </div>
      ),
    },
    {
      title: `按 ${bsePlan?.budget_wan ?? bseBudgetWan} 万预算估算`,
      key: 'allot',
      width: 205,
      render: (_: any, r: any) => (
        <div style={{ fontSize: 12, lineHeight: 1.5 }}>
          <div>
            {r.est_allot_shares !== null && r.est_allot_shares !== undefined ? (
              <Tag color={r.est_allot_shares >= 100 ? 'green' : 'orange'}>
                参考 {r.est_allot_shares} 股
              </Tag>
            ) : (
              <Tag>待测算</Tag>
            )}
            {r.est_profit_yuan ? (
              <b style={{ color: '#DC2626', fontSize: 11.5 }}>
                约¥{Number(r.est_profit_yuan).toLocaleString()}
              </b>
            ) : null}
          </div>
          <div style={{ color: '#475569', fontSize: 11.5, marginTop: 2 }}>{r.allot_hint}</div>
        </div>
      ),
    },
    {
      title: '解冻资金衔接提示',
      dataIndex: 'reverse_repo_tip',
      render: (v: string) => <span style={{ fontSize: 12, color: '#1D4ED8' }}>{v}</span>,
    },
  ];

  const rhythmColumns = [
    { title: '板块', dataIndex: 'board', width: 110, render: (v: string) => <b>{v}</b> },
    { title: '近期样本', dataIndex: 'sample_count', width: 90, render: (v: number) => `${v} 只` },
    {
      title: '首日破发率',
      dataIndex: 'break_rate_pct',
      width: 110,
      render: (v: any) => (v !== null && v !== undefined ? `${v}%` : '--'),
    },
    {
      title: '首日涨幅中位数',
      dataIndex: 'median_first_day_pct',
      width: 130,
      render: (v: any) =>
        v !== null && v !== undefined ? (
          <b style={{ color: v >= 0 ? '#DC2626' : '#15803D' }}>
            {v >= 0 ? '+' : ''}
            {v}%
          </b>
        ) : (
          '--'
        ),
    },
    {
      title: '首日翻倍占比 (≥100%)',
      dataIndex: 'over_100_rate_pct',
      width: 160,
      render: (v: any) => (v !== null && v !== undefined ? `${v}%` : '--'),
    },
    {
      title: '高开低走比例',
      dataIndex: 'fade_from_open_rate_pct',
      width: 130,
      render: (v: any) => (v !== null && v !== undefined ? `${v}%` : '样本补充中'),
    },
    {
      title: '单签盈利中位数',
      dataIndex: 'median_profit_yuan',
      render: (v: any) => (v ? `¥${Number(v).toLocaleString()}` : '--'),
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

  if (!ws && !loading) {
    return (
      <Card style={{ marginTop: 12 }}>
        <Result
          status="warning"
          title="打新雷达数据暂未加载成功"
          subTitle={loadError || '后端连接暂时中断或响应超时，请点击下方按钮重试。'}
          extra={
            <Button type="primary" icon={<ReloadOutlined />} onClick={() => loadData(weekOffset, false)}>
              重新加载
            </Button>
          }
        />
      </Card>
    );
  }

  return (
    <Spin spinning={loading && !ws} tip="正在并发拉取 A股/北交所/可转债 打新数据...">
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
                {isClientView ? '刷新数据' : '刷新实盘'}
              </Button>
            </Space>

            {isClientView ? (
              <Text type="secondary" style={{ fontSize: 12 }}>
                更新于 {ws?.updated_at || '--'}
              </Text>
            ) : (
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
                  AI 增强白话与当前群话术
                </Button>
              </Space>
            )}
          </div>
        </Card>

        {/* 数据源异常强告警（防止单通道故障导致漏股却看似正常） */}
        {(() => {
          const channelLabels: Array<[string, string]> = [
            ['a_hs', '沪深新股'],
            ['a_bj', '北交所新股'],
            ['kzz', '可转债'],
          ];
          const badChannels = channelLabels.filter(
            ([k]) => sourcesStatus[k] && sourcesStatus[k] !== 'ok',
          );
          if (badChannels.length === 0) return null;
          if (isClientView) {
            return (
              <Alert
                type="warning"
                showIcon
                message={
                  <span>
                    部分打新排期同步延迟（{badChannels.map(([, label]) => label).join('、')}），请稍后重试
                  </span>
                }
                action={
                  <Button size="small" onClick={() => loadData(weekOffset, true)}>
                    重新同步
                  </Button>
                }
              />
            );
          }
          return (
            <Alert
              type="error"
              showIcon
              message={
                <b>
                  打新数据源部分通道异常，当前排期可能不完整（受影响通道：
                  {badChannels.map(([, label]) => label).join('、')}）
                </b>
              }
              description={
                <Space direction="vertical" size={2} style={{ width: '100%', marginTop: 2 }}>
                  {badChannels.map(([k, label]) => (
                    <div key={k} style={{ fontSize: 12 }}>
                      • <b>{label}</b>：{String(sourcesStatus[k])}
                    </div>
                  ))}
                </Space>
              }
              action={
                <Button size="small" danger onClick={() => loadData(weekOffset, true)}>
                  立即重试
                </Button>
              }
            />
          );
        })()}

        {/* 今日申购 / 缴款 / 上市紧急提醒 */}
        {todayAlerts.length > 0 && (
          <Alert
            type="warning"
            showIcon
            message={
              <b>
                {isClientView
                  ? `今日打新与中签缴款提醒（共 ${todayAlerts.length} 项）`
                  : `今日共有 ${todayAlerts.length} 项打新 / 中签缴款 / 上市节点（盘前速递已同步挂载提醒）`}
              </b>
            }
            description={
              <Space direction="vertical" size={4} style={{ width: '100%', marginTop: 4 }}>
                {todayAlerts.map((a, idx) => (
                  <div key={idx} style={{ fontSize: 12.5 }}>
                    <Tag color={a.kind === 'pay' ? 'volcano' : a.kind === 'listing' ? 'purple' : 'blue'}>
                      {a.tag}
                    </Tag>
                    <b>{a.name}</b>（{a.code}）— {a.detail}
                  </div>
                ))}
              </Space>
            }
          />
        )}

        {/* 顶部 4 格 KPI */}
        <Row gutter={[12, 12]}>
          <Col xs={12} md={6}>
            <Card size="small">
              <Text type="secondary" style={{ fontSize: 12 }}>
                {isClientView
                  ? weekOffset === 1
                    ? '下周打新预告'
                    : '本周打新日历'
                  : '目标周排期（全生命周期）'}
              </Text>
              <div style={{ fontSize: 19, fontWeight: 700, marginTop: 4 }}>
                A股 {counts.week_a_apply ?? 0} · 转债 {counts.week_kzz_apply ?? 0}
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                缴款 {(counts.week_a_pay ?? 0) + (counts.week_kzz_pay ?? 0)} 项 · 转债上市{' '}
                {counts.week_kzz_listing ?? 0} · 抢权窗 {counts.rights_window_count ?? 0}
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
                样本 {thermo.sample_count ?? 0} 只 · {thermo.temp_label || '客观统计中'}
              </Text>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card size="small">
              <Tooltip title={simLedger.formula_note}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {isClientView
                    ? `近期新股单签参考收益（近${simLedger.sample_count ?? 0}只）`
                    : `白盒模拟打新账本（近${simLedger.sample_count ?? 0}只）`}
                </Text>
              </Tooltip>
              <div style={{ fontSize: 18, fontWeight: 700, marginTop: 4, color: '#DC2626' }}>
                最高 {simLedger.max_profit_yuan ? `¥${Number(simLedger.max_profit_yuan).toLocaleString()}` : '--'}
                {simLedger.max_profit_name ? (
                  <span style={{ fontSize: 12, color: '#475569', fontWeight: 500, marginLeft: 6 }}>
                    ({simLedger.max_profit_name})
                  </span>
                ) : null}
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                中位单签 {simLedger.median_profit_yuan ? `¥${Number(simLedger.median_profit_yuan).toLocaleString()}` : '--'}
                {simLedger.theoretical_ev_10w_yuan
                  ? ` · 10万底仓理论期望 ¥${Number(simLedger.theoretical_ev_10w_yuan).toLocaleString()}`
                  : ''}
              </Text>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            {isClientView ? (
              <Card size="small">
                <Text type="secondary" style={{ fontSize: 12 }}>北交所百股门槛参考</Text>
                <div style={{ fontSize: 19, fontWeight: 700, marginTop: 4, color: '#1E293B' }}>
                  {bsePlan?.benchmark_100share_cash_wan
                    ? `约 ${bsePlan.benchmark_100share_cash_wan} 万`
                    : '暂无待申购'}
                </div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>
                  {bsePlan?.ref_first_day_pct !== null && bsePlan?.ref_first_day_pct !== undefined
                    ? `近10只中位 · 首日参考 +${bsePlan.ref_first_day_pct}%`
                    : '全额现金申购 · T+2早间解冻'}
                </Text>
              </Card>
            ) : (
              <Card size="small">
                <Text type="secondary" style={{ fontSize: 12 }}>东财三通道数据源健康度</Text>
                <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                  {sourceDot('沪深新股', sourcesStatus.a_hs)}
                  {sourceDot('北交所', sourcesStatus.a_bj)}
                  {sourceDot('可转债', sourcesStatus.kzz)}
                </div>
                <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: 4 }}>
                  更新：{ws?.updated_at || '--'}
                </Text>
              </Card>
            )}
          </Col>
        </Row>

        {/* 主体 4 Tabs */}
        <Card bodyStyle={{ padding: '8px 18px 18px' }}>
          <Tabs
            defaultActiveKey="calendar_card"
            items={[
              {
                key: 'calendar_card',
                label: isClientView
                  ? '① 本周打新日历 & 资金测算'
                  : '① 高净值 1+N 对客卡（含北交测算）& 话术',
                children: (
                  <Row gutter={[16, 16]}>
                    <Col xs={24} lg={14}>
                      {isClientView ? (
                        <Space direction="vertical" size={12} style={{ width: '100%' }}>
                          <Card
                            size="small"
                            title={
                              <Space>
                                <CalendarOutlined style={{ color: '#1D4ED8' }} />
                                <span>{ws?.week_label || '本周'} 打新与缴款日历</span>
                              </Space>
                            }
                            extra={
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                申购 / 缴款 / 上市一目了然
                              </Text>
                            }
                          >
                            {(ws?.week_timeline || []).some((d: any) => (d.events || []).length > 0) ? (
                              <Space direction="vertical" size={10} style={{ width: '100%' }}>
                                {(ws?.week_timeline || []).map((day: any) => {
                                  const events: any[] = day.events || [];
                                  if (events.length === 0) return null;
                                  return (
                                    <div
                                      key={day.date}
                                      style={{
                                        padding: '10px 12px',
                                        borderRadius: 8,
                                        border: day.is_today
                                          ? '1px solid #93C5FD'
                                          : '1px solid #E2E8F0',
                                        background: day.is_today ? '#EFF6FF' : '#FAFBFD',
                                      }}
                                    >
                                      <div
                                        style={{
                                          display: 'flex',
                                          justifyContent: 'space-between',
                                          alignItems: 'center',
                                          marginBottom: 8,
                                        }}
                                      >
                                        <Space size={6}>
                                          <b style={{ fontSize: 13, color: '#0F172A' }}>{day.label}</b>
                                          {day.is_today && (
                                            <Tag color="blue" style={{ marginInlineEnd: 0, fontSize: 11 }}>
                                              今日
                                            </Tag>
                                          )}
                                        </Space>
                                        <Text type="secondary" style={{ fontSize: 11.5 }}>
                                          共 {events.length} 项
                                        </Text>
                                      </div>
                                      <Space direction="vertical" size={6} style={{ width: '100%' }}>
                                        {events.map((ev: any, idx: number) => {
                                          const matchedStock = (ws?.a_ipos || []).find(
                                            (s: any) =>
                                              s.code === ev.code ||
                                              (ev.apply_code && s.apply_code === ev.apply_code),
                                          );
                                          return (
                                            <div
                                              key={`${day.date}-${ev.code || idx}-${ev.event_type || idx}`}
                                              style={{
                                                display: 'flex',
                                                flexWrap: 'wrap',
                                                justifyContent: 'space-between',
                                                alignItems: 'center',
                                                gap: 8,
                                                padding: '6px 10px',
                                                borderRadius: 6,
                                                background: '#FFFFFF',
                                                border: '1px solid #EEF2F7',
                                                fontSize: 12.5,
                                              }}
                                            >
                                              <Space wrap size={6}>
                                                <Tag
                                                  color={
                                                    ev.event_type === 'pay'
                                                      ? 'volcano'
                                                      : ev.event_type === 'listing'
                                                        ? 'purple'
                                                        : 'blue'
                                                  }
                                                  style={{ marginInlineEnd: 0 }}
                                                >
                                                  {ev.event_label || '节点'}
                                                </Tag>
                                                <b>{ev.name}</b>
                                                <Text type="secondary" style={{ fontSize: 11.5 }}>
                                                  {ev.apply_code || ev.code}
                                                </Text>
                                                {ev.board && (
                                                  <Tag bordered={false} style={{ fontSize: 11, marginInlineEnd: 0 }}>
                                                    {ev.board}
                                                  </Tag>
                                                )}
                                                {ev.price_text && (
                                                  <Text style={{ fontSize: 12, color: '#334155' }}>
                                                    {ev.price_text}
                                                  </Text>
                                                )}
                                                {ev.lot_cost_yuan ? (
                                                  <Text type="secondary" style={{ fontSize: 11.5 }}>
                                                    单签约¥{Number(ev.lot_cost_yuan).toLocaleString()}
                                                  </Text>
                                                ) : null}
                                              </Space>
                                              <Space size={6}>
                                                {ev.risk_label && riskTag(ev.risk_level, ev.risk_label)}
                                                {matchedStock && (
                                                  <Button
                                                    size="small"
                                                    type="link"
                                                    style={{ padding: 0, height: 'auto', fontSize: 12 }}
                                                    onClick={() => setSingleCardItem(matchedStock)}
                                                  >
                                                    速览
                                                  </Button>
                                                )}
                                              </Space>
                                            </div>
                                          );
                                        })}
                                      </Space>
                                    </div>
                                  );
                                })}
                              </Space>
                            ) : (
                              <Empty
                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                description="本周期暂无申购、缴款或上市排期"
                              />
                            )}
                          </Card>

                          <BseIpoCalculator
                            bsePlan={bsePlan}
                            aIpos={ws?.a_ipos || []}
                            budgetWan={bseBudgetWan}
                            onBudgetChange={setBseBudgetWan}
                            onRecalcBackend={handleRecalcBse}
                            calcLoading={bseCalcLoading}
                            bsePlanColumns={bsePlanColumns}
                            compact
                            isClientView={isClientView}
                          />
                        </Space>
                      ) : (
                        <IpoWeeklyClientCard
                          ws={ws}
                          aiItemsIntro={aiItemsIntro}
                          bsePlan={bsePlan}
                        />
                      )}
                    </Col>
                    <Col xs={24} lg={10}>
                      <Space direction="vertical" size={12} style={{ width: '100%' }}>
                        {!isClientView && (
                          <Card
                            size="small"
                            title="📱 高净值合规微信提醒（直连北交测算 · 零Token直出）"
                            extra={
                              <Button
                                size="small"
                                type="primary"
                                icon={<CopyOutlined />}
                                disabled={!currentDraft}
                                onClick={() => {
                                  recordOpsAction({ milestone: 'ipo', incrementOutreach: true, label: '复制高净值打新提醒' });
                                  copyTextWithComplianceCheck(currentDraft, '每周打新微信提醒');
                                }}
                              >
                                一键复制
                              </Button>
                            }
                          >
                            <Space direction="vertical" size={8} style={{ width: '100%' }}>
                              <Segmented
                                block
                                size="small"
                                value={clientTier}
                                onChange={(v) => setClientTier(String(v))}
                                options={[
                                  { label: '高净值专享版 (≥50万)', value: 'hnw' },
                                  { label: '核心客户群发版', value: 'all' },
                                ]}
                              />
                              {tierMeta[clientTier] && (
                                <div
                                  style={{
                                    fontSize: 11.5,
                                    color: '#475569',
                                    background: '#F8FAFC',
                                    padding: '5px 8px',
                                    borderRadius: 6,
                                  }}
                                >
                                  <b>适配客群：</b>
                                  {tierMeta[clientTier].audience} ｜ <b>转化钩子：</b>
                                  {tierMeta[clientTier].hook}
                                </div>
                              )}
                              {aiModel && (
                                <Text type="secondary" style={{ fontSize: 11.5 }}>
                                  已由 {aiModel} 润色增强 · 已过证券合规词检测
                                </Text>
                              )}
                              <Input.TextArea
                                rows={13}
                                value={currentDraft}
                                onChange={(e) =>
                                  setTierDrafts((prev) => ({ ...prev, [clientTier]: e.target.value }))
                                }
                                style={{ fontSize: 12.5, lineHeight: 1.6 }}
                              />
                            </Space>
                          </Card>
                        )}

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

                        {isClientView && (
                          <Card size="small" title="📌 打新操作纪律备忘">
                            <ul
                              style={{
                                margin: 0,
                                paddingLeft: 18,
                                fontSize: 12.5,
                                color: '#334155',
                                lineHeight: 1.75,
                              }}
                            >
                              <li>
                                <b>中签缴款日 16:00 前留足可用资金：</b>
                                沪深新股与可转债均为 T+2 日缴款，连续 12 个月累计弃购 3 次将暂停打新资格 6 个月。
                              </li>
                              <li>
                                <b>北交所全额现金申购、T+2 早间解冻：</b>
                                申购日需准备足额可用现金，解冻当日早盘即可无缝衔接国债逆回购或下一批打新。
                              </li>
                              <li>
                                <b>可转债零市值信用顶格申购：</b>
                                无需底仓市值即可顶格 100 万元申购，老股东可在股权登记日收盘前核对配售比例。
                              </li>
                            </ul>
                          </Card>
                        )}
                      </Space>
                    </Col>
                  </Row>
                ),
              },
              {
                key: 'a_ipos',
                label: isClientView
                  ? `② A股新股排雷（${(ws?.a_ipos || []).length}）`
                  : `② A股新股排雷 2.0（${(ws?.a_ipos || []).length}）`,
                children: (
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={{ pageSize: 12 }}
                    scroll={{ x: 1380 }}
                    columns={aColumns}
                    dataSource={ws?.a_ipos || []}
                  />
                ),
              },
              {
                key: 'kzz',
                label: `③ 可转债 & 老股东抢权配售（${(ws?.kzz_items || []).length}）`,
                children: (
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={{ pageSize: 12 }}
                    scroll={{ x: 1180 }}
                    columns={kzzColumns}
                    dataSource={ws?.kzz_items || []}
                  />
                ),
              },
              {
                key: 'bse_and_rhythm',
                label: '④ 北交所资金计算器 & 首日节奏参考',
                children: (
                  <Space direction="vertical" size={16} style={{ width: '100%' }}>
                    <BseIpoCalculator
                      bsePlan={bsePlan}
                      aIpos={ws?.a_ipos || []}
                      budgetWan={bseBudgetWan}
                      onBudgetChange={setBseBudgetWan}
                      onRecalcBackend={handleRecalcBse}
                      calcLoading={bseCalcLoading}
                      bsePlanColumns={bsePlanColumns}
                      isClientView={isClientView}
                    />

                    <Card
                      size="small"
                      title="📊 上市首日历史节奏参考（按板块统计 · 非卖出指令）"
                    >
                      <Space direction="vertical" size={10} style={{ width: '100%' }}>
                        <Table
                          rowKey="board"
                          size="small"
                          pagination={false}
                          columns={rhythmColumns}
                          dataSource={listingRhythm.by_board || []}
                        />
                        <Alert
                          type="info"
                          showIcon
                          message="交易所新股上市首日临停与涨跌幅规则备忘"
                          description={
                            <ul style={{ margin: '4px 0 0 18px', padding: 0, fontSize: 12 }}>
                              {(listingRhythm.trading_rules || []).map((r: string, i: number) => (
                                <li key={i}>{r}</li>
                              ))}
                            </ul>
                          }
                        />
                      </Space>
                    </Card>
                  </Space>
                ),
              },
            ]}
          />
        </Card>

        {/* 单股 1 分钟速览卡弹窗 */}
        <Modal
          open={Boolean(singleCardItem)}
          onCancel={() => setSingleCardItem(null)}
          footer={null}
          width={680}
          title={
            singleCardItem
              ? isClientView
                ? `${singleCardItem.name}（${singleCardItem.code}）· 新股核心指标速览`
                : `${singleCardItem.name} · 高净值1分钟单股对客卡`
              : ''
          }
          destroyOnClose
        >
          <IpoSingleStockCard
            item={singleCardItem}
            aiIntro={singleCardItem ? aiItemsIntro[singleCardItem.code] : undefined}
            bsePlan={bsePlan}
            complianceFooter={ws?.compliance_footer}
            clientView={isClientView}
          />
        </Modal>
      </Space>
    </Spin>
  );
};
