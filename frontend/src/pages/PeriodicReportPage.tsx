import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Dropdown, Select, Spin, message } from 'antd';
import {
  DatabaseOutlined,
  EllipsisOutlined,
  ReloadOutlined,
  RobotOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';
import { JianweiV3DraftRoom } from './periodic/JianweiV3DraftRoom';
import { JianweiV3DeliveryDesk } from './periodic/JianweiV3DeliveryDesk';
import './periodic/jianweiV3.css';

type Granularity = 'weekly' | 'monthly' | 'annual';

export const PeriodicReportPage: React.FC = () => {
  const [granularity, setGranularity] = useState<Granularity>('weekly');
  const [endDate, setEndDate] = useState<string | undefined>(undefined);
  const [step, setStep] = useState<1 | 2>(1);
  const activeRequest = useRef(0);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiStageLabel, setAiStageLabel] = useState('');
  const [aiElapsedSec, setAiElapsedSec] = useState(0);
  const [streamingKeys, setStreamingKeys] = useState<string[]>([]);
  const [macroSyncing, setMacroSyncing] = useState(false);
  const [advisorThesis, setAdvisorThesis] = useState('');
  const pollTimerRef = useRef<number | null>(null);
  const aiTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current != null) {
        window.clearInterval(pollTimerRef.current);
      }
      if (aiTimerRef.current != null) {
        window.clearInterval(aiTimerRef.current);
      }
    };
  }, []);

  const loadWorkspace = useCallback(
    async (g: Granularity, targetEnd?: string, force = false) => {
      const seq = ++activeRequest.current;
      setLoading(true);
      try {
        const params = new URLSearchParams({ granularity: g });
        if (targetEnd) params.set('end_date', targetEnd);
        if (force) params.set('force', 'true');
        const res = await apiFetch(`/api/periodic-reports?${params.toString()}`);
        if (activeRequest.current === seq) {
          setData(res);
          setAdvisorThesis(String(res?.materials?.advisor_thesis || ''));
        }
      } catch (e: any) {
        message.error(e.message || '加载周期简报失败');
      } finally {
        if (activeRequest.current === seq) setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    loadWorkspace(granularity, endDate, false);
  }, [granularity, endDate, loadWorkspace]);

  const handleGranularityChange = (next: Granularity) => {
    if (next === granularity || aiLoading || loading) return;
    setData(null);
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
      message.success(`宏观与 ERP 台账同步完成（更新 ${syncedCount} 项）`);
      await loadWorkspace(granularity, endDate, false);
    } catch (e: any) {
      message.error(e.message || '同步宏观台账失败');
    } finally {
      setMacroSyncing(false);
    }
  };

  const handleAsyncRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      const startRes = await apiFetch('/api/periodic-reports/refresh', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          end_date: endDate || data?.period_key_date,
          backfill_years: 3,
          force: true,
        }),
      });
      message.info(startRes.message || '已在后台启动事实台账补齐与快照封账');

      if (pollTimerRef.current != null) window.clearInterval(pollTimerRef.current);
      let ticks = 0;
      pollTimerRef.current = window.setInterval(async () => {
        ticks += 1;
        try {
          const st = await apiFetch('/api/periodic-reports/refresh-status');
          if (st.status === 'success' || st.status === 'failed' || ticks >= 45) {
            if (pollTimerRef.current != null) {
              window.clearInterval(pollTimerRef.current);
              pollTimerRef.current = null;
            }
            setRefreshing(false);
            if (st.status === 'success') {
              message.success(st.message || '后台事实刷新与快照封账完成');
              await loadWorkspace(granularity, endDate, false);
            } else if (st.status === 'failed') {
              message.error(st.message || '后台刷新失败');
            }
          }
        } catch {
          if (ticks >= 45 && pollTimerRef.current != null) {
            window.clearInterval(pollTimerRef.current);
            pollTimerRef.current = null;
            setRefreshing(false);
          }
        }
      }, 1200);
    } catch (e: any) {
      setRefreshing(false);
      message.error(e.message || '启动后台刷新失败');
    }
  };

  const mergePartialField = useCallback((key: string, value: any) => {
    setStreamingKeys((prev) => (prev.includes(key) ? prev : [...prev, key]));
    setData((prev: any) => {
      if (!prev) return prev;
      const prevReport = prev.report || {};
      const nextReport = { ...prevReport, source_mode: 'ai' };
      if (key === 'reasoning' && value && typeof value === 'object') {
        nextReport.reasoning_brief = value;
      } else if (key === 'executive_summary' && typeof value === 'string') {
        nextReport.executive_summary = value;
      } else if (key === 'review' && value && typeof value === 'object') {
        nextReport.review = { ...(prevReport.review || {}), ...value };
      } else if (key === 'macro_transmission' && value && typeof value === 'object') {
        nextReport.macro_transmission = { ...(prevReport.macro_transmission || {}), ...value };
      } else if (key === 'outlook' && value && typeof value === 'object') {
        nextReport.outlook = { ...(prevReport.outlook || {}), ...value };
      } else if (key === 'advice' && value && typeof value === 'object') {
        nextReport.advice = { ...(prevReport.advice || {}), ...value };
      } else if (key === 'wechat_outreach' && value && typeof value === 'object') {
        nextReport.wechat_outreach = { ...(prevReport.wechat_outreach || {}), ...value };
      } else if (key === 'deep_sections' && Array.isArray(value)) {
        nextReport.deep_sections = value;
      } else {
        return prev;
      }
      return { ...prev, report: nextReport };
    });
  }, []);

  const handleGenerateAi = async (force = false, confirmedBrief?: any) => {
    setAiLoading(true);
    setAiStageLabel(confirmedBrief ? '已锁定假说骨架，正在展开分周期深度全文...' : '正在连接 AI 投研引擎...');
    setStreamingKeys([]);
    setAiElapsedSec(0);
    const startedAt = performance.now();
    if (aiTimerRef.current != null) window.clearInterval(aiTimerRef.current);
    aiTimerRef.current = window.setInterval(() => {
      setAiElapsedSec(Math.round((performance.now() - startedAt) / 100) / 10);
    }, 200);

    const payload: Record<string, any> = {
      granularity,
      end_date: data?.period_key_date || data?.period_end || endDate,
      custom_focus: '',
      advisor_thesis: advisorThesis,
      force,
    };
    if (confirmedBrief) {
      payload.confirmed_brief = confirmedBrief;
    }
    try {
      const resp = await fetch('/api/periodic-reports/ai/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if ([404, 405, 501].includes(resp.status)) {
        throw new Error(`STREAM_FALLBACK_${resp.status}`);
      }
      if (!resp.ok || !resp.body) throw new Error('流式服务响应异常');
      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      let finalResult: any = null;
      let streamErr = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split('\n\n');
        buf = frames.pop() || '';
        for (const frame of frames) {
          let evName = 'message';
          const dataLines: string[] = [];
          for (const line of frame.split('\n')) {
            if (line.startsWith('event:')) evName = line.slice(6).trim();
            else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
          }
          if (dataLines.length === 0) continue;
          try {
            const obj = JSON.parse(dataLines.join('\n'));
            if (evName === 'stage' && obj.label) setAiStageLabel(String(obj.label));
            else if (evName === 'reasoning') mergePartialField('reasoning', obj);
            else if (evName === 'partial' && obj.key) mergePartialField(String(obj.key), obj.value);
            else if (evName === 'result') finalResult = obj;
            else if (evName === 'error') streamErr = String(obj.detail || '流式生成失败');
          } catch {
            // ignore partial frame
          }
        }
      }

      if (streamErr) throw new Error(streamErr);
      if (!finalResult?.report) {
        throw new Error('未收到完整结果，请刷新页面查看已归档内容');
      }

      setData((prev: any) =>
        prev
          ? {
              ...prev,
              report: finalResult.report,
              history: finalResult.history || prev.history,
            }
          : prev,
      );
      const secText =
        finalResult.elapsed_sec != null
          ? `，耗时 ${finalResult.elapsed_sec}s`
          : '';
      message.success(
        finalResult.cached
          ? '命中同事实指纹缓存，已秒级恢复底稿'
          : `已生成本期${data?.meta?.short_label || '周期'}底稿（${finalResult.model || 'LLM'}${secText}）`,
      );
    } catch (e: any) {
      const msg = String(e?.message || '');
      if (msg.startsWith('STREAM_FALLBACK_')) {
        try {
          setAiStageLabel('正在同步生成底稿...');
          const res = await apiFetch('/api/periodic-reports/ai', {
            method: 'POST',
            body: JSON.stringify(payload),
          });
          setData((prev: any) =>
            prev
              ? { ...prev, report: res.report, history: res.history || prev.history }
              : prev,
          );
          message.success(`已生成本期底稿（${res.model || 'LLM'}）`);
        } catch (fallbackErr: any) {
          message.error(fallbackErr.message || 'AI 底稿生成失败');
        }
      } else {
        message.error(msg || 'AI 底稿生成失败');
      }
    } finally {
      if (aiTimerRef.current != null) {
        window.clearInterval(aiTimerRef.current);
        aiTimerRef.current = null;
      }
      setAiLoading(false);
      setAiStageLabel('');
      setStreamingKeys([]);
    }
  };

  const bounds = data?.bounds || {};
  const availablePeriods: Array<{ value: string; label: string }> = bounds.available_periods || [];
  const historyOptions = (data?.history || []).map((h: any) => ({
    value: h.date,
    label: `${h.date}${h.has_ai ? ' · 已归档' : ''}`,
  }));
  const periodOptions = availablePeriods.length > 0 ? availablePeriods : historyOptions;

  return (
    <div className="jw3-root">
      {/* 极简单行顶栏 */}
      <header className="jw3-topbar">
        <div className="jw3-controls-left">
          <div className="jw3-brand">
            <div className="jw3-brand-mark">微</div>
            <div>
              <span className="jw3-brand-title">见微</span>
              <span className="jw3-brand-sub">周期简报</span>
            </div>
          </div>

          <div className="jw3-seg">
            {(
              [
                ['weekly', '周报'],
                ['monthly', '月报'],
                ['annual', '年报'],
              ] as Array<[Granularity, string]>
            ).map(([g, label]) => (
              <button
                key={g}
                type="button"
                disabled={aiLoading || loading}
                className={`jw3-seg-btn ${granularity === g ? 'active' : ''}`}
                onClick={() => handleGranularityChange(g)}
              >
                {label}
              </button>
            ))}
          </div>

          {periodOptions.length > 0 && (
            <Select
              size="small"
              disabled={aiLoading || loading}
              style={{ width: 220 }}
              value={endDate || data?.period_key_date}
              onChange={(v) => {
                setData(null);
                setEndDate(v);
              }}
              options={periodOptions}
            />
          )}
        </div>

        {/* 两步流水线切换 */}
        <div className="jw3-stepper">
          <button
            type="button"
            className={`jw3-step-btn ${step === 1 ? 'active' : ''}`}
            onClick={() => setStep(1)}
          >
            <span className="jw3-num">1</span> 底稿与核数室
          </button>
          <button
            type="button"
            className={`jw3-step-btn ${step === 2 ? 'active' : ''}`}
            onClick={() => setStep(2)}
          >
            <span className="jw3-num">2</span> 对外交付台
          </button>
        </div>

        <div className="jw3-actions-right">
          {step === 1 && (
            <button
              type="button"
              className="jw3-btn-gold"
              disabled={loading || aiLoading || !data?.ai_available}
              onClick={() => handleGenerateAi(false)}
              title={!data?.ai_available ? '请先在系统设置中配置 AI Key' : '单遍深度推理 + 逐卡流式生成整篇底稿'}
            >
              <RobotOutlined />
              {aiLoading ? `生成中 ${aiElapsedSec.toFixed(1)}s` : 'AI 生成底稿'}
            </button>
          )}

          <button
            type="button"
            className="jw3-btn-primary"
            disabled={!data}
            onClick={() => setStep((s) => (s === 1 ? 2 : 1))}
          >
            {step === 1 ? '满意，去生成交付物 →' : '← 返回底稿微调'}
          </button>

          <Dropdown
            trigger={['click']}
            menu={{
              items: [
                {
                  key: 'force_ai',
                  icon: <RobotOutlined />,
                  label: '强制重算 AI 底稿（跳过缓存）',
                  disabled: loading || aiLoading || !data?.ai_available,
                  onClick: () => handleGenerateAi(true),
                },
                {
                  key: 'refresh',
                  icon: <ReloadOutlined spin={refreshing} />,
                  label: refreshing ? '后台刷新事实中...' : '刷新事实基线',
                  disabled: refreshing,
                  onClick: handleAsyncRefresh,
                },
                {
                  key: 'macro',
                  icon: <DatabaseOutlined />,
                  label: macroSyncing ? '同步宏观与 ERP 中...' : '同步宏观与 ERP',
                  disabled: macroSyncing,
                  onClick: handleSyncMacro,
                },
              ],
            }}
          >
            <button type="button" className="jw3-btn-ghost" title="数据维护">
              <EllipsisOutlined />
            </button>
          </Dropdown>
        </div>
      </header>

      <main className="jw3-container">
        <Spin spinning={loading && !data} tip="正在加载周期冻结事实包...">
          {data ? (
            step === 1 ? (
              <JianweiV3DraftRoom
                data={data}
                granularity={granularity}
                advisorThesis={advisorThesis}
                onAdvisorThesisChange={setAdvisorThesis}
                onReportUpdated={(nextReport) =>
                  setData((prev: any) => (prev ? { ...prev, report: nextReport } : prev))
                }
                onMaterialsUpdated={(nextMaterials) =>
                  setData((prev: any) => (prev ? { ...prev, materials: nextMaterials } : prev))
                }
                onGenerateWithBrief={(brief) => handleGenerateAi(true, brief)}
                aiLoading={aiLoading}
                aiStageLabel={aiStageLabel}
                aiElapsedSec={aiElapsedSec}
                streamingKeys={streamingKeys}
              />
            ) : (
              <JianweiV3DeliveryDesk
                data={data}
                granularity={granularity}
                advisorThesis={advisorThesis}
                onReportUpdated={(nextReport) =>
                  setData((prev: any) => (prev ? { ...prev, report: nextReport } : prev))
                }
              />
            )
          ) : (
            <div
              style={{
                minHeight: 360,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: 'var(--jw-ink-3)',
                fontSize: 13.5,
              }}
            >
              正在加载见微周期简报工作台...
            </div>
          )}
        </Spin>
      </main>
    </div>
  );
};
