import React, { useState } from 'react';
import { Button, Card, Col, Input, Radio, Row, Segmented, Space, Tooltip } from 'antd';
import {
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
  onChangeVerdict?: (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => void;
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
    detail: `涨停 ${breadth.limit_up ?? 0} 家 · 封板率 ${breadth.seal_rate_pct ?? '--'}%`,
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
  const [template, setTemplate] = useClientCardTemplate('review', 'classic');
  const [viewMode, setViewMode] = useState<CardViewMode>('full');
  const [densityMode, setDensityMode] = useState<ReviewDensityMode>('thesis');
  const [customHeadline, setCustomHeadline] = useState<string>('');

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

  const backendHero: CardHeroSpec | undefined = data?.card_hero || card?.card_hero;
  const shIdx = indices[0];
  const secondaryIdx =
    indices.find((i: any) => String(i?.name || '').includes('科创50')) ||
    indices.find((i: any) => String(i?.name || '').includes('创业板')) ||
    indices[2];

  const heroStats: CardHeroStat[] = [
    {
      label: shIdx?.name?.replace('综指', '') || '上证',
      value: fmtPct(shIdx?.pct),
      tone: (shIdx?.pct ?? 0) > 0 ? 'up' : (shIdx?.pct ?? 0) < 0 ? 'down' : 'neutral',
    },
    ...(secondaryIdx
      ? [
          {
            label: secondaryIdx.name,
            value: fmtPct(secondaryIdx.pct),
            tone:
              (secondaryIdx.pct ?? 0) > 0
                ? ('up' as const)
                : (secondaryIdx.pct ?? 0) < 0
                  ? ('down' as const)
                  : ('neutral' as const),
          },
        ]
      : []),
    {
      label: '两市成交',
      value: formatTurnoverCompact(data.total_turnover_yi, diffYi),
      tone: (diffYi ?? 0) > 0 ? 'up' : (diffYi ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '涨跌',
      value: `${breadth.up ?? 0} / ${breadth.down ?? 0}`,
      tone: (breadth.up ?? 0) >= (breadth.down ?? 0) ? 'up' : 'down',
    },
  ];

  const fallbackHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    `两市成交${data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()}亿` : '--'}，${shIdx?.name || '沪指'}${fmtPct(shIdx?.pct)}`;

  const templateHeadline = deriveThesisHeadline(card.stage_verdict, fallbackHeadline);
  const effectiveHeadline = (customHeadline.trim() || templateHeadline).trim();
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const causalSteps = buildCausalSteps(catalysts, indices, topInds, botInds, breadth, diffYi);

  const ladderStruct = data.ladder_structure || card.ladder_structure || null;
  const promoRate = breadth.promotion_rate_pct ?? sent.promotion_rate_pct;
  const ladderRightMeta = ladderStruct?.structure_label
    ? `${ladderStruct.structure_label} · 炸板 ${breadth.broken ?? 0} 家`
    : `最高 ${breadth.max_board ?? 1} 板 · 炸板 ${breadth.broken ?? 0} 家`;

  const compactSubtitle = [
    sent.temperature !== undefined && sent.temperature !== null ? `情绪温度 ${sent.temperature}℃` : '',
    breadth.limit_up !== undefined ? `涨停 ${breadth.limit_up} 家` : '',
    breadth.seal_rate_pct !== undefined && breadth.seal_rate_pct !== null
      ? `封板率 ${breadth.seal_rate_pct}%`
      : '',
    promoRate !== undefined && promoRate !== null ? `晋级率 ${promoRate}%` : '',
    breadth.prev_zt_premium_pct !== undefined && breadth.prev_zt_premium_pct !== null
      ? `昨涨停今溢价 ${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
      : '',
    ladderStruct?.has_gap && ladderStruct?.structure_label ? ladderStruct.structure_label : '',
    priorVerif?.available && priorVerif?.hit_label ? `早盘定调回溯：${priorVerif.hit_label}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  const defenseItems: string[] =
    (card.watch_signals || []).filter(Boolean).length > 0
      ? card.watch_signals
      : card.stage_verdict
        ? [card.stage_verdict]
        : [];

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
                <b style={{ color: pal.cardText }}>{breadth.limit_up ?? 0}</b> 家（封板率{' '}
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
                title="次日观察与防线"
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

    // 2) 极速一屏版：手机一屏 3 秒快卡
    if (template === 'wechat') {
      return (
        <>
          <div
            style={{
              backgroundColor: '#FFFFFF',
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '11px 13px',
            }}
          >
            <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={3} />
          </div>

          <CardDefenseLines
            template={template}
            title="次日硬防线"
            items={defenseItems.slice(0, 2)}
            renderText={(txt) => <HighlightedText text={txt} />}
          />
        </>
      );
    }

    // 3) classic 纯白现代版：蝴蝶红绿反差图 + TG 三步因果链 + 冰蓝钴蓝左杠次日防线
    return (
      <>
        <div>
          <CardSectionHeader
            template={template}
            index="01"
            title="板块强弱对照"
            rightMeta={ladderRightMeta}
          />
          <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={4} />
        </div>

        <div>
          <CardSectionHeader template={template} index="02" title="盘面传导逻辑" />
          <CardCausalChain template={template} steps={causalSteps} />
        </div>

        <CardDefenseLines
          template={template}
          title="次日硬防线与应对路标"
          items={defenseItems}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
      </>
    );
  };

  const renderDetailModeBody = (pal: ReturnType<typeof getClientCardPalette>) => (
    <>
      {(card.key_points || []).length > 0 && (
        <div
          style={{
            backgroundColor: pal.highlightBoxBg,
            border: pal.highlightBoxBorder,
            borderRadius: pal.isEditorial ? 4 : 9,
            padding: '12px 14px',
          }}
        >
          <CardSectionHeader template={template} title="今日 30 秒核心看点速读" rightMeta="重点标注" />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {card.key_points.map((kp: any, idx: number) => (
              <div
                key={idx}
                style={{ display: 'flex', alignItems: 'flex-start', gap: 9, fontSize: 12.5, lineHeight: 1.55 }}
              >
                <span
                  style={{
                    display: 'inline-block',
                    backgroundColor: pal.accentColor,
                    color: '#FFFFFF',
                    fontWeight: 800,
                    fontSize: 11,
                    padding: '2px 7px',
                    borderRadius: 4,
                    flexShrink: 0,
                    marginTop: 1,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  看点{idx + 1}·{kp.tag}
                </span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <b style={{ color: pal.cardText }}>
                    <HighlightedText text={kp.title} />
                  </b>
                  {kp.hint && (
                    <div style={{ fontSize: 11.5, color: pal.highlightHint, marginTop: 2 }}>↳ {kp.hint}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {priorVerif?.available && (
        <div
          style={{
            backgroundColor: pal.verifBg,
            border: pal.verifBorder,
            borderRadius: pal.isEditorial ? 4 : 9,
            padding: '10px 13px',
            fontSize: 12,
            lineHeight: 1.55,
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              marginBottom: 3,
            }}
          >
            <b style={{ color: pal.verifTitle, minWidth: 0 }}>
              {priorVerif.source_label || '前序盘面定调与观察回溯'}
            </b>
            <span
              style={{
                fontWeight: 700,
                color: priorVerif.hit_color || pal.accentColor,
                fontSize: 11.5,
                flexShrink: 0,
                whiteSpace: 'nowrap',
              }}
            >
              收盘状态：{priorVerif.hit_label}
            </span>
          </div>
          {priorVerif.prior_signpost && (
            <div style={{ color: pal.mutedText, fontSize: 11.5 }}>
              原阶段定调：{priorVerif.prior_signpost}
            </div>
          )}
          <div style={{ color: pal.cardText, marginTop: 2 }}>{priorVerif.actual_summary}</div>
          {Array.isArray(priorVerif.propositions) && priorVerif.propositions.length > 0 && (
            <div style={{ marginTop: 6, paddingTop: 6, borderTop: `1px dashed ${pal.hairline}`, display: 'flex', flexDirection: 'column', gap: 4 }}>
              {priorVerif.hit_summary && (
                <div style={{ fontSize: 11, fontWeight: 700, color: pal.verifTitle }}>
                  明日验证命题回溯 · {priorVerif.hit_summary}
                </div>
              )}
              {priorVerif.propositions.map((prop: any, idx: number) => (
                <div key={prop.id || idx} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8, fontSize: 11.4 }}>
                  <span style={{ color: pal.subText }}>
                    <b style={{ color: prop.status === 'hit' ? pal.upText : prop.status === 'miss' ? pal.downText : pal.mutedText, marginRight: 5 }}>
                      {prop.badge}
                    </b>
                    {prop.label}
                  </span>
                  <span style={{ color: pal.mutedText, fontSize: 11, flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
                    {prop.actual_value}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div>
        <CardSectionHeader template={template} index="01" title="大盘六大核心指数与两市量能定格" />
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
          {indices.slice(0, 6).map((idx: any) => {
            const up = (idx.pct ?? 0) >= 0;
            return (
              <div
                key={idx.symbol || idx.name}
                style={{
                  backgroundColor: pal.panelBg,
                  border: pal.panelBorder,
                  borderTop: `2.5px solid ${up ? pal.upBarFill : pal.downBarFill}`,
                  borderRadius: pal.isEditorial ? 4 : 8,
                  padding: '8px 11px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
                  <b style={{ color: pal.cardText }}>{idx.name}</b>
                  <span
                    style={{
                      fontWeight: 800,
                      fontSize: 11.5,
                      color: up ? pal.upText : pal.downText,
                      backgroundColor: up ? pal.upPillBg : pal.downPillBg,
                      padding: '1px 6px',
                      borderRadius: 4,
                      fontVariantNumeric: 'tabular-nums',
                    }}
                  >
                    {fmtPct(idx.pct)}
                  </span>
                </div>
                <div
                  style={{
                    fontSize: 15.5,
                    fontWeight: 800,
                    color: up ? pal.upText : pal.downText,
                    marginTop: 4,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {fmtNum(idx.price, 2)}
                </div>
              </div>
            );
          })}
        </div>
        <div
          style={{
            marginTop: 8,
            backgroundColor: pal.panelBg,
            border: pal.panelBorder,
            borderRadius: pal.isEditorial ? 4 : 8,
            padding: '9px 13px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            fontSize: 12.5,
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          <span>
            <b style={{ color: pal.subText }}>沪深两市成交额：</b>
            <b style={{ color: pal.cardText, fontSize: 14.5 }}>
              {data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()} 亿` : '--'}
            </b>
          </span>
          <span style={{ color: (diffYi ?? 0) >= 0 ? pal.upText : pal.downText, fontWeight: 700 }}>
            {diffYi !== null && diffYi !== undefined
              ? `较昨 ${diffYi >= 0 ? '放量 +' : '缩量 '}${diffYi}亿 (${(diffPct ?? 0) >= 0 ? '+' : ''}${diffPct}%)`
              : ''}
          </span>
        </div>
      </div>

      <div>
        <CardSectionHeader
          template={template}
          index="02"
          title="市场情绪与板块冷暖"
          rightMeta={`涨 ${breadth.up ?? 0} / 跌 ${breadth.down ?? 0} · 涨停 ${breadth.limit_up ?? 0} · 封板率 ${breadth.seal_rate_pct ?? '--'}%`}
        />
        <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={4} />
      </div>

      <div>
        <CardSectionHeader template={template} index="03" title="赚钱效应与涨停连板阶梯" />
        <div
          style={{
            backgroundColor: pal.panelBg,
            padding: '11px 14px',
            borderRadius: pal.isEditorial ? 4 : 9,
            border: pal.panelBorder,
            fontSize: 12,
            lineHeight: 1.65,
            color: pal.subText,
          }}
        >
          <div style={{ marginBottom: 7, fontVariantNumeric: 'tabular-nums' }}>
            情绪温度：<b style={{ color: pal.upText }}>{sent.temperature ?? '--'}℃</b> ｜ 昨涨停今溢价：
            <b style={{ color: (breadth.prev_zt_premium_pct ?? 0) >= 0 ? pal.upText : pal.downText }}>
              {breadth.prev_zt_premium_pct !== null && breadth.prev_zt_premium_pct !== undefined
                ? `${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
                : '--'}
            </b>
            {promoRate !== undefined && promoRate !== null && (
              <>
                {' '}｜ 晋级率 <b style={{ color: pal.cardText }}>{promoRate}%</b>
              </>
            )}
            {' '}｜ 炸板 <b style={{ color: pal.cardText }}>{breadth.broken ?? 0}</b> 家 ｜{' '}
            <b style={{ color: ladderStruct?.has_gap ? pal.accentColor : pal.cardText }}>
              {ladderStruct?.structure_label || `最高 ${breadth.max_board ?? 1} 板`}
            </b>
          </div>
          {(card.ladder_summary || []).length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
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
                    <span style={{ color: pal.subText, flex: 1, minWidth: 0 }}>
                      {(tier.stocks || []).join('、')}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <div>
        <CardSectionHeader template={template} index="04" title="今日盘面核心驱动与催化" rightMeta="全时段核实归因" />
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
                  hint={n.reason_hint ? <>↳ 传导逻辑：{n.reason_hint}</> : undefined}
                  metaLeft={
                    <span>
                      影响方向：<b>{n.sector}</b>
                    </span>
                  }
                  metaRight={`出处：${n.source} · ${n.pub_time}`}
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

      <div>
        <CardSectionHeader template={template} index="05" title="收盘阶段定调与次日关键观察路标" />
        <CardVerdictPanel
          template={template}
          verdictLabel="当前盘面定调"
          stageVerdict={card.stage_verdict}
          varsLabel="核心变量与矛盾"
          keyVariables={card.key_variables}
          watchLabel="次日关键观察与应对路标"
          watchSignals={card.watch_signals || []}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
        {(card.falsify_line || card.counter_thesis) && (
          <div
            style={{
              marginTop: 8,
              backgroundColor: pal.subtleBg,
              border: pal.panelBorder,
              borderLeft: `3px solid ${pal.accentColor}`,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: '9px 12px',
              fontSize: 11.8,
              lineHeight: 1.6,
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
    </>
  );

  const renderReviewCardBody = () => {
    const eyebrowText = cardTitle;
    const metaRight = `${data.date || ''} · ${authorTag}`;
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
        coverWatchTitle="02 · 次日关键观察路标"
        watchSignals={card.watch_signals || []}
        complianceFooter={card.compliance_footer}
        bodyGap={template === 'wechat' ? 11 : densityMode === 'thesis' ? 16 : 14}
      >
        {densityMode === 'thesis' ? renderThesisModeBody(pal) : renderDetailModeBody(pal)}
      </ClientReportCanvas>
    );
  };

  return (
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
                { label: '极简观点', value: 'thesis' },
                { label: '完整明细', value: 'detail' },
              ]}
            />
            <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
            {onRefreshCatalysts && (
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={refreshingCatalysts}
                onClick={onRefreshCatalysts}
              >
                重新归因盘面催化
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
        onChange={setCustomHeadline}
        compliance={headlineCompliance}
      />

      {showScenarioEditor && (
        <Card
          size="small"
          type="inner"
          title="✍️ 收盘阶段定调与次日关键观察（实时同步长卡、文字版与次日早报回溯）"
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
                AI 定调生成/润色
              </Button>
            )
          }
          bodyStyle={{ padding: '10px 12px' }}
        >
          <Space direction="vertical" size={7} style={{ width: '100%' }}>
            <Input
              size="small"
              placeholder="一句话定调（选填，如：今日普跌但未出恐慌盘也未极致缩量，明日继续观望等靴子落地）"
              value={scenarioFocus}
              onChange={(e) => onChangeScenarioFocus?.(e.target.value)}
              onPressEnter={() => onGenerateScenariosAi?.()}
            />
            <Input.TextArea
              rows={2}
              placeholder="🎯 当前盘面定调..."
              value={card.stage_verdict || ''}
              onChange={(e) => onChangeVerdict?.('stage_verdict', e.target.value)}
              style={{ fontSize: 12 }}
            />
            <Input
              size="small"
              addonBefore="⚡ 核心变量"
              value={card.key_variables || ''}
              onChange={(e) => onChangeVerdict?.('key_variables', e.target.value)}
            />
            <Input.TextArea
              rows={2}
              placeholder="👀 次日关键观察与应对路标（每行一条，1~3条即可）..."
              value={(card.watch_signals || []).join('\n')}
              onChange={(e) => onChangeVerdict?.('watch_signals', e.target.value)}
              style={{ fontSize: 12 }}
            />
          </Space>
        </Card>
      )}

      {renderReviewCardBody()}
    </Space>
  );
};
