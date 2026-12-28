import React, { useEffect, useState } from 'react';
import { Alert, Button, Card, Col, Row, Space, Spin, Tag, Typography, message } from 'antd';
import { AimOutlined, CameraOutlined, ReloadOutlined, RobotOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { A_UP_COLOR, apiFetch, getCachedApi } from '../api';
import { MultiChannelCopyDrawer } from '../components/MultiChannelCopyDrawer';
import { WatchdogBanner, WatchdogTag } from '../components/WatchdogBanner';
import { useAccessMode } from '../utils/accessMode';
import { IntradayAuctionAndEtfRadar } from './intraday/IntradayAuctionAndEtfRadar';
import { IntradayChartsPanel } from './intraday/IntradayChartsPanel';
import { IntradayFlashCard } from './intraday/IntradayFlashCard';
import { IntradayFourPanels } from './intraday/IntradayFourPanels';
import { TapeSentimentRadarCard } from '../components/TapeSentimentRadarCard';
import { IntradayHotAndQuadrants } from './intraday/IntradayHotAndQuadrants';
import { IntradayIndexDrivers } from './intraday/IntradayIndexDrivers';

const { Title, Text } = Typography;

export const IntradayCockpitPage: React.FC = () => {
  const { isClientView } = useAccessMode();
  const [loading, setLoading] = useState<boolean>(true);
  const [data, setData] = useState<any>(null);
  const [savingSnap, setSavingSnap] = useState<boolean>(false);
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [aiBrief, setAiBrief] = useState<any>(null);
  const [customFocus, setCustomFocus] = useState<string>('');
  const [compareSnapTime, setCompareSnapTime] = useState<string>('');
  const [sseStatus, setSseStatus] = useState<'connecting' | 'live' | 'fallback'>('connecting');
  const [multiChannelOpen, setMultiChannelOpen] = useState<boolean>(false);
  const pollTimerRef = React.useRef<number | null>(null);
  const scenarioSaveTimerRef = React.useRef<number | null>(null);
  const userEditedVerdictRef = React.useRef<boolean>(false);
  const pollGenRef = React.useRef<number>(0);
  const mountedRef = React.useRef<boolean>(true);
  const esRef = React.useRef<EventSource | null>(null);

  const parseSignals = (val: string | string[]): string[] => {
    if (Array.isArray(val)) return val.map((x) => String(x || '').trim()).filter(Boolean).slice(0, 3);
    return String(val || '')
      .split('\n')
      .map((s) => s.replace(/^[\d①②③④•·.\s、]+/, '').trim())
      .filter(Boolean)
      .slice(0, 3);
  };

  const applyIntradayVerdictLocal = (verdict: string, vars: string, signalsInput: string | string[]) => {
    setData((prev: any) => {
      if (!prev?.instant_brief) return prev;
      const ib = prev.instant_brief;
      const nextVerdict = verdict !== undefined ? verdict : (ib.stage_verdict || '');
      const nextVars = vars !== undefined ? vars : (ib.key_variables || '');
      const nextSigs = parseSignals(signalsInput);
      const finalSigs = nextSigs.length > 0 ? nextSigs : (ib.watch_signals || []);

      let nextFlash = String(ib.wechat_flash_text || '');
      if (nextVerdict && /🎯 当前盘面定调：\n  [^\n]*/.test(nextFlash)) {
        nextFlash = nextFlash.replace(/(🎯 当前盘面定调：\n  )[^\n]*/, `$1${nextVerdict}`);
      }
      if (nextVars && /⚡ 盘中核心变量：\n  [^\n]*/.test(nextFlash)) {
        nextFlash = nextFlash.replace(/(⚡ 盘中核心变量：\n  )[^\n]*/, `$1${nextVars}`);
      }
      if (finalSigs.length > 0 && /👀 [^\n]+：\n[\s\S]*$/.test(nextFlash)) {
        const formatted = finalSigs.map((s: string, i: number) => `  ${i + 1}. ${s}`).join('\n');
        nextFlash = nextFlash.replace(/(👀 [^\n]+：\n)[\s\S]*$/, `$1${formatted}`);
      }
      return {
        ...prev,
        instant_brief: {
          ...ib,
          stage_verdict: nextVerdict,
          key_variables: nextVars,
          watch_signals: finalSigs,
          wechat_flash_text: nextFlash,
        },
      };
    });
  };

  const clearPollTimer = () => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  const pollAiBrief = async (pollAttempt = 0, gen = pollGenRef.current) => {
    try {
      const res = await apiFetch('/api/intraday/cockpit/ai-brief');
      if (!mountedRef.current || gen !== pollGenRef.current) return;
      setData((prev: any) => {
        if (!prev) return prev;
        return {
          ...prev,
          ai_pending: Boolean(res?.ai_pending),
          ...(res?.instant_brief && !userEditedVerdictRef.current
            ? { instant_brief: res.instant_brief }
            : {}),
          ...(res?.as_of && !prev.as_of ? { as_of: res.as_of } : {}),
        };
      });
      if (res?.ai_pending && pollAttempt + 1 < 3) {
        clearPollTimer();
        pollTimerRef.current = window.setTimeout(() => {
          pollAiBrief(pollAttempt + 1, gen);
        }, 4000);
      }
    } catch {
      // 轻量轮询偶发失败静默忽略，不影响已渲染的主驾驶舱
    }
  };

  const loadData = async (force = false, silent = false) => {
    clearPollTimer();
    const gen = ++pollGenRef.current;
    if (force) {
      userEditedVerdictRef.current = false;
    }
    const url = `/api/intraday/cockpit?force=${force ? 'true' : 'false'}`;
    let hasSwrCache = false;
    if (!force && !silent) {
      const cached = getCachedApi(url);
      if (cached) {
        hasSwrCache = true;
        setData(cached.data);
        const cachedSnaps = cached.data?.saved_snapshots || [];
        if (cachedSnaps.length > 0 && !compareSnapTime) {
          setCompareSnapTime(cachedSnaps[0].snap_time);
        }
        setLoading(false);
        if (cached.ageMs < 45_000 && !cached.data?.ai_pending) {
          return;
        }
      }
    }
    if (!silent && !hasSwrCache) setLoading(true);
    try {
      const res = await apiFetch(url);
      if (!mountedRef.current || gen !== pollGenRef.current) return;
      setData(res);
      const snaps = res?.saved_snapshots || [];
      if (snaps.length > 0 && !compareSnapTime) {
        setCompareSnapTime(snaps[0].snap_time);
      }
      if (res?.ai_pending) {
        pollTimerRef.current = window.setTimeout(() => {
          pollAiBrief(0, gen);
        }, 4000);
      }
    } catch (e: any) {
      if (!silent && !hasSwrCache) message.error(e.message || '加载盘中看盘驾驶舱失败');
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    loadData(false);

    // Phase 2 SSE 实时推送：首帧全量，后续仅接收顶层变更 patch，大幅降低单帧带宽
    if (typeof EventSource !== 'undefined') {
      const es = new EventSource('/api/intraday/stream?patch=1');
      esRef.current = es;
      es.onopen = () => {
        if (mountedRef.current) setSseStatus('live');
      };
      const applyPushedPayload = (pushed: any, isPatch: boolean) => {
        setSseStatus('live');
        setLoading(false);
        clearPollTimer();
        setData((prev: any) => {
          if (!prev) return isPatch ? prev : pushed;
          const merged = isPatch ? { ...prev, ...pushed } : pushed;
          return {
            ...merged,
            ...(userEditedVerdictRef.current && prev.instant_brief
              ? { instant_brief: prev.instant_brief }
              : {}),
          };
        });
        const snaps = pushed?.saved_snapshots || [];
        if (snaps.length > 0) {
          setCompareSnapTime((cur) => cur || snaps[0].snap_time);
        }
      };
      es.addEventListener('snapshot', (ev: MessageEvent) => {
        if (!mountedRef.current) return;
        try {
          applyPushedPayload(JSON.parse(ev.data), false);
        } catch {
          // 忽略异常帧
        }
      });
      es.addEventListener('patch', (ev: MessageEvent) => {
        if (!mountedRef.current) return;
        try {
          applyPushedPayload(JSON.parse(ev.data), true);
        } catch {
          // 忽略异常帧
        }
      });
      es.onerror = () => {
        if (mountedRef.current) setSseStatus('fallback');
      };
    } else {
      setSseStatus('fallback');
    }

    return () => {
      mountedRef.current = false;
      clearPollTimer();
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
      if (scenarioSaveTimerRef.current) {
        window.clearTimeout(scenarioSaveTimerRef.current);
        scenarioSaveTimerRef.current = null;
      }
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
      const res = await apiFetch('/api/intraday/cockpit/ai-brief', {
        method: 'POST',
        body: JSON.stringify({ custom_focus: customFocus }),
      });
      setAiBrief(res);
      if (res.stage_verdict || res.key_variables || res.watch_signals) {
        applyIntradayVerdictLocal(res.stage_verdict, res.key_variables, res.watch_signals || []);
      }
      message.success(`已由 ${res.model || 'AI'} 同步生成盘中简评与长卡定调观察`);
    } catch (e: any) {
      message.warning(e.message || '生成 AI 盘中简评失败');
    } finally {
      setAiLoading(false);
    }
  };

  const handleChangeIntradayVerdict = (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => {
    userEditedVerdictRef.current = true;
    const ib = data?.instant_brief || {};
    const nextVerdict = field === 'stage_verdict' ? val : (ib.stage_verdict || '');
    const nextVars = field === 'key_variables' ? val : (ib.key_variables || '');
    const nextSigs = field === 'watch_signals' ? parseSignals(val) : (ib.watch_signals || []);
    applyIntradayVerdictLocal(nextVerdict, nextVars, nextSigs);
    if (scenarioSaveTimerRef.current) window.clearTimeout(scenarioSaveTimerRef.current);
    scenarioSaveTimerRef.current = window.setTimeout(() => {
      apiFetch('/api/intraday/cockpit/scenarios', {
        method: 'PUT',
        body: JSON.stringify({
          date: ib.curve_date,
          stage_verdict: nextVerdict,
          key_variables: nextVars,
          watch_signals: nextSigs,
        }),
      }).catch(() => {});
    }, 800);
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
                <AimOutlined style={{ color: A_UP_COLOR, marginRight: 8 }} />
                {isClientView ? '深度盘口与五维情绪' : '盘中看盘驾驶舱'}
              </Title>
              <Tag color={data?.market_status?.is_market_open ? 'processing' : 'default'}>
                {data?.market_status?.status_label}
              </Tag>
              {sseStatus === 'live' && (
                <Tag color="success" bordered={false} style={{ marginInlineEnd: 0 }}>
                  ● SSE 实时推送
                </Tag>
              )}
              {data?.stale && <Tag color="warning">降级快照</Tag>}
              {!isClientView && <WatchdogTag watchdog={data?.watchdog} />}
              <Text type="secondary" className="financial-num" style={{ fontSize: 12.5 }}>
                快照时间：{data?.as_of || data?.updated_at || '--'}
              </Text>
            </Space>
          </Col>
          <Col>
            <Space wrap>
              {!isClientView && (
                <>
                  <Button size="small" icon={<CameraOutlined />} loading={savingSnap} onClick={handleSaveSnapshot}>
                    定格当前快照
                  </Button>
                  <Button
                    size="small"
                    icon={<ThunderboltOutlined />}
                    disabled={!data?.instant_brief?.wechat_flash_text}
                    onClick={() => setMultiChannelOpen(true)}
                  >
                    三渠道去同质化改写
                  </Button>
                  <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={aiLoading} onClick={handleGenerateAiBrief}>
                    生成 AI 盘中简评
                  </Button>
                </>
              )}
              <Button size="small" type="primary" icon={<ReloadOutlined />} loading={loading} onClick={() => loadData(true)}>
                刷新实时数据
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      {data?.stale && (
        <Alert
          type="warning"
          showIcon
          message={
            <span>
              {data.stale_reason || '上游数据源暂不可用，当前展示最近有效快照'}
              {data.as_of ? (
                <Text type="secondary" className="financial-num" style={{ marginLeft: 8, fontSize: 12 }}>
                  （快照时间：{data.as_of}）
                </Text>
              ) : null}
            </span>
          }
          action={
            <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => loadData(true)}>
              重试刷新
            </Button>
          }
        />
      )}

      <WatchdogBanner watchdog={data?.watchdog} />

      <IntradayAuctionAndEtfRadar
        openingAuction={data?.opening_auction}
        etfPulseRadar={data?.etf_pulse_radar}
      />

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

      <TapeSentimentRadarCard compact />

      {!isClientView && (
        <>
          <IntradayFlashCard
            instantBrief={data?.instant_brief || {}}
            savedSnapshots={data?.saved_snapshots || []}
            compareSnapTime={compareSnapTime}
            onChangeCompareSnapTime={setCompareSnapTime}
            aiBrief={aiBrief}
            aiLoading={aiLoading}
            customFocus={customFocus}
            onChangeCustomFocus={setCustomFocus}
            onGenerateAiBrief={handleGenerateAiBrief}
            onChangeVerdict={handleChangeIntradayVerdict}
          />
          <MultiChannelCopyDrawer
            open={multiChannelOpen}
            onClose={() => setMultiChannelOpen(false)}
            scene="intraday"
            sourceText={data?.instant_brief?.wechat_flash_text || ''}
            dateStr={data?.curve_date}
          />
        </>
      )}
    </Space>
  );
};
