import React, { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api';

interface ScorecardProps {
  days?: number;
}

const fmtRate = (v: number | null | undefined): string => {
  if (v === null || v === undefined || Number.isNaN(v)) return '样本不足';
  return `${Number(v).toFixed(1)}%`;
};

const rateColor = (v: number | null | undefined): string => {
  if (v === null || v === undefined) return '#64748B';
  if (v >= 65) return '#059669';
  if (v >= 50) return '#D97706';
  return '#DC2626';
};

export const LedgerScorecardPanel: React.FC<ScorecardProps> = ({ days = 30 }) => {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [expanded, setExpanded] = useState(true);

  const loadScorecard = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch(`/api/ledger/scorecard?days=${days}`);
      setData(res);
    } catch {
      // non-blocking telemetry panel
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    loadScorecard();
  }, [loadScorecard]);

  const ov = data?.overall || {};
  const byMetric: any[] = data?.by_metric || [];
  const byRegime: any[] = data?.by_regime || [];
  const blindspots: any[] = data?.blindspots || [];
  const betVerdicts = data?.bet_verdicts || {};
  const humanDeltas = data?.human_deltas || {};

  return (
    <section
      style={{
        background: '#FFFFFF',
        border: '1px solid #E2E8F0',
        borderRadius: 12,
        padding: '14px 18px',
        color: '#0F172A',
        boxShadow: '0 1px 2px rgba(15, 23, 42, 0.04)',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 10,
          cursor: 'pointer',
        }}
        onClick={() => setExpanded((v) => !v)}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span
            style={{
              fontSize: 11.5,
              fontWeight: 700,
              letterSpacing: '0.04em',
              padding: '2px 9px',
              borderRadius: 6,
              background: '#ECFDF5',
              border: '1px solid #A7F3D0',
              color: '#047857',
            }}
          >
            真实胜率台账 · 近{days}日命中率与盲区自校准
          </span>
          <span style={{ fontSize: 13, color: '#334155' }}>
            总命题命中率{' '}
            <b style={{ color: rateColor(ov.hit_rate_pct), fontSize: 15 }}>
              {fmtRate(ov.hit_rate_pct)}
            </b>
            {ov.decisive_total > 0 && (
              <span style={{ color: '#64748B', marginLeft: 6, fontSize: 12 }}>
                ({ov.hit}中 / {ov.miss}错 · 中性{ov.neutral}不计入)
              </span>
            )}
          </span>
          <span style={{ fontSize: 12.5, color: '#64748B' }}>
            近7日 <b style={{ color: rateColor(ov.recent_7d_hit_rate_pct) }}>{fmtRate(ov.recent_7d_hit_rate_pct)}</b>
          </span>
          {blindspots.length > 0 && (
            <span
              style={{
                fontSize: 11.5,
                fontWeight: 600,
                padding: '2px 8px',
                borderRadius: 6,
                background: '#FEF2F2',
                border: '1px solid #FECACA',
                color: '#DC2626',
              }}
            >
              已检出 {blindspots.length} 项误判盲区（已自动注入 AI 纠偏）
            </span>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              loadScorecard();
            }}
            style={{
              background: '#F8FAFC',
              border: '1px solid #CBD5E1',
              color: '#334155',
              fontSize: 12,
              borderRadius: 6,
              padding: '3px 10px',
              cursor: 'pointer',
            }}
          >
            {loading ? '核对中...' : '重算胜率'}
          </button>
          <span style={{ fontSize: 12, color: '#64748B' }}>{expanded ? '收起 ▴' : '展开 ▾'}</span>
        </div>
      </div>

      {expanded && (
        <div
          style={{
            marginTop: 12,
            paddingTop: 12,
            borderTop: '1px solid #E2E8F0',
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
            gap: 12,
          }}
        >
          {/* 1. 分维度与市况真实胜率 */}
          <div
            style={{
              background: '#F8FAFC',
              border: '1px solid #E2E8F0',
              borderRadius: 8,
              padding: '10px 12px',
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 700, color: '#1E293B', marginBottom: 8 }}>
              分验证维度真实命中率（剔除中性命题）
            </div>
            {byMetric.length === 0 ? (
              <div style={{ fontSize: 12, color: '#64748B' }}>
                暂无已完成收盘实证的命题样本，系统将在每日收盘后自动归档并算账。
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {byMetric.map((m) => (
                  <div
                    key={m.metric}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      fontSize: 12.5,
                    }}
                  >
                    <span style={{ color: '#334155' }}>{m.label}</span>
                    <span>
                      <b style={{ color: rateColor(m.hit_rate_pct) }}>{fmtRate(m.hit_rate_pct)}</b>
                      <span style={{ color: '#64748B', fontSize: 11.5, marginLeft: 6 }}>
                        {m.hit}中/{m.miss}错
                      </span>
                    </span>
                  </div>
                ))}
              </div>
            )}

            <div
              style={{
                marginTop: 10,
                paddingTop: 8,
                borderTop: '1px dashed #CBD5E1',
                display: 'flex',
                justifyContent: 'space-between',
                gap: 6,
                flexWrap: 'wrap',
              }}
            >
              {byRegime.map((r) => (
                <div key={r.regime} style={{ fontSize: 11.5, color: '#475569' }}>
                  {r.label}：
                  <b style={{ color: rateColor(r.hit_rate_pct) }}>{fmtRate(r.hit_rate_pct)}</b>
                </div>
              ))}
            </div>
          </div>

          {/* 2. 自动暴露的误判盲区与 AI 自治纠偏规则 */}
          <div
            style={{
              background: '#F8FAFC',
              border: '1px solid #E2E8F0',
              borderRadius: 8,
              padding: '10px 12px',
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 700, color: '#B91C1C', marginBottom: 8 }}>
              高频误判盲区与 AI 自校准纪律
            </div>
            {blindspots.length === 0 ? (
              <div style={{ fontSize: 12, color: '#64748B', lineHeight: 1.55 }}>
                当前未检出系统性误判盲区（需单项有效样本 ≥2 且命中率 &lt;50% 触发）。AI 仍会在盘前/盘后自动读取真实胜率约束结论尺度。
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {blindspots.slice(0, 3).map((b) => (
                  <div
                    key={b.id}
                    style={{
                      padding: '6px 8px',
                      borderRadius: 6,
                      background: b.severity === 'high' ? '#FEF2F2' : '#FFFBEB',
                      border: b.severity === 'high' ? '1px solid #FECACA' : '1px solid #FDE68A',
                    }}
                  >
                    <div style={{ fontSize: 12, fontWeight: 600, color: '#0F172A' }}>{b.title}</div>
                    <div style={{ fontSize: 11.5, color: '#475569', marginTop: 2, lineHeight: 1.45 }}>
                      纠偏：{b.correction_rule}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 3. 历史分支验真 + 人工纠偏统计 */}
          <div
            style={{
              background: '#F8FAFC',
              border: '1px solid #E2E8F0',
              borderRadius: 8,
              padding: '10px 12px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              gap: 8,
            }}
          >
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, color: '#047857', marginBottom: 6 }}>
                历史分支验真 &amp; 人机协同接管度
              </div>
              <div style={{ fontSize: 12.5, color: '#334155', lineHeight: 1.65 }}>
                <div>
                  盘前分支验真：
                  <b style={{ color: rateColor(betVerdicts.hit_rate_pct), marginLeft: 4 }}>
                    {fmtRate(betVerdicts.hit_rate_pct)}
                  </b>
                  <span style={{ color: '#64748B', fontSize: 11.5, marginLeft: 6 }}>
                    ({betVerdicts.hit || 0}中 / {betVerdicts.falsified || 0}证伪 / {betVerdicts.pending || 0}待验)
                  </span>
                </div>
                <div>
                  人工红笔纠偏率：
                  <b style={{ color: '#D97706', marginLeft: 4 }}>
                    {humanDeltas.override_rate_pct !== null && humanDeltas.override_rate_pct !== undefined
                      ? `${humanDeltas.override_rate_pct}%`
                      : '--'}
                  </b>
                  <span style={{ color: '#64748B', fontSize: 11.5, marginLeft: 6 }}>
                    ({humanDeltas.shifted_count || 0}/{humanDeltas.total_records || 0} 次立场修正)
                  </span>
                </div>
              </div>
            </div>

            {(betVerdicts.top_culprit_industries || []).length > 0 && (
              <div style={{ fontSize: 11.5, color: '#64748B' }}>
                高频证伪拖累板块：
                {(betVerdicts.top_culprit_industries || [])
                  .slice(0, 3)
                  .map((c: any) => `${c.name}(${c.count})`)
                  .join(' · ')}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
