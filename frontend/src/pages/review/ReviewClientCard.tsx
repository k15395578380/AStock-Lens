import { Dakang } from '../../components/Dakang';
import { MarketThread, priorRows, ResearchRows, intradayLines } from '../../components/MarketThread';
import React, { useState } from 'react';
import { Button, Card, Col, Input, Radio, Row, Segmented, Space, Tooltip } from 'antd';
import {
  BulbOutlined,
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  ReloadOutlined,
  RobotOutlined,
  SaveOutlined,
} from '@ant-design/icons';
import { fmtNum, fmtPct } from '../../api';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import {
  CardHeadlineEditorBar,
  CardViewMode,
  CardViewModeSegmented,
} from '../../components/ClientCardHero';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import {
  CardButterflyRank,
  CardCausalChain,
  CardDefenseLines,
  CardNewsRow,
  CardSectionHeader,
  CardVerdictPanel,
  CausalStep,
} from '../../components/ClientCardPrimitives';
import { CardHeroSpec, CardHeroStat, checkHeadlineCompliance } from '../../utils/complianceGuard';
import { HighlightedText } from './HighlightedText';
import { AdvisorPlaybookModal } from './AdvisorPlaybookModal';

interface ReviewClientCardProps {
  data: any;
  cardTitle: string;
  setCardTitle: (v: string) => void;
  authorTag: string;
  setAuthorTag: (v: string) => void;
  savingCardCfg?: boolean;
  onSaveAuthorTag?: () => void;
  exportingImg: boolean;
  onExportPng: (copyToClipboard: boolean) => void;
  onCopyWechat: () => void;
  scenarioFocus?: string;
  onChangeScenarioFocus?: (v: string) => void;
  polishingScenarios?: boolean;
  onChangeVerdict?: (
    field: 'headline' | 'stage_verdict' | 'key_variables' | 'watch_signals',
    val: string,
  ) => void;
  onGenerateScenariosAi?: () => void;
  refreshingCatalysts?: boolean;
  onRefreshCatalysts?: () => void;
}

type ReviewDensityMode = 'thesis' | 'detail';

const NEUTRAL_CATALYST_NOTE =
  '今日交易时段公开快讯中未见单一重磅事件驱动，盘面波动主要受场内资金轮动与量价结构影响。';

const SYSTEM_ERROR_NOTE_RE =
  /暂不可用|系统设置|AI\s*模型配置|upstream_busy|Please\s+retry|返回错误\s*\(|正在结合全天电报上下文/i;

const getSafeClientCatalystNote = (rawNote: any): string => {
  const txt = String(rawNote || '').trim();
  if (!txt || SYSTEM_ERROR_NOTE_RE.test(txt)) {
    return NEUTRAL_CATALYST_NOTE;
  }
  return txt;
};

function truncateText(text: string, maxLen: number): string {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  if (clean.length <= maxLen) return clean;
  return `${clean.slice(0, maxLen - 1)}…`;
}

/**
 * 观点先行主标题提取：优先从 stage_verdict 提取一句利落的核心定调（≤26字），
 * 若无有效定调则无缝回退到后端客观摘要标题。
 */
function deriveThesisHeadline(stageVerdict: string | undefined, fallback: string): string {
  const raw = String(stageVerdict || '').trim();
  if (!raw) return fallback;
  const firstClause = raw
    .split(/[。；;\n]/)[0]
    .replace(/^(今日|今天|目前|当前)(盘面|市场|A股)?(是|为|呈现|属于)?/g, '')
    .trim();
  if (firstClause.length >= 8 && firstClause.length <= 28) {
    const check = checkHeadlineCompliance(firstClause);
    if (check.passed) return firstClause;
  }
  if (firstClause.length > 28) {
    const subParts = firstClause.split(/[，,]/).filter(Boolean);
    if (subParts.length >= 2) {
      const merged = `${subParts[0]}，${subParts[1]}`;
      const candidate = merged.length <= 28 ? merged : subParts[0];
      if (candidate.length >= 8 && checkHeadlineCompliance(candidate).passed) {
        return candidate;
      }
    }
  }
  return fallback;
}

function formatTurnoverCompact(turnoverYi: number | null | undefined, diffYi: number | null | undefined): string {
  if (!turnoverYi) return '--';
  const main =
    turnoverYi >= 10000
      ? `${(turnoverYi / 10000).toFixed(2)}万亿`
      : `${Math.round(turnoverYi).toLocaleString()}亿`;
  if (diffYi === null || diffYi === undefined) return main;
  const sign = diffYi >= 0 ? '+' : '';
  return `${main}(${sign}${Math.round(diffYi)}亿)`;
}

function buildCausalSteps(
  catalysts: any[],
  indices: any[],
  topInds: any[],
  botInds: any[],
  breadth: any,
  diffYi: number | null | undefined,
): CausalStep[] {
  const firstCat = catalysts[0];
  const step1: CausalStep = firstCat
    ? {
        label: `01 触发源 · ${firstCat.tag || '核心催化'}`,
        title: truncateText(firstCat.title, 26),
        detail: firstCat.sector ? `影响：${truncateText(firstCat.sector, 18)}` : undefined,
        tone: ['海外冲击', '利空'].includes(firstCat.tag || '') ? 'cold' : 'neutral',
      }
    : {
        label: '01 量能变化',
        title:
          diffYi !== null && diffYi !== undefined
            ? diffYi >= 0
              ? `两市放量 +${Math.round(diffYi)} 亿元`
              : `两市缩量 ${Math.round(diffYi)} 亿元`
            : '场内存量资金结构轮动',
        detail: '全天未见单一突发重磅外力冲击',
        tone: (diffYi ?? 0) >= 0 ? 'warm' : 'neutral',
      };

  const weakestIdx = [...(indices || [])]
    .filter((i) => typeof i?.pct === 'number')
    .sort((a, b) => (a.pct ?? 0) - (b.pct ?? 0))[0];
  const weakSectors = botInds
    .slice(0, 2)
    .map((it: any) => `${it.name}(${fmtPct(it.pct)})`)
    .join('、');
  const step2: CausalStep = {
    label: '02 盘面传导',
    title: weakSectors || (weakestIdx ? `${weakestIdx.name} ${fmtPct(weakestIdx.pct)}` : '高位板块分歧消化'),
    detail:
      weakestIdx && weakSectors
        ? `${weakestIdx.name} ${fmtPct(weakestIdx.pct)} 拖累指数`
        : undefined,
    tone: (botInds[0]?.pct ?? 0) < 0 ? 'cold' : 'neutral',
  };

  const strongSectors = topInds
    .slice(0, 2)
    .map((it: any) => `${it.name}(${fmtPct(it.pct)})`)
    .join('、');
  const step3: CausalStep = {
    label: '03 资金切换',
    title: strongSectors || '防御与低位主线承接',
    detail: `涨停 ${breadth.limit_up ?? '--'} 家 · 封板率 ${breadth.seal_rate_pct ?? '--'}%`,
    tone: 'warm',
  };

  return [step1, step2, step3];
}

export const ReviewClientCard: React.FC<ReviewClientCardProps> = ({
  data,
  cardTitle,
  setCardTitle,
  authorTag,
  setAuthorTag,
  savingCardCfg = false,
  onSaveAuthorTag,
  exportingImg,
  onExportPng,
  onCopyWechat,
  scenarioFocus = '',
  onChangeScenarioFocus,
  polishingScenarios = false,
  onChangeVerdict,
  onGenerateScenariosAi,
  refreshingCatalysts = false,
  onRefreshCatalysts,
}) => {
  const [showScenarioEditor, setShowScenarioEditor] = useState<boolean>(false);
  const [playbookOpen, setPlaybookOpen] = useState<boolean>(false);
  const [template, setTemplate] = useClientCardTemplate('review', 'classic');
  const [viewMode, setViewMode] = useState<CardViewMode>('full');
  const [densityMode, setDensityMode] = useState<ReviewDensityMode>('detail');
  const [customHeadline, setCustomHeadline] = useState<string>('');

  React.useEffect(() => setCustomHeadline(''), [data.date, data.client_card?.headline]);
  const sent = data.sentiment || {};
  const breadth = data.breadth || {};
  const diffYi = data.turnover_diff_yi;
  const diffPct = data.turnover_diff_pct;
  const card = data.client_card || {};
  const catalysts: any[] = data.news_catalysts || [];
  const topInds: any[] = data.industry_top || [];
  const botInds: any[] = data.industry_bottom || [];
  const indices: any[] = data.indices || [];
  const priorVerif = data.prior_verification;
  const sectorVane = card.sector_vane || data.sector_vane || null;
  const limitDownStocks: any[] = card.limit_down_stocks || data.limit_down_stocks || [];
  const brokenStocks: any[] = card.broken_stocks || data.broken_stocks || [];
  const ztSectorTop: any[] = (card.zt_sector_top || data.zt_sector_top || []).filter((x:any) => x.zt_count > 0);
  const smashSectorTop: any[] = card.smash_sector_top || data.smash_sector_top || [];

  const backendHero: CardHeroSpec | undefined = data?.card_hero || card?.card_hero;
  const shIdx = indices[0];

  const heroStats: CardHeroStat[] = [
    {
      label: shIdx?.name?.replace('综指', '') || '上证',
      value: fmtPct(shIdx?.pct),
      tone: (shIdx?.pct ?? 0) > 0 ? 'up' : (shIdx?.pct ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '两市成交',
      value: formatTurnoverCompact(data.total_turnover_yi, diffYi),
      tone: (diffYi ?? 0) > 0 ? 'up' : (diffYi ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '上涨 / 下跌',
      value: `${breadth.up ?? '--'} / ${breadth.down ?? '--'}`,
      tone: 'neutral',
    },
    {
      label: '最高连板',
      value: breadth.max_board != null ? breadth.max_board+'板' : '--',
      tone: 'neutral',
    },
  ];

  const fallbackHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    `两市成交${data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()}亿` : '--'}，${shIdx?.name || '沪指'}${fmtPct(shIdx?.pct)}`;

  const backendHeadline = String(card.headline || '').trim();
  const templateHeadline = backendHeadline || deriveThesisHeadline(card.stage_verdict, fallbackHeadline);
  const effectiveHeadline = (customHeadline.trim() || templateHeadline).trim();
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const handleHeadlineChange = (val: string) => {
    setCustomHeadline(val);
    onChangeVerdict?.('headline', val);
  };

  const causalSteps = buildCausalSteps(catalysts, indices, topInds, botInds, breadth, diffYi);

  const ladderStruct = data.ladder_structure || card.ladder_structure || null;
  const promoRate = breadth.promotion_rate_pct ?? sent.promotion_rate_pct;
  const ladderRightMeta = ladderStruct?.structure_label
    ? `${ladderStruct.structure_label} · 炸板 ${breadth.broken ?? '--'} 家`
    : `最高 ${breadth.max_board ?? 1} 板 · 炸板 ${breadth.broken ?? '--'} 家`;

  const compactSubtitle =
    String(card.header_summary_line || '').trim() ||
    [
      sent.temperature !== undefined && sent.temperature !== null ? `情绪 ${sent.temperature}℃` : '',
      breadth.limit_up !== undefined ? `涨停 ${breadth.limit_up} 家 / 跌停 ${breadth.limit_down ?? '--'} 家` : '',
      breadth.seal_rate_pct !== undefined && breadth.seal_rate_pct !== null
        ? `封板率 ${breadth.seal_rate_pct}%`
        : '',
      breadth.prev_zt_premium_pct !== undefined && breadth.prev_zt_premium_pct !== null
        ? `昨涨停今溢价 ${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
        : '',
    ]
      .filter(Boolean)
      .join(' · ');

  const defenseItems: string[] =
    (card.watch_signals || []).filter(Boolean).length > 0
      ? card.watch_signals
      : card.stage_verdict
        ? [card.stage_verdict]
        : [];

  const renderSectorVaneStrip = (pal: ReturnType<typeof getClientCardPalette>) => {
    if (!sectorVane) return null;
    const styleSpread = Number(sectorVane.style_spread_pct ?? 0);
    const pills = [
      sectorVane.top3_amount_share_pct !== null && sectorVane.top3_amount_share_pct !== undefined
        ? {
            label: '领涨三行业成交占比',
            value: `${sectorVane.top3_amount_share_pct}%`,
            tone: Number(sectorVane.top3_amount_share_pct) >= 28 ? pal.upText : pal.cardText,
          }
        : null,
      sectorVane.zt_concentration_pct !== null && sectorVane.zt_concentration_pct !== undefined
        ? {
            label: '前三行业涨停占比',
            value: `${sectorVane.zt_concentration_pct}%`,
            tone: Number(sectorVane.zt_concentration_pct) >= 35 ? pal.upText : pal.cardText,
          }
        : null,
      sectorVane.style_label
        ? {
            label: '成长与沪深300之差',
            value: `${sectorVane.style_label} (${styleSpread >= 0 ? '+' : ''}${styleSpread.toFixed(2)}个百分点)`,
            tone: styleSpread >= 0.35 ? pal.upText : styleSpread <= -0.35 ? pal.downText : pal.subText,
          }
        : null,
    ].filter(Boolean) as Array<{ label: string; value: string; tone: string }>;

    if (pills.length === 0) return null;
    return (
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: `repeat(${pills.length}, minmax(0, 1fr))`,
          gap: 7,
          marginBottom: 8,
        }}
      >
        {pills.map((p, idx) => (
          <div
            key={idx}
            style={{
              backgroundColor: pal.subtleBg,
              border: pal.panelBorder,
              borderRadius: pal.isEditorial ? 4 : 7,
              padding: '6px 9px',
              display: 'flex',
              flexDirection: 'column',
              gap: 2,
            }}
          >
            <span style={{ fontSize: 10.5, color: pal.mutedText, overflowWrap: 'anywhere' }}>
              {p.label}
            </span>
            <b style={{ fontSize: 11.8, color: p.tone, fontVariantNumeric: 'tabular-nums', overflowWrap: 'anywhere' }}>
              {p.value}
            </b>
          </div>
        ))}
      </div>
    );
  };

  const renderEditorialSectorList = (
    items: any[],
    title: string,
    isUp: boolean,
    pal: ReturnType<typeof getClientCardPalette>,
  ) => {
    const list = (items || []).slice(0, 4);
    if (list.length === 0) return null;
    const maxAbs = Math.max(1.5, ...list.map((it) => Math.abs(it.pct ?? 0)));
    const allNonNeg = !isUp && list.every((it) => (it.pct ?? 0) >= 0);

    return (
      <div>
        <div
          style={{
            fontSize: 11.2,
            fontWeight: 800,
            color: isUp ? pal.upText : allNonNeg ? pal.mutedText : pal.downText,
            marginBottom: 6,
            letterSpacing: 0.3,
          }}
        >
          {isUp ? title : allNonNeg ? '涨幅靠后板块' : title}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {list.map((it, idx) => {
            const pct = it.pct ?? 0;
            const barW = Math.min(100, Math.max(12, (Math.abs(pct) / maxAbs) * 100));
            const color = isUp ? pal.upText : pct < 0 ? pal.downText : pal.mutedText;
            const fill = isUp ? pal.upBarFill : pct < 0 ? pal.downBarFill : '#94A3B8';
            return (
              <div key={idx}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    fontSize: 12.2,
                  }}
                >
                  <span style={{ color: pal.cardText, fontWeight: 600 }}>{it.name}</span>
                  <b style={{ color, fontVariantNumeric: 'tabular-nums' }}>{fmtPct(it.pct)}</b>
                </div>
                <div
                  style={{
                    height: 4,
                    backgroundColor: isUp ? pal.upBarTrack : pal.downBarTrack,
                    borderRadius: 2,
                    overflow: 'hidden',
                    marginTop: 3,
                  }}
                >
                  <div
                    style={{
                      width: `${barW}%`,
                      height: '100%',
                      backgroundColor: fill,
                      borderRadius: 2,
                    }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  const renderThesisModeBody = (pal: ReturnType<typeof getClientCardPalette>) => {
    // 1) 晨光暖白版：轻杂志双栏排版（左栏瘦长板块对照，右栏大号砖红 01/02/03 铁律）
    if (template === 'blackgold') {
      return (
        <>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '1.05fr 1px 0.95fr',
              gap: 18,
              alignItems: 'start',
            }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {renderEditorialSectorList(topInds, '领涨主线', true, pal)}
              {renderEditorialSectorList(botInds, '承压板块', false, pal)}
              <div
                style={{
                  paddingTop: 8,
                  borderTop: `1px solid ${pal.hairline}`,
                  fontSize: 11.4,
                  color: pal.mutedText,
                  lineHeight: 1.55,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                情绪 <b style={{ color: pal.upText }}>{sent.temperature ?? '--'}℃</b> · 涨停{' '}
                <b style={{ color: pal.cardText }}>{breadth.limit_up ?? '--'}</b> 家（封板率{' '}
                {breadth.seal_rate_pct ?? '--'}%
                {promoRate !== undefined && promoRate !== null ? ` / 晋级率 ${promoRate}%` : ''}）·{' '}
                <b style={{ color: ladderStruct?.has_gap ? pal.accentColor : pal.cardText }}>
                  {ladderStruct?.structure_label || `最高 ${breadth.max_board ?? 1} 板`}
                </b>
              </div>
            </div>

            <div style={{ width: 1, height: '100%', backgroundColor: pal.hairline }} />

            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <CardDefenseLines
                template={template}
                variant="editorial"
                title="当前盘面定调与应对"
                items={defenseItems}
                renderText={(txt) => <HighlightedText text={txt} />}
              />

              {catalysts[0] && (
                <div
                  style={{
                    paddingTop: 10,
                    borderTop: `1px solid ${pal.hairline}`,
                    fontSize: 11.8,
                    color: pal.subText,
                    lineHeight: 1.55,
                  }}
                >
                  <span style={{ fontWeight: 800, color: pal.accentColor }}>
                    核心催化（{catalysts[0].tag || '市场驱动'}）：
                  </span>
                  {truncateText(catalysts[0].title, 48)}
                </div>
              )}
            </div>
          </div>
        </>
      );
    }

    // 2) 极速一屏版：定调置顶 + 板块蝴蝶图
    if (template === 'wechat') {
      return (
        <>
          <CardDefenseLines
            template={template}
            title="当前盘面定调与应对"
            items={defenseItems.slice(0, 2)}
            renderText={(txt) => <HighlightedText text={txt} />}
          />

          <div
            style={{
              backgroundColor: '#FFFFFF',
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '11px 13px',
            }}
          >
            {renderSectorVaneStrip(pal)}
            <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={3} />
          </div>
        </>
      );
    }

    // 3) classic 纯白现代版：定调置顶 + 板块风向标蝴蝶图 + 三步传导链
    return (
      <>
        <div>
          <CardSectionHeader template={template} index="01" title="当前盘面定调与应对" />
          <CardVerdictPanel
            template={template}
            verdictLabel="当前盘面定调"
            stageVerdict={card.stage_verdict}
            varsLabel="核心矛盾与量价定位"
            keyVariables={card.key_variables}
            watchLabel="应对与执行姿态"
            watchSignals={card.watch_signals || []}
            renderText={(txt) => <HighlightedText text={txt} />}
          />
        </div>

        <div>
          <CardSectionHeader
            template={template}
            index="02"
            title="板块强弱风向标"
            rightMeta={ladderRightMeta}
          />
          {renderSectorVaneStrip(pal)}
          <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={4} />
        </div>

        <div>
          <CardSectionHeader template={template} index="03" title="盘面传导逻辑" />
          <CardCausalChain template={template} steps={causalSteps} />
        </div>
      </>
    );
  };

  const renderDetailModeBody = (pal: ReturnType<typeof getClientCardPalette>) => (
    <>
      {/* 01 置顶首屏：当前盘面定调与应对 */}
      <div>
        <CardSectionHeader template={template} index="01" title="当前盘面定调与应对" rightMeta="收盘判断" />
        <CardVerdictPanel
          template={template}
          verdictLabel="当前盘面定调"
          stageVerdict={card.stage_verdict}
          varsLabel="当前应对与依据"
          keyVariables={card.key_variables}
          watchLabel="应对与执行姿态"
          watchSignals={[]}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
        {(card.falsify_line || card.counter_thesis) && (
          <div
            style={{
              marginTop: 7,
              backgroundColor: pal.subtleBg,
              border: pal.panelBorder,
              borderLeft: `3px solid ${pal.accentColor}`,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: '8px 11px',
              fontSize: 11.6,
              lineHeight: 1.55,
              color: pal.subText,
            }}
          >
            {card.counter_thesis && (
              <div>
                <HighlightedText text={card.counter_thesis} />
              </div>
            )}
            {card.falsify_line && (
              <div style={{ marginTop: card.counter_thesis ? 3 : 0, color: pal.cardText, fontWeight: 600 }}>
                <HighlightedText text={card.falsify_line} />
              </div>
            )}
          </div>
        )}
      </div>

      <MarketThread pal={pal} title="此前判断" rows={[...priorRows(data.previous_views), ...(data.verified_signals || [])]} />
      {/* 02 今日 30 秒核心看点速读：6 维紧凑矩阵 */}
      {(card.key_points || []).length > 0 && (
        <div
          style={{
            backgroundColor: pal.highlightBoxBg,
            border: pal.highlightBoxBorder,
            borderRadius: pal.isEditorial ? 4 : 9,
            padding: '11px 13px',
          }}
        >
          <CardSectionHeader template={template} index="02" title="今日 30 秒核心看点速读" rightMeta="市场全景" />
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 8 }}>
            {card.key_points.slice(0, 8).map((kp: any, idx: number) => (
              <div
                key={idx}
                style={{
                  backgroundColor: pal.panelBg,
                  border: pal.panelBorder,
                  borderRadius: pal.isEditorial ? 4 : 7,
                  padding: '8px 10px',
                  fontSize: 12,
                  lineHeight: 1.5,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 3,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span
                    style={{
                      display: 'inline-block',
                      backgroundColor: pal.accentColor,
                      color: '#FFFFFF',
                      fontWeight: 800,
                      fontSize: 10.5,
                      padding: '1px 6px',
                      borderRadius: 4,
                      flexShrink: 0,
                    }}
                  >
                    {kp.tag || `看点${idx + 1}`}
                  </span>
                </div>
                <div style={{ color: pal.cardText, fontWeight: 700, fontSize: 12 }}>
                  <HighlightedText text={kp.title} />
                </div>
                {kp.hint && (
                  <div style={{ fontSize: 11.2, color: pal.highlightHint }}>
                    <HighlightedText text={kp.hint} />
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 03 板块强弱风向标 */}
      <div>
        <CardSectionHeader
          template={template}
          index="03"
          title="板块强弱风向标"
          rightMeta={`涨 ${breadth.up ?? '--'} / 跌 ${breadth.down ?? '--'} · 涨停 ${breadth.limit_up ?? '--'} / 跌停 ${breadth.limit_down ?? '--'}`}
        />
        {renderSectorVaneStrip(pal)}
        <ResearchRows pal={pal} info={data.research} sectors />
        <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={4} />
      </div>

      {/* 04 赚钱效应与涨跌停全景 */}
      <div>
        <CardSectionHeader
          template={template}
          index="04"
          title="赚钱效应与涨跌停全景"
          rightMeta={ladderRightMeta}
        />
        <div
          style={{
            backgroundColor: pal.panelBg,
            padding: '11px 13px',
            borderRadius: pal.isEditorial ? 4 : 9,
            border: pal.panelBorder,
            fontSize: 12,
            lineHeight: 1.6,
            color: pal.subText,
            display: 'flex',
            flexDirection: 'column',
            gap: 9,
          }}
        >
          <ResearchRows pal={pal} info={data.research} />
          <div style={{ fontVariantNumeric: 'tabular-nums', display: 'flex', flexWrap: 'wrap', gap: '4px 12px' }}>
            <span>
              昨涨停今收红 <b style={{ color: pal.upText }}>{breadth.prev_zt_red_rate_pct ?? '--'}%</b>
            </span>
            <span>
              昨涨停今溢价{' '}
              <b style={{ color: (breadth.prev_zt_premium_pct ?? 0) >= 0 ? pal.upText : pal.downText }}>
                {breadth.prev_zt_premium_pct !== null && breadth.prev_zt_premium_pct !== undefined
                  ? `${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
                  : '--'}
              </b>
            </span>
            <span>
              封板率 <b style={{ color: pal.cardText }}>{breadth.seal_rate_pct ?? '--'}%</b>
            </span>
            {promoRate !== undefined && promoRate !== null && (
              <span>
                晋级率 <b style={{ color: pal.cardText }}>{promoRate}%</b>
              </span>
            )}
            <span>
              跌停 <b style={{ color: pal.downText }}>{breadth.limit_down ?? '--'}</b> 家 / 炸板{' '}
              <b style={{ color: pal.cardText }}>{breadth.broken ?? '--'}</b> 家
            </span>
          </div>

          {/* 涨停连板梯队 */}
          {(card.ladder_summary || []).length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
              <div style={{ fontSize: 11.2, fontWeight: 800, color: pal.upText }}>涨停连板梯队</div>
              {card.ladder_summary.map((tier: any, idx: number) => {
                const streak = Number(tier.streak ?? 0);
                const tBg =
                  streak >= 3 ? pal.tagWarmBg : streak === 2 ? pal.tagKeyBg : pal.pillNeutralBg;
                const tCol =
                  streak >= 3 ? pal.tagWarmText : streak === 2 ? pal.tagKeyText : pal.pillNeutralText;
                return (
                  <div key={idx} style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                    <span
                      style={{
                        display: 'inline-block',
                        backgroundColor: tBg,
                        color: tCol,
                        fontWeight: 700,
                        fontSize: 11,
                        padding: '1px 7px',
                        borderRadius: 4,
                        flexShrink: 0,
                        whiteSpace: 'nowrap',
                        marginTop: 1,
                        fontVariantNumeric: 'tabular-nums',
                      }}
                    >
                      {tier.label}({tier.total_count}家)
                    </span>
                    <span style={{ color: pal.cardText, flex: 1, minWidth: 0 }}>
                      {(tier.stocks || []).join('、')}
                    </span>
                  </div>
                );
              })}
            </div>
          )}

          {/* 跌停与炸板亏钱核心票 */}
          {(limitDownStocks.length > 0 || brokenStocks.length > 0) && (
            <div
              style={{
                paddingTop: 8,
                borderTop: `1px dashed ${pal.hairline}`,
                display: 'flex',
                flexDirection: 'column',
                gap: 5,
              }}
            >
              <div style={{ fontSize: 11.2, fontWeight: 800, color: pal.downText }}>
                亏钱效应核心票（跌停 / 炸板）
              </div>
              {limitDownStocks.length > 0 && (
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                  <span
                    style={{
                      display: 'inline-block',
                      backgroundColor: pal.downPillBg,
                      color: pal.downText,
                      fontWeight: 700,
                      fontSize: 11,
                      padding: '1px 7px',
                      borderRadius: 4,
                      flexShrink: 0,
                      whiteSpace: 'nowrap',
                      marginTop: 1,
                    }}
                  >
                    跌停核心({breadth.limit_down ?? limitDownStocks.length}家)
                  </span>
                  <span style={{ color: pal.cardText, flex: 1, minWidth: 0 }}>
                    {limitDownStocks
                      .slice(0, 6)
                      .map((s: any) =>
                        `${s.name}${s.industry ? `(${s.industry})` : ''}`,
                      )
                      .join('、')}
                  </span>
                </div>
              )}
              {brokenStocks.length > 0 && (
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                  <span
                    style={{
                      display: 'inline-block',
                      backgroundColor: pal.pillNeutralBg,
                      color: pal.pillNeutralText,
                      fontWeight: 700,
                      fontSize: 11,
                      padding: '1px 7px',
                      borderRadius: 4,
                      flexShrink: 0,
                      whiteSpace: 'nowrap',
                      marginTop: 1,
                    }}
                  >
                    炸板回落({breadth.broken ?? brokenStocks.length}家)
                  </span>
                  <span style={{ color: pal.subText, flex: 1, minWidth: 0 }}>
                    {brokenStocks
                      .slice(0, 5)
                      .map((s: any) =>
                        `${s.name}${typeof s.pct === 'number' ? `(${fmtPct(s.pct)})` : ''}`,
                      )
                      .join('、')}
                  </span>
                </div>
              )}
            </div>
          )}

          {/* 爆发板块 Top4 vs 被砸板块 Top4 */}
          {(ztSectorTop.length > 0 || smashSectorTop.length > 0) && (
            <div
              style={{
                paddingTop: 8,
                borderTop: `1px dashed ${pal.hairline}`,
                display: 'grid',
                gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                gap: 10,
              }}
            >
              <div
                style={{
                  backgroundColor: pal.subtleBg,
                  borderRadius: 6,
                  padding: '7px 9px',
                }}
              >
                <div style={{ fontSize: 11.2, fontWeight: 800, color: pal.upText, marginBottom: 4 }}>
                  爆发板块（涨停聚集）
                </div>
                {ztSectorTop.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {ztSectorTop.slice(0, 4).map((sec: any, idx: number) => (
                      <div key={idx} style={{ fontSize: 11.4, lineHeight: 1.45 }}>
                        <b style={{ color: pal.cardText }}>{sec.name}</b>{' '}
                        <span style={{ color: pal.upText, fontWeight: 700 }}>{sec.zt_count}家涨停</span>
                        {sec.leader && (
                          <span style={{ color: pal.mutedText }}>
                            {' '}· {sec.leader}
                            {sec.leader_streak && sec.leader_streak >= 2 ? `(${sec.leader_streak}板)` : ''}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 11.2, color: pal.mutedText }}>暂无涨停行业明细</div>
                )}
              </div>

              <div
                style={{
                  backgroundColor: pal.subtleBg,
                  borderRadius: 6,
                  padding: '7px 9px',
                }}
              >
                <div style={{ fontSize: 11.2, fontWeight: 800, color: pal.downText, marginBottom: 4 }}>
                  下跌集中方向
                </div>
                {smashSectorTop.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {smashSectorTop.slice(0, 4).map((sec: any, idx: number) => (
                      <div key={idx} style={{ fontSize: 11.4, lineHeight: 1.45 }}>
                        <b style={{ color: pal.cardText }}>{sec.name}</b>{' '}
                        <span style={{ color: pal.downText, fontWeight: 700 }}>
                          {sec.dt_count > 0 ? `${sec.dt_count}跌停` : ''}
                          {sec.dt_count > 0 && sec.zb_count > 0 ? '/' : ''}
                          {sec.zb_count > 0 ? `${sec.zb_count}炸板` : ''}
                          {sec.dt_count === 0 && sec.zb_count === 0 && typeof sec.pct === 'number'
                            ? fmtPct(sec.pct)
                            : ''}
                        </span>
                        {Array.isArray(sec.representative_stocks) && sec.representative_stocks.length > 0 && (
                          <span style={{ color: pal.mutedText }}>
                            {' '}· {sec.representative_stocks.slice(0, 2).join('、')}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 11.2, color: pal.mutedText }}>暂无可核实的集中下跌明细</div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 05 今日盘面核心驱动与催化 */}
      <div>
        <CardSectionHeader template={template} index="05" title="今日盘面核心驱动与催化" rightMeta="消息与盘面反馈" />
        <div
          style={{
            backgroundColor: pal.panelBg,
            padding: '12px 14px',
            borderRadius: pal.isEditorial ? 4 : 9,
            border: pal.panelBorder,
          }}
        >
          {catalysts.length > 0 ? (
            catalysts.slice(0, 4).map((n: any, i: number, arr: any[]) => {
              const tagTxt = n.tag || '市场驱动';
              const tone = ['海外冲击', '利空'].includes(tagTxt)
                ? 'cold'
                : tagTxt === '板块催化'
                  ? 'warm'
                  : 'key';
              return (
                <CardNewsRow
                  key={i}
                  template={template}
                  tag={tagTxt}
                  tone={tone}
                  title={<HighlightedText text={n.title} />}
                  hint={n.reason_hint ? <>↳ 盘面映射：{n.reason_hint}</> : undefined}
                  metaLeft={
                    <span>
                      相关方向：<b>{n.sector}</b>
                    </span>
                  }
                  metaRight={`${n.alignment || '相关背景'} · ${n.source || '来源待核'} · ${n.pub_time}`}
                  isLast={i === arr.length - 1}
                />
              );
            })
          ) : (
            <div style={{ fontSize: 12, color: pal.mutedText }}>
              {getSafeClientCatalystNote(data.catalyst_note)}
            </div>
          )}
        </div>
      </div>


      {/* 底部紧凑参考：六大核心指数 + 前序定调回溯 */}
      <div>
        <CardSectionHeader
          template={template}
          title="六大核心指数定格"
          rightMeta={
            diffYi !== null && diffYi !== undefined
              ? `两市 ${data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()}亿` : '--'}（较昨${diffYi >= 0 ? `+${diffYi}` : diffYi}亿 / ${(diffPct ?? 0) >= 0 ? '+' : ''}${diffPct}%）`
              : undefined
          }
        />
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(132px, 100%), 1fr))', gap: 7 }}>
          {indices.slice(0, 6).map((idx: any) => {
            const up = (idx.pct ?? 0) >= 0;
            return (
              <div
                key={idx.symbol || idx.name}
                style={{
                  backgroundColor: pal.panelBg,
                  border: pal.panelBorder,
                  borderTop: `2px solid ${up ? pal.upBarFill : pal.downBarFill}`,
                  borderRadius: pal.isEditorial ? 4 : 7,
                  padding: '6px 9px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'baseline',
                  gap: 4,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 11.4, fontWeight: 700, color: pal.cardText }}>{idx.name}</div>
                  <div style={{ fontSize: 12.2, fontWeight: 700, color: pal.subText, fontVariantNumeric: 'tabular-nums' }}>
                    {fmtNum(idx.price, 2)}
                  </div>
                </div>
                <span
                  style={{
                    fontWeight: 800,
                    fontSize: 11.5,
                    color: up ? pal.upText : pal.downText,
                    backgroundColor: up ? pal.upPillBg : pal.downPillBg,
                    padding: '1px 5px',
                    borderRadius: 4,
                    fontVariantNumeric: 'tabular-nums',
                    flexShrink: 0,
                  }}
                >
                  {fmtPct(idx.pct)}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {priorVerif?.available && (
        <div
          style={{
            backgroundColor: pal.verifBg,
            border: pal.verifBorder,
            borderRadius: pal.isEditorial ? 4 : 9,
            padding: '9px 12px',
            fontSize: 11.6,
            lineHeight: 1.5,
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              marginBottom: 2,
            }}
          >
            <b style={{ color: pal.verifTitle, minWidth: 0 }}>
              {priorVerif.source_label || '前序定调客观印证回溯'}
            </b>
            <span
              style={{
                fontWeight: 700,
                color: priorVerif.hit_color || pal.accentColor,
                fontSize: 11.2,
                flexShrink: 0,
                whiteSpace: 'nowrap',
              }}
            >
              收盘状态：{priorVerif.hit_label}
            </span>
          </div>
          {priorVerif.prior_signpost && (
            <div style={{ color: pal.mutedText, fontSize: 11.2 }}>
              原阶段定调：{priorVerif.prior_signpost}
            </div>
          )}
          <div style={{ color: pal.cardText, marginTop: 2 }}>{priorVerif.actual_summary}</div>
        </div>
      )}
      <MarketThread pal={pal} title="06　明日重点观察" rows={card.watch_signals || []} />
    </>
  );

  const renderReviewCardBody = () => {
    const eyebrowText = cardTitle;
    const metaRight = `${data.date || ''} · dakang`;
    const pal = getClientCardPalette(template);

    return (
      <ClientReportCanvas
        elementId="clean-review-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow={`${cardTitle} · 极速一屏`}
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={compactSubtitle || card.subtitle || '大盘复盘 · 量价结构 · 资金动向与后市观察'}
        leadVerdict={
          template === 'blackgold' && densityMode === 'thesis'
            ? card.stage_verdict || compactSubtitle
            : undefined
        }
        heroStats={heroStats}
        coverVerdictLabel="01 · 今日收盘核心定调"
        stageVerdict={card.stage_verdict}
        keyVariables={card.key_variables}
        coverWatchTitle="02 · 应对与执行姿态"
        watchSignals={card.watch_signals || []}
        complianceFooter={card.compliance_footer}
        bodyGap={template === 'wechat' ? 11 : densityMode === 'thesis' ? 16 : 13}
      >
        {densityMode === 'thesis' ? renderThesisModeBody(pal) : renderDetailModeBody(pal)}
      </ClientReportCanvas>
    );
  };

  return (
    <Dakang phase="review" title={effectiveHeadline} day={data.date} data={data} id="clean-review-card" view={card.stage_verdict} reason={card.key_variables} watch={card.watch_signals} footer={card.compliance_footer}>
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle" gutter={[8, 8]}>
        <Col>
          <Space wrap size={6}>
            <Radio.Group
              size="small"
              value={cardTitle}
              onChange={(e) => setCardTitle(e.target.value)}
              optionType="button"
              options={[
                { label: '盘后大盘复盘', value: '盘后大盘复盘' },
                { label: '晚报', value: '晚报' },
                { label: '午报', value: '午报' },
                { label: '早报', value: '早报' },
              ]}
            />
            <Space.Compact size="small">
              <Input
                size="small"
                value={authorTag}
                onChange={(e) => setAuthorTag(e.target.value)}
                onPressEnter={() => onSaveAuthorTag?.()}
                style={{ width: 100 }}
                placeholder="署名"
              />
              {onSaveAuthorTag && (
                <Tooltip title="永久保存卡片抬头与署名">
                  <Button
                    size="small"
                    icon={<SaveOutlined />}
                    loading={savingCardCfg}
                    onClick={onSaveAuthorTag}
                  />
                </Tooltip>
              )}
            </Space.Compact>
          </Space>
        </Col>
        <Col>
          <Space wrap size={6}>
            <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
            <Segmented
              size="small"
              value={densityMode}
              onChange={(v) => setDensityMode(v as ReviewDensityMode)}
              options={[
                { label: '完整明细', value: 'detail' },
                { label: '极简观点', value: 'thesis' },
              ]}
            />
            <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
            <Button
              size="small"
              icon={<BulbOutlined />}
              onClick={() => setPlaybookOpen(true)}
            >
              看盘心法
            </Button>
            {onRefreshCatalysts && (
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={refreshingCatalysts}
                onClick={onRefreshCatalysts}
              >
                重新归因催化
              </Button>
            )}
            <Button
              size="small"
              icon={<EditOutlined />}
              onClick={() => setShowScenarioEditor(!showScenarioEditor)}
            >
              {showScenarioEditor ? '收起定调面板' : '定调/修改观点'}
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<CopyOutlined />}
              loading={exportingImg}
              disabled={!headlineCompliance.passed}
              onClick={() => onExportPng(true)}
            >
              {viewMode === 'cover' ? '复制封面卡发微信' : '复制长图发微信'}
            </Button>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              loading={exportingImg}
              disabled={!headlineCompliance.passed}
              onClick={() => onExportPng(false)}
            >
              {viewMode === 'cover' ? '下载封面 PNG' : '下载 PNG'}
            </Button>
            <Button size="small" icon={<CopyOutlined />} onClick={onCopyWechat}>
              复制文字版
            </Button>
          </Space>
        </Col>
      </Row>

      <CardHeadlineEditorBar
        value={customHeadline || effectiveHeadline}
        templateHeadline={templateHeadline}
        onChange={handleHeadlineChange}
        compliance={headlineCompliance}
      />

      {showScenarioEditor && (
        <Card
          size="small"
          type="inner"
          title="✍️ 标题与盘面定调编辑（手工保存自动触发「AI原稿 vs 你的定稿」学习沉淀）"
          extra={
            onGenerateScenariosAi && (
              <Button
                size="small"
                type="primary"
                ghost
                icon={<RobotOutlined />}
                loading={polishingScenarios}
                onClick={onGenerateScenariosAi}
              >
                AI 按我的心法生成/润色
              </Button>
            )
          }
          bodyStyle={{ padding: '10px 12px' }}
        >
          <Space direction="vertical" size={7} style={{ width: '100%' }}>
            <Input
              size="small"
              placeholder="一句话定调指令（选填，如：今天缩量还不到地量，别急着抄底，继续看戏等恐慌盘）"
              value={scenarioFocus}
              onChange={(e) => onChangeScenarioFocus?.(e.target.value)}
              onPressEnter={() => onGenerateScenariosAi?.()}
            />
            <Input
              size="small"
              addonBefore="📰 卡片标题"
              placeholder="前半句核心事实/反差，后半句鲜明观点（14~26字）"
              value={customHeadline || card.headline || ''}
              onChange={(e) => handleHeadlineChange(e.target.value)}
            />
            <Input.TextArea
              rows={2}
              placeholder="🎯 当前盘面定调（按指数→板块→龙头顺序直给结论）..."
              value={card.stage_verdict || ''}
              onChange={(e) => onChangeVerdict?.('stage_verdict', e.target.value)}
              style={{ fontSize: 12 }}
            />
            <Input
              size="small"
              addonBefore="⚡ 核心矛盾"
              value={card.key_variables || ''}
              onChange={(e) => onChangeVerdict?.('key_variables', e.target.value)}
            />
            <Input.TextArea
              rows={2}
              placeholder="🧭 应对与执行姿态（每行一条，1~3条，严禁“若…/明日观察…”套话）..."
              value={(card.watch_signals || []).join('\n')}
              onChange={(e) => onChangeVerdict?.('watch_signals', e.target.value)}
              style={{ fontSize: 12 }}
            />
          </Space>
        </Card>
      )}

      {renderReviewCardBody()}

      <AdvisorPlaybookModal
        open={playbookOpen}
        onClose={() => setPlaybookOpen(false)}
      />
    </Space>
    </Dakang>
  );
};
