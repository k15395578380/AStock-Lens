import { ClientContinuityCard } from '../components/ClientContinuityCard';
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
  CalendarOutlined,
  CopyOutlined,
  FileImageOutlined,
  GlobalOutlined,
  HistoryOutlined,
  ReloadOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import ReactEChart from '../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, apiStreamPost, getCachedApi, pctColor } from '../api';
import { EtfFlowPanel } from '../components/EtfFlowPanel';
import { MultiChannelCopyDrawer } from '../components/MultiChannelCopyDrawer';
import { StyleSampleActions } from '../components/StyleSampleActions';
import { LedgerScorecardPanel } from '../components/LedgerScorecardPanel';
import { VerificationLedgerPanel } from '../components/VerificationLedgerPanel';
import { WatchdogBanner, WatchdogTag } from '../components/WatchdogBanner';
import { useAccessMode } from '../utils/accessMode';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../utils/cardExport';
import { ReviewIndexPanel } from './review/ReviewIndexPanel';
import { ReviewIndustryPanel } from './review/ReviewIndustryPanel';
import { ReviewLadderPanel } from './review/ReviewLadderPanel';
import { ReviewClientCard } from './review/ReviewClientCard';
import { ReviewAiWriter } from './review/ReviewAiWriter';
import { ReviewNewsPool } from './review/ReviewNewsPool';
import { ReviewWeeklyPanel } from './review/ReviewWeeklyPanel';
import { FactTraceDrawer } from './review/FactTraceDrawer';

const { Title, Text } = Typography;

export const ReviewPage: React.FC = () => {
  const { isClientView } = useAccessMode();
  const [loading, setLoading] = useState(true);
  const [aiLoading, setAiLoading] = useState(false);
  const [exportingImg, setExportingImg] = useState(false);
  const [selectedDate, setSelectedDate] = useState<string | undefined>(undefined);
  const [historyDates, setHistoryDates] = useState<string[]>([]);
  const [archivedMap, setArchivedMap] = useState<Record<string, boolean>>({});
  const [data, setData] = useState<any>(null);
  const [activeTab, setActiveTab] = useState<string>('main');
  const [rightSubTab, setRightSubTab] = useState<string>('card');

  const [cardTitle, setCardTitle] = useState<string>('盘后大盘复盘');
  const [authorTag, setAuthorTag] = useState<string>('dakang');
  const [savingCardCfg, setSavingCardCfg] = useState<boolean>(false);
  const [wechatDraft, setWechatDraft] = useState<string>('');
  const [scenarioFocus, setScenarioFocus] = useState<string>('');
  const [polishingScenarios, setPolishingScenarios] = useState<boolean>(false);
  const [refreshingCatalysts, setRefreshingCatalysts] = useState<boolean>(false);
  const [triggeredTheses, setTriggeredTheses] = useState<any[]>([]);
  const [multiChannelOpen, setMultiChannelOpen] = useState<boolean>(false);
  const cfgLoadedRef = React.useRef<boolean>(false);
  const pollTimerRef = React.useRef<number | null>(null);
  const scenarioSaveTimerRef = React.useRef<number | null>(null);

  const parseSignals = (val: string | string[]): string[] => {
    if (Array.isArray(val)) return val.map((x) => String(x || '').trim()).filter(Boolean).slice(0, 3);
    return String(val || '')
      .split('\n')
      .map((s) => s.replace(/^[\d①②③④•·.\s、]+/, '').trim())
      .filter(Boolean)
      .slice(0, 3);
  };

  const applyReviewVerdictLocal = (
    verdict: string,
    vars: string,
    signalsInput: string | string[],
    headline?: string,
  ) => {
    const nextSigs = parseSignals(signalsInput);
    setData((prev: any) => {
      if (!prev?.client_card) return prev;
      const cc = prev.client_card;
      return {
        ...prev,
        client_card: {
          ...cc,
          headline: headline !== undefined ? headline : (cc.headline || ''),
          stage_verdict: verdict !== undefined ? verdict : (cc.stage_verdict || ''),
          key_variables: vars !== undefined ? vars : (cc.key_variables || ''),
          watch_signals: nextSigs.length > 0 ? nextSigs : (cc.watch_signals || []),
        },
      };
    });
    setWechatDraft((prev) => {
      if (!prev) return prev;
      let next = prev;
      if (headline !== undefined) next = next.replace(/^(【[^】]+】)[^\n]*/, (_, prefix) => prefix + headline);
      if (verdict !== undefined && /当前盘面定调：[^\n]*/.test(next)) {
        next = next.replace(/当前盘面定调：[^\n]*/, `当前盘面定调：${verdict}`);
      }
      if (vars !== undefined && /核心变量：[^\n]*/.test(next)) {
        next = next.replace(/核心变量：[^\n]*/, `核心变量：${vars}`);
      }
      if (nextSigs.length > 0 && /次日关键观察与应对路标：\n[\s\S]*?(?=\n(?!   •)|$)/.test(next)) {
        const formatted = nextSigs.map((s) => `   • ${s}`).join('\n');
        next = next.replace(/(次日关键观察与应对路标：\n)[\s\S]*?(?=\n(?!   •)|$)/, `$1${formatted}`);
      }
      return next;
    });
  };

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

  const applyReviewData = (res: any, dateStr?: string) => {
    setData(res);
    if (!cfgLoadedRef.current && res?.card_config) {
      setCardTitle(res.card_config.card_title || '盘后大盘复盘');
      setAuthorTag(res.card_config.author_tag || 'dakang');
      cfgLoadedRef.current = true;
    }
    const savedTitle = (!cfgLoadedRef.current && res?.card_config?.card_title) ? res.card_config.card_title : cardTitle;
    const rawWechat = res?.client_card?.wechat_text || '';
    setWechatDraft(savedTitle ? rawWechat.replace(/^【[^｜]+｜/, `【${savedTitle}｜`) : rawWechat);
    if (!dateStr && res?.date) {
      setSelectedDate(res.date);
    }
  };

  const loadReview = async (dateStr?: string, force = false, silent = false, pollAttempt = 0) => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    const qs = new URLSearchParams();
    if (dateStr) qs.set('date', dateStr);
    if (force) qs.set('force', 'true');
    const url = `/api/review?${qs.toString()}`;
    let hasSwrCache = false;
    if (!force && !silent) {
      const cached = getCachedApi(url);
      if (cached) {
        hasSwrCache = true;
        applyReviewData(cached.data, dateStr);
        setLoading(false);
        if (cached.ageMs < 60_000 && !cached.data?.ai_pending) {
          return;
        }
      }
    }
    if (!silent && !hasSwrCache) setLoading(true);
    try {
      const res = await apiFetch(url);
      applyReviewData(res, dateStr);
      if (res?.ai_pending && pollAttempt < 1) {
        pollTimerRef.current = window.setTimeout(() => {
          if (document.visibilityState === 'visible') {
            loadReview(dateStr || res?.date, false, true, pollAttempt + 1);
          }
        }, 8000);
      }
    } catch (e: any) {
      if (!silent && !hasSwrCache) message.error(e.message || '加载复盘数据失败');
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    loadHistory();
    loadReview();
    apiFetch<any>('/api/theses/triggers')
      .then((r) => setTriggeredTheses(r?.items || []))
      .catch(() => {});
    return () => {
      if (pollTimerRef.current) window.clearTimeout(pollTimerRef.current);
    };
  }, []);

  const handleGenerateAI = async (_force = true) => {
    if (!data?.date) return;
    setAiLoading(true);
    setActiveTab('main');
    setRightSubTab('ai');
    setData((prev: any) => ({
      ...prev,
      ai_report: { content: '', model: '连接模型中...', updated_at: '正在实时生成...' },
    }));
    try {
      await apiStreamPost(
        '/api/review/ai/stream',
        { date: data.date, force: true },
        {
          onMeta: (mdl) => {
            setData((prev: any) => ({
              ...prev,
              ai_report: { ...(prev?.ai_report || {}), model: mdl },
            }));
          },
          onDelta: (_chunk, accumulated) => {
            setData((prev: any) => ({
              ...prev,
              ai_report: { ...(prev?.ai_report || {}), content: accumulated },
            }));
          },
          onDone: (meta) => {
            setData((prev: any) => ({
              ...prev,
              ai_report: {
                ...(prev?.ai_report || {}),
                model: meta.model || prev?.ai_report?.model,
                updated_at: meta.updated_at || new Date().toTimeString().slice(0, 8),
              },
            }));
          },
        },
      );
      message.success('AI 盘后对客复盘已流式生成并归档');
      loadHistory();
    } catch (e: any) {
      message.warning(e.message || 'AI 报告生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const persistCardConfig = async (nextTitle: string, nextAuthor: string, showToast = false) => {
    setSavingCardCfg(true);
    try {
      const res = await apiFetch('/api/review/config', {
        method: 'PUT',
        body: JSON.stringify({
          card_title: nextTitle.trim() || '盘后大盘复盘',
          author_tag: nextAuthor.trim() || 'dakang',
        }),
      });
      if (res?.config) {
        setCardTitle(res.config.card_title);
        setAuthorTag(res.config.author_tag);
        setWechatDraft((prev) => prev.replace(/^【[^｜]+｜/, `【${res.config.card_title}｜`));
      }
      if (showToast) {
        message.success(`已保存复盘卡片抬头与署名（${res?.config?.card_title} · ${res?.config?.author_tag}）`);
      }
    } catch (e: any) {
      if (showToast) message.error(e.message || '保存卡片配置失败');
    } finally {
      setSavingCardCfg(false);
    }
  };

  const handleChangeCardTitle = (nextTitle: string) => {
    setCardTitle(nextTitle);
    setWechatDraft((prev) => prev.replace(/^【[^｜]+｜/, `【${nextTitle}｜`));
    persistCardConfig(nextTitle, authorTag, false);
  };

  const handleChangeReviewVerdict = (
    field: 'headline' | 'stage_verdict' | 'key_variables' | 'watch_signals',
    val: string,
  ) => {
    const cc = data?.client_card || {};
    const nextHeadline = field === 'headline' ? val : (cc.headline || '');
    const nextVerdict = field === 'stage_verdict' ? val : (cc.stage_verdict || '');
    const nextVars = field === 'key_variables' ? val : (cc.key_variables || '');
    const nextSigs = field === 'watch_signals' ? parseSignals(val) : (cc.watch_signals || []);
    applyReviewVerdictLocal(nextVerdict, nextVars, nextSigs, nextHeadline);
    if (scenarioSaveTimerRef.current) window.clearTimeout(scenarioSaveTimerRef.current);
    scenarioSaveTimerRef.current = window.setTimeout(() => {
      apiFetch<any>('/api/review/scenarios', {
        method: 'PUT',
        body: JSON.stringify({
          date: data?.date,
          headline: nextHeadline,
          stage_verdict: nextVerdict,
          key_variables: nextVars,
          watch_signals: nextSigs,
        }),
      })
        .then((res) => {
          if (res?.learned) {
            message.info('已记录你的改稿思路到「看盘心法」学习记忆', 2);
          }
        })
        .catch(() => message.error('改稿未保存，请重试'));
    }, 850);
  };

  const handleGenerateReviewScenariosAi = async () => {
    if (!data?.date) return;
    setPolishingScenarios(true);
    try {
      const cc = data?.client_card || {};
      const res = await apiFetch('/api/review/scenarios/ai', {
        method: 'POST',
        body: JSON.stringify({
          date: data.date,
          custom_focus: scenarioFocus,
          headline: cc.headline || '',
          stage_verdict: cc.stage_verdict || '',
          key_variables: cc.key_variables || '',
          watch_signals: cc.watch_signals || [],
        }),
      });
      applyReviewVerdictLocal(
        res.stage_verdict || '',
        res.key_variables || '',
        res.watch_signals || [],
        res.headline || cc.headline || '',
      );
      message.success(`已由 ${res.model || 'AI'} 按你的看盘心法生成标题与盘面定调`);
    } catch (e: any) {
      message.warning(e.message || 'AI 生成盘后定调失败');
    } finally {
      setPolishingScenarios(false);
    }
  };

  const handleRefreshCatalysts = async () => {
    if (!data?.date) return;
    setRefreshingCatalysts(true);
    try {
      const res = await apiFetch('/api/review/catalysts/refresh', {
        method: 'POST',
        body: JSON.stringify({ date: data.date }),
      });
      setData((prev: any) => ({
        ...prev,
        news_catalysts: res.news_catalysts || [],
        catalyst_note: res.catalyst_note || '',
        ai_pending: false,
      }));
      message.success(
        `盘面催化已重新归因（${res.model || 'AI'}，识别 ${(res.news_catalysts || []).length} 条核心驱动）`,
      );
      loadReview(data.date, false, true, 2);
    } catch (e: any) {
      message.warning(e.message || '重新归因盘面催化失败');
    } finally {
      setRefreshingCatalysts(false);
    }
  };

  const copyText = async (txt: string, label: string) => {
    await copyTextWithComplianceCheck(txt, label);
  };

  const handleExportPng = async (copyToClipboard = false) => {
    setExportingImg(true);
    try {
      await exportCardElementToPng({
        elementId: 'clean-review-card',
        filename: `${cardTitle}_${data?.date || '盘后'}.png`,
        copyToClipboard,
        cardLabel: `《${cardTitle}》长图`,
      });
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
                {isClientView ? '盘后大盘复盘观察' : '盘后大盘复盘与对客写作'}
              </Title>
              <Tag color={data.market_status?.is_market_open ? 'processing' : 'default'}>
                {data.market_status?.status_label || '收盘快照'}
              </Tag>
              {!isClientView && <WatchdogTag watchdog={data.watchdog} />}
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
                  label: `${d}${!isClientView && archivedMap[d] ? ' · 含AI' : ''}`,
                }))}
              />
              <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => loadReview(selectedDate, true)}>
                刷新大盘数据
              </Button>
              {!isClientView && (
                <>
                  <FactTraceDrawer
                    factTrace={data.fact_trace || data.client_card?.fact_trace || []}
                    dateStr={data.date}
                    generatedAt={data.generated_at}
                    watchdog={data.watchdog}
                  />
                  <Button
                    size="small"
                    icon={<ThunderboltOutlined />}
                    disabled={!wechatDraft}
                    onClick={() => setMultiChannelOpen(true)}
                  >
                    三渠道去同质化改写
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
                </>
              )}
            </Space>
          </Col>
        </Row>
      </Card>

      {!isClientView && triggeredTheses.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message={`今日逻辑证伪账本触发 ${triggeredTheses.length} 项提醒`}
          description={
            <Space wrap size={8}>
              {triggeredTheses.map((t: any) => (
                <Tag
                  key={t.code}
                  color={t.trigger_status === 'falsify_triggered' ? 'error' : 'success'}
                >
                  {t.trigger_status === 'falsify_triggered' ? '⚠️ 触及证伪价' : '🎯 触及目标价'}：
                  {t.name}({t.code}) 现价 {t.live_price} / 阈值{' '}
                  {t.trigger_status === 'falsify_triggered' ? t.falsify_price : t.target_price}
                </Tag>
              ))}
            </Space>
          }
        />
      )}

      <WatchdogBanner watchdog={data.watchdog} />

      <ClientContinuityCard />

      {/* 二级导航 */}
      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        type="card"
        items={[
          {
            key: 'main',
            label: isClientView ? '📊 盘后大盘全景观察' : '📊 盘后大盘复盘 & 对客长卡',
            children: isClientView ? (
              <Row gutter={[16, 16]} align="top">
                <Col xs={24} lg={12}>
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    <ReviewIndexPanel
                      indices={data.indices || []}
                      totalTurnoverYi={data.total_turnover_yi}
                      prevTurnoverYi={data.prev_turnover_yi}
                      diffYi={data.turnover_diff_yi}
                      diffPct={data.turnover_diff_pct}
                    />

                    <Card size="small" title="② 市场情绪与涨跌停温度">
                      <Row align="middle" gutter={8}>
                        <Col span={10}>
                          <ReactEChart option={gaugeOption} style={{ height: 155 }} />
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
                      {data.signal_backtest?.available && (
                        <div
                          style={{
                            marginTop: 10,
                            padding: '8px 10px',
                            borderRadius: 8,
                            background: '#F8FAFC',
                            border: '1px solid #E2E8F0',
                            fontSize: 12,
                            lineHeight: 1.6,
                            color: '#334155',
                          }}
                        >
                          <b style={{ color: '#0F172A' }}>
                            📐 5年同温层真实胜率证据（{data.signal_backtest.bucket_label} · 历史 {data.signal_backtest.sample_days} 次）：
                          </b>
                          <div>
                            沪指次日胜率 <b>{data.signal_backtest.sh_1d?.win_rate_pct ?? '--'}%</b>
                            （较全样本基线 {data.signal_backtest.edge_1d_pct >= 0 ? `+${data.signal_backtest.edge_1d_pct}` : data.signal_backtest.edge_1d_pct}pct）｜
                            3日胜率 <b>{data.signal_backtest.sh_3d?.win_rate_pct ?? '--'}%</b>（均值 {data.signal_backtest.sh_3d?.avg_return_pct > 0 ? `+${data.signal_backtest.sh_3d?.avg_return_pct}` : data.signal_backtest.sh_3d?.avg_return_pct}%）｜
                            5日胜率 <b>{data.signal_backtest.sh_5d?.win_rate_pct ?? '--'}%</b>
                          </div>
                          {data.signal_backtest.vol_regime_note && (
                            <div style={{ color: '#1D4ED8', marginTop: 2 }}>{data.signal_backtest.vol_regime_note}</div>
                          )}
                        </div>
                      )}
                    </Card>

                    <ReviewIndustryPanel mainThemes={data.main_themes || []} topInds={data.industry_top || []} />
                  </Space>
                </Col>

                <Col xs={24} lg={12}>
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    {data.client_card?.stage_verdict && (
                      <Card size="small" title="🎯 当日盘面核心观察摘要">
                        <Space direction="vertical" size={8} style={{ width: '100%', fontSize: 13, lineHeight: 1.65 }}>
                          <div><b>盘面定调：</b>{data.client_card.stage_verdict}</div>
                          {data.client_card.key_variables && (
                            <div><b>核心变量：</b>{data.client_card.key_variables}</div>
                          )}
                          {Array.isArray(data.client_card.watch_signals) && data.client_card.watch_signals.length > 0 && (
                            <div>
                              <b>次日观察路标：</b>
                              <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                                {data.client_card.watch_signals.map((s: string, i: number) => (
                                  <li key={i}>{s}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </Space>
                      </Card>
                    )}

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
              </Row>
            ) : (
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
                          <ReactEChart option={gaugeOption} style={{ height: 155 }} />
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
                      {data.signal_backtest?.available && (
                        <div
                          style={{
                            marginTop: 10,
                            padding: '8px 10px',
                            borderRadius: 8,
                            background: '#F8FAFC',
                            border: '1px solid #E2E8F0',
                            fontSize: 12,
                            lineHeight: 1.6,
                            color: '#334155',
                          }}
                        >
                          <b style={{ color: '#0F172A' }}>
                            📐 5年同温层真实胜率证据（{data.signal_backtest.bucket_label} · 历史 {data.signal_backtest.sample_days} 次）：
                          </b>
                          <div>
                            沪指次日胜率 <b>{data.signal_backtest.sh_1d?.win_rate_pct ?? '--'}%</b>
                            （较全样本基线 {data.signal_backtest.edge_1d_pct >= 0 ? `+${data.signal_backtest.edge_1d_pct}` : data.signal_backtest.edge_1d_pct}pct）｜
                            3日胜率 <b>{data.signal_backtest.sh_3d?.win_rate_pct ?? '--'}%</b>（均值 {data.signal_backtest.sh_3d?.avg_return_pct > 0 ? `+${data.signal_backtest.sh_3d?.avg_return_pct}` : data.signal_backtest.sh_3d?.avg_return_pct}%）｜
                            5日胜率 <b>{data.signal_backtest.sh_5d?.win_rate_pct ?? '--'}%</b>
                          </div>
                          {data.signal_backtest.vol_regime_note && (
                            <div style={{ color: '#1D4ED8', marginTop: 2 }}>{data.signal_backtest.vol_regime_note}</div>
                          )}
                        </div>
                      )}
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
                      activeKey={rightSubTab}
                      onChange={setRightSubTab}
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
                              setCardTitle={handleChangeCardTitle}
                              authorTag={authorTag}
                              setAuthorTag={setAuthorTag}
                              savingCardCfg={savingCardCfg}
                              onSaveAuthorTag={() => persistCardConfig(cardTitle, authorTag, true)}
                              exportingImg={exportingImg}
                              onExportPng={handleExportPng}
                              onCopyWechat={() => copyText(wechatDraft, '文字版复盘')}
                              scenarioFocus={scenarioFocus}
                              onChangeScenarioFocus={setScenarioFocus}
                              polishingScenarios={polishingScenarios}
                              onChangeVerdict={handleChangeReviewVerdict}
                              onGenerateScenariosAi={handleGenerateReviewScenariosAi}
                              refreshingCatalysts={refreshingCatalysts}
                              onRefreshCatalysts={handleRefreshCatalysts}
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
                                  <Space size={6}>
                                    <Button size="small" icon={<ThunderboltOutlined />} onClick={() => setMultiChannelOpen(true)}>
                                      三渠道改写
                                    </Button>
                                    <StyleSampleActions sceneType={cardTitle || '盘后大盘复盘'} currentContent={wechatDraft} />
                                    <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => copyText(wechatDraft, '文字版复盘')}>
                                      一键复制
                                    </Button>
                                  </Space>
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
            key: 'weekly',
            label: (
              <span>
                <CalendarOutlined /> 周度复盘 & 下周日历
              </span>
            ),
            children: <ReviewWeeklyPanel />,
          },
          {
            key: 'etf',
            label: '📊 宽基 ETF 资金观察',
            children: <EtfFlowPanel />,
          },
          ...(!isClientView
            ? [
                {
                  key: 'ledger',
                  label: (
                    <span>
                      <SafetyCertificateOutlined /> 投研印证与胜率台账
                    </span>
                  ),
                  children: (
                    <Space direction="vertical" size={14} style={{ width: '100%' }}>
                      <LedgerScorecardPanel days={30} />
                      <VerificationLedgerPanel />
                    </Space>
                  ),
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
              ]
            : []),
        ]}
      />
      {!isClientView && (
        <MultiChannelCopyDrawer
          open={multiChannelOpen}
          onClose={() => setMultiChannelOpen(false)}
          scene="review"
          sourceText={wechatDraft}
          dateStr={data.date}
        />
      )}
    </Space>
  );
};
