import React, { useState } from 'react';
import { Button, Space, message } from 'antd';
import { BellOutlined, CopyOutlined, DownloadOutlined } from '@ant-design/icons';
import { apiFetch, fmtPct } from '../../api';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import { CardSectionHeader } from '../../components/ClientCardPrimitives';
import { CardHeroStat } from '../../utils/complianceGuard';
import { exportCardElementToPng } from '../../utils/cardExport';

interface SingleStockTearSheetCardProps {
  item: any;
  aiStock?: any;
  updatedAt?: string;
  complianceFooter?: string;
  authorTag?: string;
}

/** 向量级内联 SVG 3年营收/净利增速柱状图（确保 2x PNG 导出零模糊） */
const MiniTrendSvgChart: React.FC<{ series: any[]; isDark: boolean }> = ({ series, isDark }) => {
  const valid = series.filter((s) => s.rev_yoy != null || s.profit_yoy != null);
  if (!valid.length) return null;

  const vals: number[] = [];
  valid.forEach((s) => {
    if (s.rev_yoy != null) vals.push(Number(s.rev_yoy));
    if (s.profit_yoy != null) vals.push(Number(s.profit_yoy));
  });
  const maxAbs = Math.max(20, ...vals.map((v) => Math.abs(v)));
  const W = 640;
  const H = 96;
  const baseY = 56;
  const scale = 34 / maxAbs;
  const slotW = W / valid.length;
  const textCol = isDark ? '#CBD5E1' : '#475569';
  const axisCol = isDark ? 'rgba(148,163,184,0.35)' : '#CBD5E1';

  return (
    <div style={{ marginBottom: 8 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4, fontSize: 10.2, color: textCol }}>
        <span>近 3 年营收 vs 净利同比增速走势（%）</span>
        <span style={{ display: 'inline-flex', gap: 10 }}>
          <span><span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: 2, backgroundColor: '#3B82F6', marginRight: 4 }} />营收同比</span>
          <span><span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: 2, backgroundColor: '#DC2626', marginRight: 4 }} />净利同比</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="96" style={{ display: 'block', overflow: 'visible' }}>
        <line x1={0} y1={baseY} x2={W} y2={baseY} stroke={axisCol} strokeWidth={1} strokeDasharray="3 3" />
        {valid.map((row, idx) => {
          const cx = idx * slotW + slotW / 2;
          const rVal = row.rev_yoy != null ? Number(row.rev_yoy) : null;
          const pVal = row.profit_yoy != null ? Number(row.profit_yoy) : null;
          const rH = rVal != null ? Math.max(2, Math.abs(rVal) * scale) : 0;
          const pH = pVal != null ? Math.max(2, Math.abs(pVal) * scale) : 0;
          const rY = rVal != null && rVal >= 0 ? baseY - rH : baseY;
          const pY = pVal != null && pVal >= 0 ? baseY - pH : baseY;

          return (
            <g key={row.period || idx}>
              {rVal != null && (
                <>
                  <rect x={cx - 22} y={rY} width={18} height={rH} rx={2.5} fill={rVal >= 0 ? '#3B82F6' : '#64748B'} opacity={0.88} />
                  <text
                    x={cx - 13}
                    y={rVal >= 0 ? rY - 4 : rY + rH + 10}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontWeight="600"
                    fill={textCol}
                  >
                    {rVal > 0 ? `+${rVal}` : rVal}%
                  </text>
                </>
              )}
              {pVal != null && (
                <>
                  <rect x={cx + 4} y={pY} width={18} height={pH} rx={2.5} fill={pVal >= 0 ? '#DC2626' : '#16A34A'} opacity={0.92} />
                  <text
                    x={cx + 13}
                    y={pVal >= 0 ? pY - 4 : pY + pH + 10}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontWeight="700"
                    fill={pVal >= 0 ? (isDark ? '#FCA5A5' : '#B91C1C') : (isDark ? '#86EFAC' : '#15803D')}
                  >
                    {pVal > 0 ? `+${pVal}` : pVal}%
                  </text>
                </>
              )}
              <text x={cx} y={H - 2} textAnchor="middle" fontSize="10" fontWeight="700" fill={textCol}>
                {row.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

/** 向量级内联 SVG 历史估值水位温度尺 */
const ValuationRulerSvg: React.FC<{ percentile: number; label: string; isDark: boolean }> = ({
  percentile,
  label,
  isDark,
}) => {
  const clamped = Math.max(2, Math.min(98, percentile));
  const textCol = isDark ? '#CBD5E1' : '#475569';
  const dotCol = clamped <= 30 ? '#16A34A' : clamped >= 70 ? '#DC2626' : '#D97706';

  return (
    <div style={{ marginBottom: 4 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.4, color: textCol, marginBottom: 4 }}>
        <span>近 5 年历史估值水位尺</span>
        <span style={{ fontWeight: 700, color: dotCol }}>
          当前位于 {percentile.toFixed(1)}% 分位（{label}）
        </span>
      </div>
      <svg viewBox="0 0 640 34" width="100%" height="34" style={{ display: 'block' }}>
        <rect x={0} y={8} width={192} height={10} rx={5} fill="#16A34A" opacity={isDark ? 0.35 : 0.22} />
        <rect x={196} y={8} width={248} height={10} rx={2} fill="#D97706" opacity={isDark ? 0.35 : 0.22} />
        <rect x={448} y={8} width={192} height={10} rx={5} fill="#DC2626" opacity={isDark ? 0.35 : 0.22} />
        <line x1={194} y1={5} x2={194} y2={21} stroke={textCol} strokeWidth={1} opacity={0.4} />
        <line x1={446} y1={5} x2={446} y2={21} stroke={textCol} strokeWidth={1} opacity={0.4} />
        <circle cx={(clamped / 100) * 640} cy={13} r={7} fill={dotCol} stroke="#FFFFFF" strokeWidth={2} />
        <text x={4} y={32} fontSize="9.5" fill={textCol}>0% 极低估</text>
        <text x={194} y={32} textAnchor="middle" fontSize="9.5" fill={textCol}>30% 偏低线</text>
        <text x={446} y={32} textAnchor="middle" fontSize="9.5" fill={textCol}>70% 偏高线</text>
        <text x={636} y={32} textAnchor="end" fontSize="9.5" fill={textCol}>100% 极高估</text>
      </svg>
    </div>
  );
};

export const SingleStockTearSheetCard: React.FC<SingleStockTearSheetCardProps> = ({
  item,
  aiStock,
  updatedAt,
  complianceFooter,
  authorTag = '@dakang',
}) => {
  const [template, setTemplate] = useClientCardTemplate('stock_tearsheet', 'classic');
  const [exporting, setExporting] = useState(false);
  const [applyingAlert, setApplyingAlert] = useState(false);

  if (!item) return null;

  const pal = getClientCardPalette(template);
  const dk = pal.isDark;
  const va = item.valuation_anchors || {};
  const tr = item.trends || {};
  const ua = item.user_assumption || {};
  const mat = va.sensitivity_matrix;
  const series: any[] = tr.series || [];
  const formulas: any[] = va.formula_specs || [];
  const redFlags: any[] = item.red_flags || [];
  const df = item.deep_fundamentals || null;
  const bCanvas = df?.business_canvas || null;
  const iCtx = df?.industry_context || null;
  const tAudit = df?.three_stmt_audit || null;
  const pVerdict = df?.client_plain_verdict || null;
  const dualAxis = df?.dual_axis_score || null;
  const suggestedAlerts = df?.suggested_alerts || null;

  const handleApplyAlert = async () => {
    if (!suggestedAlerts?.available) return;
    const pureCode = String(item.code || item.canonical || '').replace(/^A:/i, '').replace(/[^0-9]/g, '').slice(0, 6);
    if (pureCode.length !== 6) {
      message.warning('仅支持 6 位 A 股代码套用看盘价格预警');
      return;
    }
    setApplyingAlert(true);
    try {
      const res = await apiFetch<{ ok: boolean }>('/api/client/watchlist/apply-alert', {
        method: 'POST',
        body: JSON.stringify({
          code: pureCode,
          name: item.name || pureCode,
          alert_low: suggestedAlerts.alert_low,
          alert_high: suggestedAlerts.alert_high,
        }),
      });
      if (res?.ok) {
        message.success(`已推送至看盘自选预警：低 ${suggestedAlerts.alert_low} / 高 ${suggestedAlerts.alert_high} 元`);
      }
    } catch (err: any) {
      message.error(err?.message || '推送看盘安全垫预警失败');
    } finally {
      setApplyingAlert(false);
    }
  };
  const hasDeep = Boolean(df);
  const secIdx = (n: number) => String(hasDeep ? n + 1 : n).padStart(2, '0');

  const heroStats: CardHeroStat[] = [
    {
      label: `${item.canonical} 现价 / 涨跌`,
      value: `${item.price != null ? `${item.currency_symbol}${item.price}` : '--'} (${fmtPct(item.pct)})`,
      tone: (item.pct ?? 0) >= 0 ? 'up' : 'down',
    },
    {
      label: '白盒核心估值锚',
      value: va.quick_anchor || '--',
      tone: 'neutral',
    },
    {
      label: '盈利趋势 / 质量评级',
      value: `${tr.trend_label || '待补'} · ${tr.quality_grade || 'N/A'}级`,
      tone: tr.trend_code === 'accelerating' || tr.trend_code === 'resilient' ? 'up' : 'neutral',
    },
  ];

  const handleExport = async (copyToClipboard: boolean) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'clean-single-stock-tearsheet',
        filename: `L2单票深度体检_${item.name}_${(updatedAt || '').slice(0, 10) || 'report'}.png`,
        copyToClipboard,
        cardLabel: `${item.name} L2 单票一页纸深度体检卡`,
      });
    } finally {
      setExporting(false);
    }
  };

  return (
    <Space direction="vertical" size={10} style={{ width: '100%' }}>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 8,
          background: '#f8fafc',
          border: '1px solid #e2e8f0',
          borderRadius: 8,
          padding: '8px 12px',
        }}
      >
        <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
        <Space wrap size={6}>
          {suggestedAlerts?.available && (
            <Button size="small" icon={<BellOutlined />} loading={applyingAlert} onClick={handleApplyAlert}>
              设为看盘安全垫预警 ({suggestedAlerts.alert_low}~{suggestedAlerts.alert_high})
            </Button>
          )}
          <Button size="small" type="primary" icon={<CopyOutlined />} loading={exporting} onClick={() => handleExport(true)}>
            复制「{item.name}」单票卡发微信
          </Button>
          <Button size="small" icon={<DownloadOutlined />} loading={exporting} onClick={() => handleExport(false)}>
            下载 PNG
          </Button>
        </Space>
      </div>

      <ClientReportCanvas
        elementId="clean-single-stock-tearsheet"
        template={template}
        viewMode="full"
        eyebrow={`单票一页纸深度体检（L2 白盒拆解 · ${item.paradigm_short_tag}）`}
        metaRight={`${(updatedAt || '').slice(0, 10)} · ${authorTag}`}
        headline={`${item.name}（${item.canonical}）：基本面验真与隐含预期测算`}
        subtitle={`${va.quadrant?.label || item.paradigm_name} · ${item.ths_l1 ? `${item.ths_l1}/${item.ths_l2}` : item.market === 'HK' ? '港股核心标的' : 'A股标的'}`}
        heroStats={heroStats}
        complianceFooter={complianceFooter}
        bodyGap={14}
      >
        {/* 01 生意本质画布与宏观周期映射（P2 四层说服力 Layer 1 & Layer 2） */}
        {hasDeep && (
          <div>
            <CardSectionHeader
              template={template}
              index="01"
              title="生意本质画布与宏观周期映射"
              rightMeta={bCanvas?.business_model_tag || iCtx?.macro_bucket || 'F10 主营拆解'}
            />
            <div
              style={{
                backgroundColor: pal.panelBg,
                border: pal.panelBorder,
                borderRadius: 10,
                padding: '10px 12px',
                display: 'flex',
                flexDirection: 'column',
                gap: 9,
              }}
            >
              {/* Layer 2 宏观与行业周期状态条 */}
              {iCtx && (
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 6,
                    backgroundColor: pal.subtleBg,
                    borderRadius: 7,
                    padding: '6px 10px',
                    fontSize: 10.9,
                  }}
                >
                  <div style={{ color: pal.cardText }}>
                    <strong>宏观归类：</strong>
                    {iCtx.macro_bucket}
                    <span
                      style={{
                        marginLeft: 6,
                        padding: '1px 6px',
                        borderRadius: 4,
                        fontWeight: 700,
                        fontSize: 10.2,
                        backgroundColor:
                          iCtx.macro_bias === '顺风'
                            ? (dk ? 'rgba(22,163,74,0.22)' : '#DCFCE7')
                            : iCtx.macro_bias === '逆风'
                            ? (dk ? 'rgba(220,38,38,0.22)' : '#FEE2E2')
                            : (dk ? 'rgba(217,119,6,0.22)' : '#FEF3C7'),
                        color:
                          iCtx.macro_bias === '顺风'
                            ? (dk ? '#86EFAC' : '#15803D')
                            : iCtx.macro_bias === '逆风'
                            ? (dk ? '#FCA5A5' : '#B91C1C')
                            : (dk ? '#FDE68A' : '#92400E'),
                      }}
                    >
                      宏观{iCtx.macro_bias}
                    </span>
                    {iCtx.macro_reason ? (
                      <span style={{ marginLeft: 6, color: pal.subText }}>{iCtx.macro_reason}</span>
                    ) : null}
                  </div>
                  {iCtx.industry_rank_text && (
                    <div style={{ fontSize: 10.4, color: pal.mutedText }}>{iCtx.industry_rank_text}</div>
                  )}
                </div>
              )}

              {/* Layer 1 主营产品收入与毛利率可视化条 */}
              {Array.isArray(bCanvas?.products) && bCanvas.products.length > 0 ? (
                <div>
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      fontSize: 10.4,
                      color: pal.mutedText,
                      marginBottom: 5,
                    }}
                  >
                    <span>主营业务赚钱结构（报告期 {bCanvas.report_period || '--'}）</span>
                    {bCanvas.overseas_ratio_pct != null && (
                      <span>境外收入占比：{bCanvas.overseas_ratio_pct}%</span>
                    )}
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                    {bCanvas.products.slice(0, 4).map((p: any, idx: number) => {
                      const ratio = Math.max(2, Math.min(100, Number(p.rev_ratio_pct || 0)));
                      return (
                        <div key={idx} style={{ fontSize: 10.8 }}>
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              marginBottom: 2,
                              fontVariantNumeric: 'tabular-nums',
                            }}
                          >
                            <span style={{ fontWeight: 600, color: pal.cardText }}>{p.name}</span>
                            <span style={{ color: pal.subText }}>
                              营收占比 <strong style={{ color: pal.cardText }}>{p.rev_ratio_pct != null ? `${p.rev_ratio_pct}%` : '--'}</strong>
                              {p.gross_margin_pct != null ? ` · 毛利率 ${p.gross_margin_pct}%` : ''}
                              {p.profit_ratio_pct != null ? ` · 贡献利润 ${p.profit_ratio_pct}%` : ''}
                            </span>
                          </div>
                          <div
                            style={{
                              height: 6,
                              borderRadius: 3,
                              backgroundColor: dk ? 'rgba(148,163,184,0.18)' : '#E2E8F0',
                              overflow: 'hidden',
                            }}
                          >
                            <div
                              style={{
                                width: `${ratio}%`,
                                height: '100%',
                                borderRadius: 3,
                                backgroundColor: idx === 0 ? (dk ? '#D4B46A' : '#2563EB') : (dk ? '#64748B' : '#60A5FA'),
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : bCanvas?.main_business_desc ? (
                <div style={{ fontSize: 11, color: pal.subText, lineHeight: 1.5 }}>{bCanvas.main_business_desc}</div>
              ) : null}
            </div>
          </div>
        )}

        {/* 近 3 年财务趋势与三表前瞻排雷 */}
        <div>
          <CardSectionHeader
            template={template}
            index={secIdx(1)}
            title={hasDeep ? '财务趋势、三表前瞻排雷与筹码' : '近 3 年财务趋势与盈利质量验真'}
            rightMeta={`毛利率：${tr.gm_trend || '待观察'}`}
          />
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 12px',
            }}
          >
            {series.length > 0 && <MiniTrendSvgChart series={series} isDark={dk} />}

            {series.length > 0 ? (
              <div style={{ marginBottom: 8 }}>
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '0.85fr 1fr 1fr 0.9fr 0.85fr 0.85fr',
                    gap: 6,
                    paddingBottom: 6,
                    fontSize: 10.6,
                    fontWeight: 700,
                    color: pal.mutedText,
                    borderBottom: `1px solid ${pal.hairline}`,
                  }}
                >
                  <span>报告期</span>
                  <span style={{ textAlign: 'right' }}>营收同比</span>
                  <span style={{ textAlign: 'right' }}>净利同比</span>
                  <span style={{ textAlign: 'right' }}>毛利率</span>
                  <span style={{ textAlign: 'right' }}>ROE</span>
                  <span style={{ textAlign: 'right' }}>净现比</span>
                </div>
                {series.map((row: any, idx: number) => (
                  <div
                    key={row.period || idx}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '0.85fr 1fr 1fr 0.9fr 0.85fr 0.85fr',
                      gap: 6,
                      padding: '6px 0',
                      fontSize: 11.2,
                      fontVariantNumeric: 'tabular-nums',
                      borderBottom: idx === series.length - 1 ? 'none' : `1px solid ${pal.hairline}`,
                    }}
                  >
                    <span style={{ fontWeight: 700, color: pal.cardText }}>{row.label}</span>
                    <span
                      style={{
                        textAlign: 'right',
                        fontWeight: 600,
                        color: row.rev_yoy == null ? pal.mutedText : row.rev_yoy >= 0 ? pal.upText : pal.downText,
                      }}
                    >
                      {row.rev_yoy != null ? `${row.rev_yoy > 0 ? '+' : ''}${row.rev_yoy}%` : '--'}
                    </span>
                    <span
                      style={{
                        textAlign: 'right',
                        fontWeight: 700,
                        color: row.profit_yoy == null ? pal.mutedText : row.profit_yoy >= 0 ? pal.upText : pal.downText,
                      }}
                    >
                      {row.profit_yoy != null ? `${row.profit_yoy > 0 ? '+' : ''}${row.profit_yoy}%` : '--'}
                    </span>
                    <span style={{ textAlign: 'right', color: pal.cardText }}>
                      {row.gross_margin != null ? `${row.gross_margin}%` : '--'}
                    </span>
                    <span style={{ textAlign: 'right', color: pal.cardText }}>
                      {row.roe != null ? `${row.roe}%` : '--'}
                    </span>
                    <span style={{ textAlign: 'right', color: pal.subText }}>
                      {row.ocf_to_np != null ? `${row.ocf_to_np}x` : '--'}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div style={{ fontSize: 11.2, color: pal.mutedText, marginBottom: 8 }}>
                暂无足够连续多期财报序列，以下基于最新公开财务指标评估。
              </div>
            )}

            <div
              style={{
                backgroundColor: pal.subtleBg,
                borderRadius: 7,
                padding: '7px 10px',
                fontSize: 11.2,
                lineHeight: 1.55,
                color: pal.cardText,
              }}
            >
              <strong>质量总评（{tr.quality_grade || 'N/A'}级）：</strong>
              {tr.trend_detail}；{tr.quality_note}。
            </div>

            {Array.isArray(va.health_checks) && va.health_checks.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
                {va.health_checks.map((hc: any) => {
                  const isRed = hc.status === 'red';
                  const isYellow = hc.status === 'yellow';
                  const bg = isRed
                    ? (dk ? 'rgba(220,38,38,0.18)' : '#FEF2F2')
                    : isYellow
                    ? (dk ? 'rgba(217,119,6,0.18)' : '#FFFBEB')
                    : (dk ? 'rgba(22,163,74,0.18)' : '#F0FDF4');
                  const bd = isRed
                    ? (dk ? 'rgba(248,113,113,0.4)' : '#FECACA')
                    : isYellow
                    ? (dk ? 'rgba(251,191,36,0.4)' : '#FDE68A')
                    : (dk ? 'rgba(74,222,128,0.4)' : '#BBF7D0');
                  const fg = isRed
                    ? (dk ? '#FCA5A5' : '#B91C1C')
                    : isYellow
                    ? (dk ? '#FDE68A' : '#92400E')
                    : (dk ? '#86EFAC' : '#15803D');
                  const dot = isRed ? '#DC2626' : isYellow ? '#D97706' : '#16A34A';
                  return (
                    <div
                      key={hc.key}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 5,
                        backgroundColor: bg,
                        border: `1px solid ${bd}`,
                        borderRadius: 6,
                        padding: '4px 8px',
                        fontSize: 10.5,
                        color: fg,
                      }}
                    >
                      <span style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: dot, display: 'inline-block' }} />
                      <span style={{ fontWeight: 700 }}>{hc.label} {hc.value}</span>
                      <span style={{ opacity: 0.88 }}>· {hc.note}</span>
                    </div>
                  );
                })}
              </div>
            )}
            {/* Layer 3 三表前瞻排雷四宫格 + 股东/解禁提示 */}
            {tAudit && (
              <div style={{ marginTop: 9, paddingTop: 9, borderTop: `1px dashed ${pal.hairline}` }}>
                {!tAudit.is_financial_exempt && (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6, marginBottom: 7 }}>
                    <div style={{ backgroundColor: pal.subtleBg, borderRadius: 7, padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>
                      <div style={{ fontSize: 9.8, color: pal.mutedText }}>真实自由现金流(FCF)</div>
                      <div style={{ fontSize: 12, fontWeight: 700, color: (tAudit.fcf?.fcf_yi ?? 0) >= 0 ? pal.cardText : pal.downText, marginTop: 2 }}>
                        {tAudit.fcf?.fcf_yi != null ? `${tAudit.fcf.fcf_yi}亿` : '--'}
                      </div>
                      <div style={{ fontSize: 9.6, color: pal.subText }}>
                        {tAudit.fcf?.fcf_yield_pct != null ? `收益率 ${tAudit.fcf.fcf_yield_pct}%` : (tAudit.fcf?.period || '年报口径')}
                      </div>
                    </div>
                    <div style={{ backgroundColor: pal.subtleBg, borderRadius: 7, padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>
                      <div style={{ fontSize: 9.8, color: pal.mutedText }}>合同负债(在手订单)</div>
                      <div style={{ fontSize: 12, fontWeight: 700, color: pal.cardText, marginTop: 2 }}>
                        {tAudit.contract_liab?.value_yi != null ? `${tAudit.contract_liab.value_yi}亿` : '--'}
                      </div>
                      <div style={{ fontSize: 9.6, color: (tAudit.contract_liab?.yoy_pct ?? 0) >= 0 ? pal.upText : pal.downText }}>
                        {tAudit.contract_liab?.yoy_pct != null ? `同比 ${tAudit.contract_liab.yoy_pct > 0 ? '+' : ''}${tAudit.contract_liab.yoy_pct}%` : '暂无同比'}
                      </div>
                    </div>
                    <div style={{ backgroundColor: pal.subtleBg, borderRadius: 7, padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>
                      <div style={{ fontSize: 9.8, color: pal.mutedText }}>账面净现金</div>
                      <div style={{ fontSize: 12, fontWeight: 700, color: (tAudit.net_cash?.net_cash_yi ?? 0) >= 0 ? pal.cardText : pal.downText, marginTop: 2 }}>
                        {tAudit.net_cash?.net_cash_yi != null ? `${tAudit.net_cash.net_cash_yi}亿` : '--'}
                      </div>
                      <div style={{ fontSize: 9.6, color: pal.subText }}>
                        {tAudit.net_cash?.to_mkt_cap_pct != null ? `占市值 ${tAudit.net_cash.to_mkt_cap_pct}%` : '货币-有息负债'}
                      </div>
                    </div>
                    <div style={{ backgroundColor: pal.subtleBg, borderRadius: 7, padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>
                      <div style={{ fontSize: 9.8, color: pal.mutedText }}>研发投入强度</div>
                      <div style={{ fontSize: 12, fontWeight: 700, color: pal.cardText, marginTop: 2 }}>
                        {tAudit.rd_intensity?.rd_ratio_pct != null ? `${tAudit.rd_intensity.rd_ratio_pct}%` : '--'}
                      </div>
                      <div style={{ fontSize: 9.6, color: pal.subText }}>
                        {tAudit.rd_intensity?.rd_yi != null ? `研发 ${tAudit.rd_intensity.rd_yi}亿` : '占营收比'}
                      </div>
                    </div>
                  </div>
                )}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 10.6, color: pal.subText }}>
                  {tAudit.holders?.summary && (
                    <div>
                      <strong style={{ color: pal.cardText }}>筹码与大资金（{tAudit.holders.report_date || '最新季报'}）：</strong>
                      {tAudit.holders.summary}
                    </div>
                  )}
                  {tAudit.unlocks?.summary && (
                    <div style={{ color: tAudit.unlocks.has_upcoming_6m ? (dk ? '#FCA5A5' : '#B91C1C') : pal.subText }}>
                      <strong>限售解禁排雷：</strong>
                      {tAudit.unlocks.summary}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 白盒估值算式与 3×3 隐含预期矩阵 */}
        <div>
          <CardSectionHeader
            template={template}
            index={secIdx(2)}
            title="白盒估值算式与 3×3 隐含预期矩阵"
            rightMeta={
              va.history_valid
                ? `样本 ${va.sample_days} 交易日`
                : va.watermark_label || (va.watermark_code === 'new_sample' ? '次新样本熔断保护' : '历史分位已隔离')
            }
          />

          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 12px',
              display: 'flex',
              flexDirection: 'column',
              gap: 10,
            }}
          >
            {va.history_valid && va.percentile != null ? (
              <ValuationRulerSvg
                percentile={Number(va.percentile)}
                label={va.watermark_label || ''}
                isDark={dk}
              />
            ) : va.history_warning ? (
              <div
                style={{
                  backgroundColor: dk ? 'rgba(217,119,6,0.18)' : '#FFFBEB',
                  border: `1px solid ${dk ? 'rgba(217,119,6,0.4)' : '#FDE68A'}`,
                  borderRadius: 7,
                  padding: '6px 10px',
                  fontSize: 11,
                  color: dk ? '#FDE68A' : '#92400E',
                }}
              >
                <strong>样本置信度提示：</strong>
                {va.history_warning}
              </div>
            ) : null}

            {va.reverse_expectation && Array.isArray(va.reverse_expectation.cases) && va.reverse_expectation.cases.length >= 3 && (
              <div
                style={{
                  backgroundColor: dk ? 'rgba(37,99,235,0.14)' : '#F8FAFC',
                  border: `1px solid ${dk ? 'rgba(96,165,250,0.35)' : '#CBD5E1'}`,
                  borderRadius: 8,
                  padding: '8px 10px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, fontSize: 10.8 }}>
                  <strong style={{ color: pal.cardText }}>
                    反向隐含预期求解（当前 {va.reverse_expectation.multiple_label} {va.reverse_expectation.current_multiple}x 倒推同业稳态）
                  </strong>
                  <span style={{ fontSize: 10.2, fontWeight: 600, color: dk ? '#93C5FD' : '#1D4ED8' }}>
                    {va.reverse_expectation.pricing_tone}
                  </span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6 }}>
                  {va.reverse_expectation.cases.map((rc: any, idx: number) => {
                    const neg = (rc.implied_change_pct ?? 0) < 0;
                    return (
                      <div
                        key={idx}
                        style={{
                          backgroundColor: pal.panelBg,
                          border: `1px solid ${pal.hairline}`,
                          borderRadius: 6,
                          padding: '6px 8px',
                          textAlign: 'center',
                          fontVariantNumeric: 'tabular-nums',
                        }}
                      >
                        <div style={{ fontSize: 10.2, color: pal.mutedText }}>
                          {rc.label} ({rc.peer_multiple}x)
                        </div>
                        <div
                          style={{
                            fontSize: 12.2,
                            fontWeight: 700,
                            marginTop: 2,
                            color: neg ? pal.downText : pal.upText,
                          }}
                        >
                          隐含{va.reverse_expectation.unit_name === '每股净资产' ? '净资产' : '盈利'}{' '}
                          {rc.implied_change_pct > 0 ? `+${rc.implied_change_pct}%` : `${rc.implied_change_pct}%`}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {formulas.length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {formulas.map((f: any, idx: number) => (
                  <div
                    key={idx}
                    style={{
                      backgroundColor: pal.subtleBg,
                      borderRadius: 7,
                      padding: '7px 10px',
                      fontSize: 11.1,
                      lineHeight: 1.5,
                    }}
                  >
                    <div style={{ fontWeight: 700, color: pal.cardText }}>
                      {f.anchor_name}：{f.formula}
                    </div>
                    <div style={{ fontSize: 10.4, color: pal.mutedText }}>{f.basis}</div>
                  </div>
                ))}
              </div>
            )}

            {mat && (
              <div>
                <div style={{ fontSize: 11, fontWeight: 700, color: pal.cardText, marginBottom: 6 }}>
                  3×3 情景敏感性矩阵（纵轴：{mat.multiple_label} 倍数 × 横轴：未来 1 年盈利增速｜口径：{mat.growth_source}）
                </div>
                <div
                  style={{
                    border: `1px solid ${pal.hairline}`,
                    borderRadius: 8,
                    overflow: 'hidden',
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '1.15fr 1fr 1fr 1fr',
                      backgroundColor: pal.subtleBg,
                      borderBottom: `1px solid ${pal.hairline}`,
                      fontSize: 10.6,
                      fontWeight: 700,
                      color: pal.mutedText,
                      padding: '6px 8px',
                    }}
                  >
                    <span>估值倍数 \ 增速</span>
                    {(mat.col_headers || []).map((ch: string, ci: number) => (
                      <span key={ci} style={{ textAlign: 'center' }}>
                        {ch}
                      </span>
                    ))}
                  </div>
                  {(mat.rows || []).map((row: any, ri: number) => (
                    <div
                      key={ri}
                      style={{
                        display: 'grid',
                        gridTemplateColumns: '1.15fr 1fr 1fr 1fr',
                        borderBottom: ri === mat.rows.length - 1 ? 'none' : `1px solid ${pal.hairline}`,
                        alignItems: 'center',
                      }}
                    >
                      <div style={{ padding: '7px 8px', fontSize: 10.8, fontWeight: 700, color: pal.cardText }}>
                        {row.row_label} ({row.multiple}x)
                      </div>
                      {(row.cells || []).map((cell: any, ci: number) => {
                        const matched = Boolean(cell.is_current_match);
                        const pos = (cell.upside_pct ?? 0) >= 0;
                        return (
                          <div
                            key={ci}
                            style={{
                              padding: '7px 6px',
                              textAlign: 'center',
                              backgroundColor: matched
                                ? (dk ? 'rgba(212,180,106,0.22)' : '#EFF6FF')
                                : 'transparent',
                              borderLeft: `1px solid ${pal.hairline}`,
                              outline: matched ? `1.5px solid ${dk ? '#D4B46A' : '#2563EB'}` : 'none',
                              outlineOffset: -1,
                            }}
                          >
                            <div style={{ fontSize: 11.4, fontWeight: 700, color: pal.cardText }}>
                              {item.currency_symbol}{cell.implied_price}
                            </div>
                            <div
                              style={{
                                fontSize: 10,
                                fontWeight: 600,
                                color: matched ? (dk ? '#FDE68A' : '#1D4ED8') : pos ? pal.upText : pal.downText,
                              }}
                            >
                              {matched ? '当前价落点' : `${cell.upside_pct > 0 ? '+' : ''}${cell.upside_pct}%`}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </div>

                <div
                  style={{
                    marginTop: 7,
                    fontSize: 11.2,
                    lineHeight: 1.55,
                    color: pal.cardText,
                    paddingLeft: 8,
                    borderLeft: `3px solid ${dk ? '#D4B46A' : '#2563EB'}`,
                  }}
                >
                  <strong>隐含预期解读：</strong>
                  {mat.implied_expectation_text}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 核心逻辑、红蓝对抗与大白话配置建议 */}
        <div>
          <CardSectionHeader
            template={template}
            index={secIdx(3)}
            title={pVerdict ? '核心逻辑、红蓝对抗与具体配置建议' : '核心逻辑、红蓝对抗与证伪边界'}
            rightMeta={item.paradigm_short_tag}
          />
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 12px',
              display: 'flex',
              flexDirection: 'column',
              gap: 7,
              fontSize: 11.3,
              lineHeight: 1.55,
              color: pal.cardText,
            }}
          >
            {ua.custom_verdict && (
              <div>
                <strong>投顾核心定调：</strong>
                {ua.custom_verdict}
              </div>
            )}
            {aiStock?.market_pricing_why && (
              <div
                style={{
                  backgroundColor: pal.subtleBg,
                  borderRadius: 7,
                  padding: '6px 9px',
                  fontSize: 11.1,
                }}
              >
                <strong>市场为何给当下倍数：</strong>
                {aiStock.market_pricing_why}
              </div>
            )}
            {(Array.isArray(aiStock?.bull_points) && aiStock.bull_points.length > 0) ||
            (Array.isArray(aiStock?.bear_points) && aiStock.bear_points.length > 0) ? (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div
                  style={{
                    backgroundColor: dk ? 'rgba(22,163,74,0.12)' : '#F0FDF4',
                    border: `1px solid ${dk ? 'rgba(74,222,128,0.3)' : '#BBF7D0'}`,
                    borderRadius: 7,
                    padding: '6px 9px',
                    fontSize: 10.9,
                  }}
                >
                  <div style={{ fontWeight: 700, color: dk ? '#86EFAC' : '#15803D', marginBottom: 3 }}>
                    红方多头论据
                  </div>
                  {(aiStock?.bull_points || []).map((bp: string, i: number) => (
                    <div key={i}>• {bp}</div>
                  ))}
                </div>
                <div
                  style={{
                    backgroundColor: dk ? 'rgba(220,38,38,0.12)' : '#FEF2F2',
                    border: `1px solid ${dk ? 'rgba(248,113,113,0.3)' : '#FECACA'}`,
                    borderRadius: 7,
                    padding: '6px 9px',
                    fontSize: 10.9,
                  }}
                >
                  <div style={{ fontWeight: 700, color: dk ? '#FCA5A5' : '#B91C1C', marginBottom: 3 }}>
                    蓝方空头质疑
                  </div>
                  {(aiStock?.bear_points || []).map((bp: string, i: number) => (
                    <div key={i}>• {bp}</div>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {aiStock?.business_model && (
                  <div>
                    <strong>商业模式：</strong>
                    {aiStock.business_model}
                  </div>
                )}
                {Array.isArray(aiStock?.moat_points) && aiStock.moat_points.length > 0 && (
                  <div>
                    <strong>核心护城河：</strong>
                    {aiStock.moat_points.join('；')}
                  </div>
                )}
                {aiStock?.core_contradiction && (
                  <div>
                    <strong>当下核心矛盾：</strong>
                    {aiStock.core_contradiction}
                  </div>
                )}
              </>
            )}
            {aiStock?.core_bet && (
              <div>
                <strong>当下核心赌注：</strong>
                {aiStock.core_bet}
              </div>
            )}
            {aiStock?.falsification_line && (
              <div style={{ color: dk ? '#FDE68A' : '#92400E' }}>
                <strong>逻辑证伪线：</strong>
                {aiStock.falsification_line}
              </div>
            )}
            <div>
              <strong>下季必盯观测点：</strong>
              {ua.custom_catalyst ? `${ua.custom_catalyst}；` : ''}
              {(aiStock?.watch_metrics && aiStock.watch_metrics.length > 0
                ? aiStock.watch_metrics
                : item.manual_anchors || ['营收/利润增速兑现与毛利率变化']
              ).join(' · ')}
            </div>
            {dualAxis && (
              <div
                style={{
                  backgroundColor: pal.subtleBg,
                  border: `1px solid ${pal.hairline}`,
                  borderRadius: 8,
                  padding: '8px 10px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 4,
                  fontSize: 10.9,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
                  <strong style={{ color: pal.cardText }}>好坏轴 × 价值轴双轴坐标：{dualAxis.quadrant_tag}</strong>
                  <span style={{ fontVariantNumeric: 'tabular-nums', fontWeight: 700, color: dk ? '#93C5FD' : '#1D4ED8' }}>
                    好坏轴 {dualAxis.quality_score}/100 · 价值轴 {dualAxis.value_score}/100
                    {dualAxis.roic_pct != null ? ` · ROIC ${dualAxis.roic_pct}%` : ''}
                  </span>
                </div>
                {dualAxis.tracking_metric && (
                  <div style={{ color: pal.subText }}>
                    <strong>唯一核心跟踪指标：</strong>{dualAxis.tracking_metric}
                  </div>
                )}
                {suggestedAlerts?.available && (
                  <div style={{ color: pal.mutedText, fontSize: 10.3 }}>
                    <strong>客观观察带：</strong>{suggestedAlerts.alert_low} ~ {suggestedAlerts.alert_high} 元（{suggestedAlerts.rationale}）
                  </div>
                )}
              </div>
            )}
            {pVerdict && (
              <div
                style={{
                  backgroundColor: pal.highlightBoxBg,
                  border: pal.highlightBoxBorder,
                  borderRadius: 8,
                  padding: '8px 10px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 4,
                  fontSize: 11.1,
                  lineHeight: 1.55,
                }}
              >
                <div style={{ fontWeight: 700, color: pal.highlightTitle, fontSize: 11.4 }}>
                  大白话具体配置与观察建议
                </div>
                <div><strong>值不值：</strong>{pVerdict.worth_it}</div>
                <div><strong>赌什么与怕什么：</strong>{pVerdict.bet_and_fear}</div>
                <div><strong>组合角色与纪律：</strong>{pVerdict.portfolio_role}</div>
              </div>
            )}
            {redFlags.length > 0 && (
              <div
                style={{
                  backgroundColor: dk ? 'rgba(242,99,99,0.14)' : '#FEF2F2',
                  borderRadius: 7,
                  padding: '6px 9px',
                  fontSize: 10.8,
                  color: dk ? '#FCA5A5' : '#991B1B',
                }}
              >
                <strong>客观风险提示：</strong>
                {redFlags.map((rf: any) => rf.text).join('；')}
              </div>
            )}
          </div>
        </div>
      </ClientReportCanvas>
    </Space>
  );
};
