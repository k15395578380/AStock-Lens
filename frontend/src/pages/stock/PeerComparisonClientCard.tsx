import React, { useMemo, useState } from 'react';
import { Button, Select, Space, Tag } from 'antd';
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

interface PeerComparisonClientCardProps {
  allItems: any[];
  groups: any[];
  aiStocks?: Record<string, any>;
  updatedAt?: string;
  complianceFooter?: string;
  authorTag?: string;
}

interface MetricRowDef {
  label: string;
  key: string;
  higherIsBetter?: boolean; // undefined = no winner badge
  render: (it: any) => string;
  numVal: (it: any) => number | null;
}

export const PeerComparisonClientCard: React.FC<PeerComparisonClientCardProps> = ({
  allItems,
  groups,
  aiStocks = {},
  updatedAt,
  complianceFooter,
  authorTag = '@dakang',
}) => {
  const [template, setTemplate] = useClientCardTemplate('stock_peer_pk', 'classic');
  const [exporting, setExporting] = useState(false);

  const multiGroups = useMemo(() => groups.filter((g) => (g.items || []).length >= 2), [groups]);

  const defaultSelection = useMemo(() => {
    if (multiGroups.length > 0) {
      return multiGroups[0].items.slice(0, 4).map((x: any) => x.canonical);
    }
    return allItems.slice(0, Math.min(3, allItems.length)).map((x: any) => x.canonical);
  }, [multiGroups, allItems]);

  const [selectedCodes, setSelectedCodes] = useState<string[]>(defaultSelection);

  const activeCodes = useMemo(() => {
    const valid = selectedCodes.filter((c) => allItems.some((x) => x.canonical === c));
    return valid.length >= 2 ? valid.slice(0, 4) : defaultSelection;
  }, [selectedCodes, allItems, defaultSelection]);

  const peers = useMemo(
    () => activeCodes.map((c) => allItems.find((x) => x.canonical === c)).filter(Boolean),
    [activeCodes, allItems],
  );

  const pal = getClientCardPalette(template);
  const dk = pal.isDark;

  const metricRows: MetricRowDef[] = [
    {
      label: '现价 / 涨跌',
      key: 'price',
      render: (it) => `${it.price != null ? `${it.currency_symbol}${it.price}` : '--'} (${fmtPct(it.pct)})`,
      numVal: () => null,
    },
    {
      label: '总市值',
      key: 'mkt_cap',
      render: (it) => (it.mkt_cap_yi != null ? `${it.mkt_cap_yi}亿` : '--'),
      numVal: (it) => (it.mkt_cap_yi != null ? Number(it.mkt_cap_yi) : null),
    },
    {
      label: '核心估值锚',
      key: 'quick_anchor',
      render: (it) => it.valuation_anchors?.quick_anchor || '--',
      numVal: () => null,
    },
    {
      label: '市盈率 PE',
      key: 'pe',
      higherIsBetter: false,
      render: (it) => (it.pe != null ? `${it.pe}x` : '--'),
      numVal: (it) => (it.pe != null && Number(it.pe) > 0 ? Number(it.pe) : null),
    },
    {
      label: '市净率 PB',
      key: 'pb',
      higherIsBetter: false,
      render: (it) => (it.pb != null ? `${it.pb}x` : '--'),
      numVal: (it) => (it.pb != null && Number(it.pb) > 0 ? Number(it.pb) : null),
    },
    {
      label: '股息率',
      key: 'div',
      higherIsBetter: true,
      render: (it) => (it.div_yield_pct != null ? `${it.div_yield_pct}%` : '--'),
      numVal: (it) => (it.div_yield_pct != null ? Number(it.div_yield_pct) : null),
    },
    {
      label: 'ROE 盈利能力',
      key: 'roe',
      higherIsBetter: true,
      render: (it) => (it.roe != null ? `${it.roe}%` : '--'),
      numVal: (it) => (it.roe != null ? Number(it.roe) : null),
    },
    {
      label: '最新净利同比',
      key: 'profit_yoy',
      higherIsBetter: true,
      render: (it) => (it.profit_yoy != null ? `${it.profit_yoy > 0 ? '+' : ''}${it.profit_yoy}%` : '--'),
      numVal: (it) => (it.profit_yoy != null ? Number(it.profit_yoy) : null),
    },
    {
      label: '最新营收同比',
      key: 'rev_yoy',
      higherIsBetter: true,
      render: (it) => (it.rev_yoy != null ? `${it.rev_yoy > 0 ? '+' : ''}${it.rev_yoy}%` : '--'),
      numVal: (it) => (it.rev_yoy != null ? Number(it.rev_yoy) : null),
    },
    {
      label: '盈利含金量(净现比)',
      key: 'ocf',
      higherIsBetter: true,
      render: (it) => (it.trends?.ocf_to_np != null ? `${it.trends.ocf_to_np}x` : '--'),
      numVal: (it) => (it.trends?.ocf_to_np != null ? Number(it.trends.ocf_to_np) : null),
    },
    {
      label: '3年趋势 / 质量',
      key: 'trend',
      render: (it) => `${it.trends?.trend_label || '待补'} (${it.trends?.quality_grade || 'N/A'}级)`,
      numVal: () => null,
    },
    {
      label: '历史估值水位',
      key: 'pct',
      higherIsBetter: false,
      render: (it) =>
        it.valuation_anchors?.history_valid && it.valuation_anchors?.percentile != null
          ? `${it.valuation_anchors.percentile}% 分位`
          : '样本不足·已熔断',
      numVal: (it) =>
        it.valuation_anchors?.history_valid && it.valuation_anchors?.percentile != null
          ? Number(it.valuation_anchors.percentile)
          : null,
    },
  ];

  // 自动提炼多标的客观权衡结论
  const pkBullets = useMemo(() => {
    if (peers.length < 2) return [];
    const out: string[] = [];
    const pickBest = (fn: (x: any) => number | null, desc = true) => {
      const valid = peers.map((p) => ({ p, v: fn(p) })).filter((x) => x.v != null) as { p: any; v: number }[];
      if (valid.length < 2) return null;
      valid.sort((a, b) => (desc ? b.v - a.v : a.v - b.v));
      return valid[0];
    };
    const bestRoe = pickBest((x) => (x.roe != null ? Number(x.roe) : null), true);
    const bestDiv = pickBest((x) => (x.div_yield_pct != null ? Number(x.div_yield_pct) : null), true);
    const bestGrow = pickBest((x) => (x.profit_yoy != null ? Number(x.profit_yoy) : null), true);
    const bestCheap = pickBest(
      (x) => {
        const k = x.primary_anchor === 'pb' ? x.pb : x.pe;
        return k != null && Number(k) > 0 ? Number(k) : null;
      },
      false,
    );

    if (bestRoe) {
      out.push(`盈利质量领先：${bestRoe.p.name} ROE 居首（${bestRoe.v}%），资本回报能力相对突出。`);
    }
    if (bestDiv && bestDiv.v >= 1.5) {
      out.push(`现金红利防守：${bestDiv.p.name} 股息率最高（${bestDiv.v}%），适合偏稳健收息底仓思路。`);
    }
    if (bestGrow) {
      out.push(`业绩弹性领先：${bestGrow.p.name} 最新净利增速最快（${bestGrow.v > 0 ? '+' : ''}${bestGrow.v}%）。`);
    }
    if (bestCheap) {
      const mTag = bestCheap.p.primary_anchor === 'pb' ? 'PB' : 'PE';
      out.push(`估值安全边际：${bestCheap.p.name} ${mTag} 倍数最低（${bestCheap.v}x），下行估值压缩空间相对较小。`);
    }
    return out;
  }, [peers]);

  if (peers.length < 2) {
    return (
      <div style={{ padding: 24, textAlign: 'center', color: '#64748b' }}>
        至少需要解析 2 只标的，方可生成多标的横向深度 PK 对客长图。
      </div>
    );
  }

  const heroStats: CardHeroStat[] = [
    {
      label: '横向 PK 标的数',
      value: `${peers.length} 家深度横评`,
      tone: 'neutral',
    },
    {
      label: '对比核心维度',
      value: '盈利 · 现金流 · 估值 · 预期',
      tone: 'neutral',
    },
    {
      label: '展示标准',
      value: '全白盒口径 · 组内领先高亮',
      tone: 'up',
    },
  ];

  const handleExport = async (copyToClipboard: boolean) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'clean-peer-pk-card',
        filename: `L2.5横向PK_${peers.map((p) => p.name).join('vs')}_${(updatedAt || '').slice(0, 10) || 'report'}.png`,
        copyToClipboard,
        cardLabel: '多标的横向深度 PK 对客长图',
      });
    } finally {
      setExporting(false);
    }
  };

  const colTemplate = `1.25fr ${peers.map(() => '1fr').join(' ')}`;

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
          background: '#f8fafc',
          border: '1px solid #e2e8f0',
          borderRadius: 8,
          padding: '10px 12px',
        }}
      >
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <Space wrap size={6}>
            <span style={{ fontSize: 12, fontWeight: 600, color: '#334155' }}>一键载入同赛道：</span>
            {multiGroups.map((g: any) => (
              <Tag
                key={g.paradigm_id}
                color="blue"
                style={{ cursor: 'pointer', marginInlineEnd: 0 }}
                onClick={() => setSelectedCodes(g.items.slice(0, 4).map((x: any) => x.canonical))}
              >
                {g.short_tag} ({g.items.length})
              </Tag>
            ))}
          </Space>
          <Space wrap size={6}>
            <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
            <Button size="small" type="primary" icon={<CopyOutlined />} loading={exporting} onClick={() => handleExport(true)}>
              复制 PK 长图发微信
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exporting} onClick={() => handleExport(false)}>
              下载 PNG
            </Button>
          </Space>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 12, color: '#475569', whiteSpace: 'nowrap' }}>自由选 2~4 只 PK：</span>
          <Select
            mode="multiple"
            size="small"
            maxCount={4}
            style={{ flex: 1 }}
            value={activeCodes}
            onChange={(vals) => setSelectedCodes(vals)}
            options={allItems.map((it) => ({
              label: `${it.name} (${it.canonical} · ${it.paradigm_short_tag})`,
              value: it.canonical,
            }))}
          />
        </div>
      </div>

      <ClientReportCanvas
        elementId="clean-peer-pk-card"
        template={template}
        viewMode="full"
        eyebrow={
          template === 'blackgold'
            ? 'PRIVATE WEALTH PEER COMPARISON · 核心标的横向 PK'
            : '跨市场核心标的横向深度 PK（L2.5 对比专报）'
        }
        metaRight={`${(updatedAt || '').slice(0, 10)}｜${authorTag}`}
        headline={`${peers.map((p) => p.name).join(' vs ')}：基本面与估值横向透视`}
        subtitle="同口径盈利能力、现金流含金量、历史水位与隐含预期横评（★ 标示组内最优项）"
        heroStats={heroStats}
        complianceFooter={complianceFooter}
        bodyGap={14}
      >
        {/* 01 核心指标并排 PK 表 */}
        <div>
          <CardSectionHeader
            template={template}
            index="01"
            title="核心基本面与估值指标横向并排 PK"
            rightMeta="同口径 · ★ 组内领先"
          />
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              overflow: 'hidden',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: colTemplate,
                backgroundColor: pal.subtleBg,
                borderBottom: `1px solid ${pal.hairline}`,
                padding: '9px 10px',
                gap: 6,
                alignItems: 'center',
              }}
            >
              <span style={{ fontSize: 10.8, fontWeight: 700, color: pal.mutedText }}>对比维度</span>
              {peers.map((p) => (
                <div key={p.canonical} style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 12.2, fontWeight: 800, color: pal.cardText }}>{p.name}</div>
                  <div style={{ fontSize: 9.8, color: pal.mutedText }}>{p.canonical}</div>
                </div>
              ))}
            </div>

            {metricRows.map((m, rIdx) => {
              let bestVal: number | null = null;
              if (m.higherIsBetter !== undefined) {
                const nums = peers.map((p) => m.numVal(p)).filter((v): v is number => v != null);
                if (nums.length >= 2) {
                  bestVal = m.higherIsBetter ? Math.max(...nums) : Math.min(...nums);
                }
              }

              return (
                <div
                  key={m.key}
                  style={{
                    display: 'grid',
                    gridTemplateColumns: colTemplate,
                    gap: 6,
                    padding: '7px 10px',
                    fontSize: 11.1,
                    alignItems: 'center',
                    borderBottom: rIdx === metricRows.length - 1 ? 'none' : `1px solid ${pal.hairline}`,
                  }}
                >
                  <span style={{ fontWeight: 600, color: pal.mutedText }}>{m.label}</span>
                  {peers.map((p) => {
                    const v = m.numVal(p);
                    const isWinner = bestVal !== null && v !== null && Math.abs(v - bestVal) < 1e-6;
                    return (
                      <div
                        key={p.canonical}
                        style={{
                          textAlign: 'center',
                          fontWeight: isWinner ? 800 : 600,
                          color: isWinner ? (dk ? '#FDE68A' : '#15803D') : pal.cardText,
                          backgroundColor: isWinner ? (dk ? 'rgba(212,180,106,0.16)' : '#F0FDF4') : 'transparent',
                          borderRadius: 5,
                          padding: '2px 4px',
                        }}
                      >
                        {isWinner ? '★ ' : ''}
                        {m.render(p)}
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>

        {/* 02 隐含预期与核心观察点对比 */}
        <div>
          <CardSectionHeader
            template={template}
            index="02"
            title="当前股价隐含预期与差异化定位"
            rightMeta="一票一句看清取舍"
          />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
            {peers.map((p) => {
              const va = p.valuation_anchors || {};
              const ua = p.user_assumption || {};
              const ai = aiStocks[p.canonical] || {};
              return (
                <div
                  key={p.canonical}
                  style={{
                    backgroundColor: pal.panelBg,
                    border: pal.panelBorder,
                    borderRadius: 9,
                    padding: '8px 11px',
                    fontSize: 11.1,
                    lineHeight: 1.55,
                    color: pal.cardText,
                  }}
                >
                  <div style={{ fontWeight: 800, marginBottom: 2 }}>
                    {p.name}（{p.paradigm_short_tag} · {va.quadrant?.label || '--'}）
                  </div>
                  <div style={{ color: pal.subText }}>
                    {ua.custom_verdict
                      ? `投顾定调：${ua.custom_verdict}｜`
                      : ai.one_liner
                        ? `${ai.one_liner}｜`
                        : ''}
                    {va.implied_expectation_text}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 03 横向 PK 客观权衡结论 */}
        {pkBullets.length > 0 && (
          <div>
            <CardSectionHeader
              template={template}
              index="03"
              title="横向 PK 客观权衡总结"
              rightMeta="质地 · 弹性 · 防守"
            />
            <div
              style={{
                backgroundColor: pal.subtleBg,
                border: pal.panelBorder,
                borderRadius: 10,
                padding: '9px 12px',
                display: 'flex',
                flexDirection: 'column',
                gap: 5,
                fontSize: 11.2,
                lineHeight: 1.55,
                color: pal.cardText,
              }}
            >
              {pkBullets.map((b, i) => (
                <div key={i}>• {b}</div>
              ))}
            </div>
          </div>
        )}
      </ClientReportCanvas>
    </Space>
  );
};
