import React, { useState } from 'react';
import { Button, Segmented, Space } from 'antd';
import { CopyOutlined, DownloadOutlined } from '@ant-design/icons';
import { fmtPct } from '../../api';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import { CardSectionHeader } from '../../components/ClientCardPrimitives';
import { CardHeroStat } from '../../utils/complianceGuard';
import { exportCardElementToPng } from '../../utils/cardExport';

interface StockMatrixClientCardProps {
  data: any;
  aiStocks?: Record<string, any>;
  authorTag?: string;
}

const TREND_STYLE: Record<string, { bg: string; color: string; darkBg: string; darkColor: string }> = {
  accelerating: { bg: '#DCFCE7', color: '#15803D', darkBg: 'rgba(34,197,94,0.18)', darkColor: '#86EFAC' },
  resilient: { bg: '#DBEAFE', color: '#1D4ED8', darkBg: 'rgba(59,130,246,0.20)', darkColor: '#93C5FD' },
  turnaround: { bg: '#FEF3C7', color: '#B45309', darkBg: 'rgba(212,180,106,0.22)', darkColor: '#FDE68A' },
  decelerating: { bg: '#F1F5F9', color: '#475569', darkBg: 'rgba(148,163,184,0.18)', darkColor: '#CBD5E1' },
  under_pressure: { bg: '#FEE2E2', color: '#B91C1C', darkBg: 'rgba(242,99,99,0.20)', darkColor: '#FCA5A5' },
  insufficient: { bg: '#F1F5F9', color: '#64748B', darkBg: 'rgba(148,163,184,0.16)', darkColor: '#94A3B8' },
};

const QUADRANT_ACCENT: Record<string, string> = {
  dividend_fortress: '#D97706',
  value_quality: '#16A34A',
  quality_watch: '#2563EB',
  turnaround_check: '#EA580C',
  growth_new: '#7C3AED',
};

export const StockMatrixClientCard: React.FC<StockMatrixClientCardProps> = ({
  data,
  aiStocks = {},
  authorTag = '@dakang',
}) => {
  const [template, setTemplate] = useClientCardTemplate('stock_research', 'classic');
  const [groupMode, setGroupMode] = useState<'quadrant' | 'sector'>('quadrant');
  const [exporting, setExporting] = useState(false);

  const items: any[] = data?.items || [];
  const groups: any[] = data?.groups || [];
  const quadrants: any[] = data?.quadrants || [];
  const summary = data?.summary_counts || {};
  const pal = getClientCardPalette(template);
  const dk = pal.isDark;

  const nonHistCount =
    (summary.paradigm_shift ?? 0) + (summary.hk_px_only ?? 0) + (summary.data_gap ?? 0);

  const heroStats: CardHeroStat[] = [
    {
      label: '研究覆盖标的',
      value: `${data?.count ?? items.length} 家 (A${data?.a_count ?? 0}/H${data?.hk_count ?? 0})`,
      tone: 'neutral',
    },
    {
      label: '低估 / 高息防线',
      value: `${summary.low ?? 0} 家偏低`,
      tone: (summary.low ?? 0) > 0 ? 'up' : 'neutral',
    },
    {
      label: '中枢 / 高位 / 特殊',
      value: `${summary.mid ?? 0}中 · ${summary.high ?? 0}高 · ${summary.new_sample ?? 0}次新${nonHistCount > 0 ? ` · ${nonHistCount}范式/无分位` : ''}`,
      tone: 'neutral',
    },
  ];

  const handleExport = async (copyToClipboard: boolean) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'clean-stock-matrix-card',
        filename: `L1跨市场基本面总览_${groupMode}_${template}_${(data?.updated_at || '').slice(0, 10) || 'report'}.png`,
        copyToClipboard,
        cardLabel: 'L1 跨市场基本面与估值总览长图',
      });
    } finally {
      setExporting(false);
    }
  };

  const renderStockRows = (list: any[]) => (
    <div
      style={{
        backgroundColor: pal.panelBg,
        border: pal.panelBorder,
        borderRadius: 10,
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: '1.35fr 0.78fr 1.05fr 1.12fr 1.65fr',
          gap: 6,
          padding: '8px 11px',
          fontSize: 10.6,
          fontWeight: 700,
          color: pal.mutedText,
          borderBottom: `1px solid ${pal.hairline}`,
          backgroundColor: pal.subtleBg,
        }}
      >
        <span>标的 / 赛道</span>
        <span style={{ textAlign: 'right' }}>现价 / 涨跌</span>
        <span style={{ textAlign: 'center' }}>3年趋势 / 质量</span>
        <span style={{ textAlign: 'right' }}>白盒估值锚</span>
        <span>核心判断 / 必盯指标</span>
      </div>

      {list.map((it: any, rIdx: number) => {
        const va = it.valuation_anchors || {};
        const tr = it.trends || {};
        const ua = it.user_assumption || {};
        const ai = aiStocks[it.canonical] || {};
        const tSt = TREND_STYLE[tr.trend_code || 'insufficient'] || TREND_STYLE.insufficient;
        const up = (it.pct ?? 0) >= 0;

        const noHistPrefix =
          va.watermark_code === 'new_sample'
            ? '次新样本不足'
            : va.watermark_code === 'paradigm_shift'
              ? '范式切换'
              : va.watermark_code === 'hk_px_only'
                ? '港股同业锚'
                : '历史样本暂缺';
        const oneLiner =
          ua.custom_verdict ||
          ua.custom_catalyst ||
          ai.one_liner ||
          (!va.history_valid
            ? `${noHistPrefix} · 盯${(it.manual_anchors || ['景气度与PEG'])[0]}`
            : (va.dividend_floors?.[0]
                ? `${va.dividend_floors[0].target_yield_pct}%股息垫≈${it.currency_symbol}${va.dividend_floors[0].implied_price}`
                : (it.manual_anchors || ['盯下季盈利兑现'])[0]));

        return (
          <div
            key={it.canonical}
            style={{
              display: 'grid',
              gridTemplateColumns: '1.35fr 0.78fr 1.05fr 1.12fr 1.65fr',
              gap: 6,
              alignItems: 'center',
              padding: '8px 11px',
              fontSize: 11.2,
              borderBottom: rIdx === list.length - 1 ? 'none' : `1px solid ${pal.hairline}`,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 700, color: pal.cardText, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {it.name}
              </div>
              <div style={{ fontSize: 10.2, color: pal.mutedText, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {it.canonical} · {it.paradigm_short_tag}
              </div>
            </div>

            <div style={{ textAlign: 'right' }}>
              <div style={{ fontWeight: 700, color: pal.cardText, whiteSpace: 'nowrap' }}>
                {it.price != null ? `${it.currency_symbol}${it.price}` : '--'}
              </div>
              <div style={{ fontSize: 10.2, fontWeight: 600, color: up ? pal.upText : pal.downText, whiteSpace: 'nowrap' }}>
                {fmtPct(it.pct)}
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
              <span
                style={{
                  display: 'inline-block',
                  padding: '1px 6px',
                  borderRadius: 4,
                  fontSize: 10.1,
                  fontWeight: 700,
                  whiteSpace: 'nowrap',
                  backgroundColor: dk ? tSt.darkBg : tSt.bg,
                  color: dk ? tSt.darkColor : tSt.color,
                }}
              >
                {tr.trend_label || '趋势待补'}
              </span>
              <span style={{ fontSize: 10, color: pal.mutedText, whiteSpace: 'nowrap' }}>
                质量 {tr.quality_grade || 'N/A'}
                {tr.ocf_to_np != null ? ` · 净现${tr.ocf_to_np}x` : (it.roe != null ? ` · ROE ${it.roe}%` : '')}
              </span>
            </div>

            <div style={{ textAlign: 'right' }}>
              <div style={{ fontWeight: 700, color: pal.cardText, fontSize: 11, whiteSpace: 'nowrap' }}>
                {va.quick_anchor || '--'}
              </div>
              <div style={{ fontSize: 10.1, color: pal.subText, whiteSpace: 'nowrap' }}>
                {va.watermark_label || (va.history_valid ? '--' : '历史分位已隔离')}
              </div>
            </div>

            <div
              style={{
                fontSize: 10.7,
                lineHeight: 1.4,
                color: pal.subText,
                wordBreak: 'break-word',
              }}
            >
              {oneLiner}
            </div>
          </div>
        );
      })}
    </div>
  );

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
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
        <Space wrap size={8}>
          <Segmented
            size="small"
            value={groupMode}
            onChange={(v) => setGroupMode(v as 'quadrant' | 'sector')}
            options={[
              { label: '四象限定位（推荐对客）', value: 'quadrant' },
              { label: '同赛道横向 PK', value: 'sector' },
            ]}
          />
          <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
        </Space>
        <Space wrap size={6}>
          <Button size="small" type="primary" icon={<CopyOutlined />} loading={exporting} onClick={() => handleExport(true)}>
            复制 L1 总览长图发微信
          </Button>
          <Button size="small" icon={<DownloadOutlined />} loading={exporting} onClick={() => handleExport(false)}>
            下载 PNG
          </Button>
        </Space>
      </div>

      <ClientReportCanvas
        elementId="clean-stock-matrix-card"
        template={template}
        viewMode="full"
        eyebrow="跨市场基本面与白盒估值总览（L1 首轮地图）"
        metaRight={`${(data?.updated_at || '').slice(0, 10)} · ${authorTag}`}
        headline={
          groupMode === 'quadrant'
            ? '核心关注标的：四象限基本面质量与估值水位地图'
            : '核心关注标的：同赛道横向 PK 与白盒估值锚总览'
        }
        subtitle="3年财务趋势验真 · 样本不足自动熔断 · 透明估值标尺（如需单票3×3敏感性拆解请留言标的名称）"
        heroStats={heroStats}
        complianceFooter={data?.compliance_footer}
        bodyGap={14}
      >
        {groupMode === 'quadrant'
          ? quadrants.map((q: any, qIdx: number) => (
              <div key={q.id || qIdx}>
                <CardSectionHeader
                  template={template}
                  index={String(qIdx + 1).padStart(2, '0')}
                  title={q.label}
                  rightMeta={`${(q.items || []).length} 只标的`}
                />
                {q.desc && (
                  <div
                    style={{
                      fontSize: 11,
                      color: pal.subText,
                      marginBottom: 6,
                      paddingLeft: 8,
                      borderLeft: `3px solid ${QUADRANT_ACCENT[q.id] || '#3B82F6'}`,
                    }}
                  >
                    {q.desc}
                  </div>
                )}
                {renderStockRows(q.items || [])}
              </div>
            ))
          : groups.map((grp: any, gIdx: number) => (
              <div key={grp.paradigm_id || gIdx}>
                <CardSectionHeader
                  template={template}
                  index={String(gIdx + 1).padStart(2, '0')}
                  title={grp.paradigm_name}
                  rightMeta={`${(grp.items || []).length} 只标的`}
                />
                {grp.pk_summary?.has_pk && (grp.pk_summary.insights || []).length > 0 && (
                  <div
                    style={{
                      backgroundColor: pal.subtleBg,
                      border: pal.panelBorder,
                      borderRadius: 8,
                      padding: '7px 10px',
                      marginBottom: 6,
                      fontSize: 11,
                      lineHeight: 1.55,
                      color: pal.cardText,
                    }}
                  >
                    <span style={{ fontWeight: 700, marginRight: 6 }}>同赛道 PK：</span>
                    {(grp.pk_summary.insights || []).join(' ')}
                  </div>
                )}
                {renderStockRows(grp.items || [])}
              </div>
            ))}
      </ClientReportCanvas>
    </Space>
  );
};
