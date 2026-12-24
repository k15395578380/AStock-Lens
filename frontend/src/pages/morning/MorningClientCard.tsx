import React, { useState } from 'react';
import { Alert, Button, Card, Input, Segmented, Space, Tabs } from 'antd';
import {
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  FileImageOutlined,
  PrinterOutlined,
  RobotOutlined,
  SoundOutlined,
} from '@ant-design/icons';
import { fmtPct } from '../../api';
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
  CardDefenseLines,
  CardNewsRow,
  CardSectionHeader,
  CardVerdictPanel,
} from '../../components/ClientCardPrimitives';
import { CardHeroSpec, CardHeroStat, checkHeadlineCompliance } from '../../utils/complianceGuard';
import { StyleSampleActions } from '../../components/StyleSampleActions';
import { copyTextWithComplianceCheck, exportCardElementToPng, printCardElement } from '../../utils/cardExport';
import { HighlightedText, MiniIntradaySvg } from './MorningShared';

interface MorningClientCardProps {
  ws: any;
  columnTitle: string;
  authorTag: string;
  complianceFooter: string;
  pickedNewsItems: any[];
  aiCardNews: any[] | null;
  wechatCopy: string;
  onChangeWechatCopy: (v: string) => void;
  dividendScript: string;
  onChangeDividendScript: (v: string) => void;
  growthScript: string;
  onChangeGrowthScript: (v: string) => void;
  stageVerdict: string;
  keyVariables: string;
  watchSignalsText: string;
  polishingViewpoint: boolean;
  onChangeViewpoint: (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => void;
  onPolishViewpoint: () => void;
}

type MorningDensityMode = 'thesis' | 'detail';

function deriveMorningThesis(verdict: string | undefined, fallback: string): string {
  const raw = String(verdict || '').trim();
  if (!raw) return fallback;
  const firstClause = raw
    .split(/[。；;\n]/)[0]
    .replace(/^(今日|今天|目前|当前)(盘前|盘面|市场|A股)?(是|为|呈现|属于)?/g, '')
    .trim();
  if (firstClause.length >= 8 && firstClause.length <= 28 && checkHeadlineCompliance(firstClause).passed) {
    return firstClause;
  }
  if (firstClause.length > 28) {
    const parts = firstClause.split(/[，,]/).filter(Boolean);
    if (parts.length >= 2) {
      const merged = `${parts[0]}，${parts[1]}`;
      const cand = merged.length <= 28 ? merged : parts[0];
      if (cand.length >= 8 && checkHeadlineCompliance(cand).passed) return cand;
    }
  }
  return fallback;
}

export const MorningClientCard: React.FC<MorningClientCardProps> = ({
  ws,
  columnTitle,
  authorTag,
  complianceFooter,
  pickedNewsItems,
  aiCardNews,
  wechatCopy,
  onChangeWechatCopy,
  dividendScript,
  onChangeDividendScript,
  growthScript,
  onChangeGrowthScript,
  stageVerdict,
  keyVariables,
  watchSignalsText,
  polishingViewpoint,
  onChangeViewpoint,
  onPolishViewpoint,
}) => {
  const [exportingImg, setExportingImg] = useState<boolean>(false);
  const [template, setTemplate] = useClientCardTemplate('morning', 'classic');
  const [viewMode, setViewMode] = useState<CardViewMode>('full');
  const [densityMode, setDensityMode] = useState<MorningDensityMode>('thesis');
  const [customHeadline, setCustomHeadline] = useState<string>('');

  const intradayList: any[] = ws?.overseas_intraday || [];
  const anchors: any[] = ws?.global_anchors || [];
  const rateAnchors = anchors.filter((a) => a.category === 'fx' || a.category === 'rate');
  const newsList: any[] = ws?.overnight_news || [];
  const keyPoints: any[] = ws?.key_points || [];
  const cardSpec = ws?.drafts?.card_spec || {};
  const snap = ws?.yesterday_snapshot || {};
  const topInds: any[] = snap.industry_rank?.top || [];
  const botInds: any[] = snap.industry_rank?.bottom || [];
  const priorVerif = ws?.prior_verification;

  const resolvedVerdict = stageVerdict || cardSpec.stage_verdict || '';
  const resolvedVars = keyVariables || cardSpec.key_variables || '';
  const parsedSignals = watchSignalsText
    .split('\n')
    .map((s) => s.replace(/^[\d①②③④•·.\s、]+/, '').trim())
    .filter(Boolean)
    .slice(0, 3);
  const resolvedSignals: string[] =
    parsedSignals.length > 0 ? parsedSignals : cardSpec.watch_signals || [];
  const resolvedFooter = complianceFooter || cardSpec.compliance_footer;

  const backendHero: CardHeroSpec | undefined = ws?.card_hero || cardSpec?.card_hero;
  const fallbackHeroStats: CardHeroStat[] = [
    ...intradayList.slice(0, 2).map((it: any) => ({
      label: it.name || '外盘指数',
      value: fmtPct(it.pct),
      tone: ((it.pct ?? 0) > 0 ? 'up' : (it.pct ?? 0) < 0 ? 'down' : 'neutral') as
        | 'up'
        | 'down'
        | 'neutral',
    })),
    {
      label: '前日成交',
      value: snap.total_turnover_yi ? `${snap.total_turnover_yi}亿` : '--',
      tone: 'neutral' as const,
    },
  ].slice(0, 3);

  const fallbackHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    (intradayList[0]
      ? `隔夜${intradayList[0].name}${fmtPct(intradayList[0].pct)}，前日两市成交${snap.total_turnover_yi ?? '--'}亿`
      : cardSpec.subtitle || '隔夜全球映射与盘前核心观察');
  const templateHeadline = deriveMorningThesis(resolvedVerdict, fallbackHeadline);
  const effectiveHeadline = (customHeadline.trim() || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0
      ? backendHero.hero_stats
      : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const copyText = async (txt: string, label: string) => {
    await copyTextWithComplianceCheck(txt, label, ws);
  };

  const handlePrintCard = () => {
    const pal = getClientCardPalette(template);
    printCardElement('clean-morning-card', `${columnTitle} - ${ws?.today_date || ''}`, pal.cardBg, ws);
  };

  const handleExportPng = async (copyToClipboard = false) => {
    if (!headlineCompliance.passed) return;
    setExportingImg(true);
    try {
      const modeSuffix = viewMode === 'cover' ? '_封面卡' : '';
      await exportCardElementToPng({
        facts: ws,
        elementId: 'clean-morning-card',
        filename: `${columnTitle}_${template}${modeSuffix}_${ws?.today_date || '盘前'}.png`,
        copyToClipboard,
        cardLabel: `《${columnTitle}》${viewMode === 'cover' ? '封面速览卡' : '晨报卡'}`,
        onFallback: handlePrintCard,
      });
    } finally {
      setExportingImg(false);
    }
  };

  const displayNews =
    aiCardNews && aiCardNews.length > 0
      ? aiCardNews
      : (pickedNewsItems.length > 0 ? pickedNewsItems.slice(0, 6) : newsList.slice(0, 4)).map(
          (n: any) => ({
            tag: n.level === 'P1' ? '重点' : n.sentiment || '资讯',
            title: n.headline,
            detail: n.detail || '',
            watchpoint: n.watchpoint || '',
            sector: n.sector || '宏观与市场综合',
            pub_time: n.pub_time || '',
            source: n.source || '财联社电报',
          }),
        );

  const defenseItems: string[] =
    resolvedSignals.length > 0 ? resolvedSignals : resolvedVerdict ? [resolvedVerdict] : [];

  const compactSubtitle = [
    rateAnchors[0] ? `${rateAnchors[0].name.replace('收益率', '')} ${rateAnchors[0].value}` : '',
    priorVerif?.available && priorVerif?.hit_label ? `前日定调印证：${priorVerif.hit_label}` : '',
    ws?.ipo_today_banner?.has_events ? ws.ipo_today_banner.summary_line : '',
  ]
    .filter(Boolean)
    .join(' · ');

  const renderOverseasGrid = (
    items: any[],
    pal: ReturnType<typeof getClientCardPalette>,
    cols = 3,
    svgHeight = 32,
  ) => (
    <div style={{ display: 'grid', gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap: 8 }}>
      {items.map((it: any) => {
        const up = (it.pct ?? 0) >= 0;
        return (
          <div
            key={it.code || it.name}
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderTop: `2.5px solid ${up ? pal.upBarFill : pal.downBarFill}`,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: '8px 10px',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
              <b style={{ color: pal.cardText }}>{it.name}</b>
              <span
                style={{
                  fontWeight: 800,
                  fontSize: 11.5,
                  color: up ? pal.upText : pal.downText,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {fmtPct(it.pct)}
              </span>
            </div>
            <div
              style={{
                fontSize: 11.4,
                color: pal.mutedText,
                fontWeight: 600,
                marginBottom: 3,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {it.last}
            </div>
            <MiniIntradaySvg points={it.points} prevClose={it.prev_close} pct={it.pct} height={svgHeight} />
          </div>
        );
      })}
    </div>
  );

  const renderThesisModeBody = (pal: ReturnType<typeof getClientCardPalette>) => {
    if (template === 'blackgold') {
      return (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1px 1.05fr',
            gap: 18,
            alignItems: 'start',
          }}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {intradayList.length > 0 && (
              <div>
                <CardSectionHeader template={template} index="01" title="隔夜外盘映射" />
                <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
                  {intradayList.slice(0, 4).map((it: any) => {
                    const up = (it.pct ?? 0) >= 0;
                    return (
                      <div
                        key={it.code || it.name}
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          paddingBottom: 6,
                          borderBottom: `1px solid ${pal.hairline}`,
                          fontSize: 12.2,
                        }}
                      >
                        <span style={{ fontWeight: 700, color: pal.cardText }}>{it.name}</span>
                        <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontVariantNumeric: 'tabular-nums' }}>
                          <span style={{ color: pal.mutedText, fontSize: 11.5 }}>{it.last}</span>
                          <b style={{ color: up ? pal.upText : pal.downText }}>{fmtPct(it.pct)}</b>
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {rateAnchors.length > 0 && (
              <div
                style={{
                  backgroundColor: pal.subtleBg,
                  borderRadius: 4,
                  padding: '9px 11px',
                  fontSize: 11.8,
                }}
              >
                <div style={{ fontWeight: 800, color: pal.sectionTitle, marginBottom: 5 }}>汇率与长债锚</div>
                {rateAnchors.slice(0, 3).map((r: any, idx: number) => (
                  <div
                    key={idx}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      marginTop: idx > 0 ? 4 : 0,
                      fontVariantNumeric: 'tabular-nums',
                    }}
                  >
                    <span style={{ color: pal.mutedText }}>{r.name.replace('收益率', '')}</span>
                    <b style={{ color: pal.cardText }}>{r.value}</b>
                  </div>
                ))}
              </div>
            )}

            {topInds.length > 0 && (
              <div style={{ fontSize: 11.6, color: pal.subText, lineHeight: 1.6 }}>
                <b style={{ color: pal.upText }}>前日主线：</b>
                {topInds.slice(0, 3).map((it: any) => `${it.name}(${fmtPct(it.pct)})`).join('、')}
              </div>
            )}
          </div>

          <div style={{ width: 1, height: '100%', backgroundColor: pal.hairline }} />

          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <CardDefenseLines
              template={template}
              variant="editorial"
              title="今日开盘防线与观察"
              items={defenseItems}
              renderText={(txt) => <HighlightedText text={txt} />}
            />

            {displayNews.length > 0 && (
              <div>
                <CardSectionHeader template={template} title="昨夜核心要闻" />
                {displayNews.slice(0, 2).map((n: any, i: number, arr: any[]) => {
                  const tagTxt = n.tag || '要闻';
                  const tone = ['利好', '偏暖'].includes(tagTxt)
                    ? 'warm'
                    : ['利空', '审慎'].includes(tagTxt)
                      ? 'cold'
                      : tagTxt === '重点'
                        ? 'key'
                        : 'neutral';
                  return (
                    <CardNewsRow
                      key={i}
                      template={template}
                      tag={tagTxt}
                      tone={tone}
                      title={<HighlightedText text={n.title} />}
                      hint={n.watchpoint ? <>↳ {n.watchpoint}</> : undefined}
                      isLast={i === arr.length - 1}
                    />
                  );
                })}
              </div>
            )}
          </div>
        </div>
      );
    }

    if (template === 'wechat') {
      return (
        <>
          {intradayList.length > 0 && renderOverseasGrid(intradayList.slice(0, 3), pal, 3, 26)}

          {displayNews.length > 0 && (
            <div
              style={{
                backgroundColor: '#FFFFFF',
                border: pal.panelBorder,
                borderRadius: 9,
                padding: '10px 13px',
              }}
            >
              <CardSectionHeader template={template} index="01" title="昨夜核心要闻" />
              {displayNews.slice(0, 2).map((n: any, i: number, arr: any[]) => (
                <CardNewsRow
                  key={i}
                  template={template}
                  tag={n.tag || '要闻'}
                  tone={n.tag === '重点' ? 'key' : 'neutral'}
                  title={<HighlightedText text={n.title} />}
                  hint={n.watchpoint ? <>↳ {n.watchpoint}</> : undefined}
                  isLast={i === arr.length - 1}
                />
              ))}
            </div>
          )}

          <CardDefenseLines
            template={template}
            title="今日开盘硬防线"
            items={defenseItems.slice(0, 2)}
            renderText={(txt) => <HighlightedText text={txt} />}
          />
        </>
      );
    }

    return (
      <>
        {intradayList.length > 0 && (
          <div>
            <CardSectionHeader
              template={template}
              index="01"
              title="隔夜全球核心分时映射"
              rightMeta={
                rateAnchors.length > 0
                  ? rateAnchors
                      .slice(0, 2)
                      .map((r: any) => `${r.name.replace('收益率', '')} ${r.value}`)
                      .join(' · ')
                  : undefined
              }
            />
            {renderOverseasGrid(intradayList.slice(0, 3), pal, 3, 32)}
          </div>
        )}

        {displayNews.length > 0 && (
          <div>
            <CardSectionHeader template={template} index="02" title="昨夜今晨核心要闻" rightMeta="去噪精选" />
            <div
              style={{
                backgroundColor: pal.panelBg,
                border: pal.panelBorder,
                borderRadius: 9,
                padding: '11px 14px',
              }}
            >
              {displayNews.slice(0, 3).map((n: any, i: number, arr: any[]) => {
                const tagTxt = n.tag || '资讯';
                const tone = ['利好', '偏暖'].includes(tagTxt)
                  ? 'warm'
                  : ['利空', '审慎'].includes(tagTxt)
                    ? 'cold'
                    : tagTxt === '重点'
                      ? 'key'
                      : 'neutral';
                return (
                  <CardNewsRow
                    key={i}
                    template={template}
                    tag={tagTxt}
                    tone={tone}
                    title={<HighlightedText text={n.title} />}
                    hint={n.watchpoint ? <>↳ {n.watchpoint}</> : undefined}
                    metaLeft={n.sector ? <span>方向：<b>{n.sector}</b></span> : undefined}
                    isLast={i === arr.length - 1}
                  />
                );
              })}
            </div>
          </div>
        )}

        <CardDefenseLines
          template={template}
          title="今日开盘硬防线与应对路标"
          items={defenseItems}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
      </>
    );
  };

  const renderDetailModeBody = (pal: ReturnType<typeof getClientCardPalette>) => (
    <>
      {ws?.ipo_today_banner?.has_events && (
        <div
          style={{
            backgroundColor: pal.highlightBoxBg,
            border: pal.highlightBoxBorder,
            borderRadius: pal.isEditorial ? 4 : 8,
            padding: '8px 13px',
            fontSize: 12,
            color: pal.highlightTitle,
            fontWeight: 600,
            lineHeight: 1.5,
          }}
        >
          📅 {ws.ipo_today_banner.summary_line}
        </div>
      )}

      {keyPoints.length > 0 && (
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
            {keyPoints.map((kp: any, idx: number) => (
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
              {priorVerif.source_label || '前日盘面定调与观察印证'}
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
                  前日验证命题回溯 · {priorVerif.hit_summary}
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

      {intradayList.length > 0 && (
        <div>
          <CardSectionHeader template={template} index="01" title="隔夜全球核心指数分时走势与跨市场锚点" />
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
            {intradayList.map((it: any) => {
              const up = (it.pct ?? 0) >= 0;
              return (
                <div
                  key={it.code}
                  style={{
                    backgroundColor: pal.panelBg,
                    border: pal.panelBorder,
                    borderTop: `2.5px solid ${up ? pal.upBarFill : pal.downBarFill}`,
                    borderRadius: pal.isEditorial ? 4 : 8,
                    padding: '8px 10px',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
                    <b style={{ color: pal.cardText }}>{it.name}</b>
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
                      {fmtPct(it.pct)}
                    </span>
                  </div>
                  <div
                    style={{
                      fontSize: 12,
                      color: pal.mutedText,
                      fontWeight: 600,
                      marginBottom: 3,
                      fontVariantNumeric: 'tabular-nums',
                    }}
                  >
                    {it.last}
                  </div>
                  <MiniIntradaySvg points={it.points} prevClose={it.prev_close} pct={it.pct} height={34} />
                </div>
              );
            })}
            {rateAnchors.slice(0, 1).map((_ra: any, idx: number) => (
              <div
                key={idx}
                style={{
                  backgroundColor: pal.panelBg,
                  border: pal.panelBorder,
                  borderRadius: pal.isEditorial ? 4 : 8,
                  padding: '8px 10px',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                }}
              >
                <div style={{ fontSize: 12, fontWeight: 700, color: pal.sectionTitle }}>汇率与长债锚</div>
                {rateAnchors.slice(0, 3).map((r: any, j: number) => (
                  <div
                    key={j}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      fontSize: 11.5,
                      fontVariantNumeric: 'tabular-nums',
                    }}
                  >
                    <span style={{ color: pal.mutedText }}>{r.name.replace('收益率', '')}</span>
                    <b style={{ color: pal.cardText }}>{r.value}</b>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}

      {(topInds.length > 0 || (snap.indices || []).length > 0) && (
        <div>
          <CardSectionHeader
            template={template}
            index="02"
            title="A 股上一交易日量价定格"
            rightMeta={
              <span>
                成交约 <b style={{ color: pal.upText }}>{snap.total_turnover_yi ?? '--'} 亿</b>
              </span>
            }
          />
          <CardButterflyRank template={template} topItems={topInds} bottomItems={botInds} maxRows={4} />
        </div>
      )}

      <div>
        <CardSectionHeader template={template} index="03" title="昨夜今晨重点政策与产业资讯" rightMeta="已核实客观事实" />
        <div
          style={{
            backgroundColor: pal.panelBg,
            padding: '12px 14px',
            borderRadius: pal.isEditorial ? 4 : 9,
            border: pal.panelBorder,
          }}
        >
          {displayNews.map((n: any, i: number, arr: any[]) => {
            const tagTxt = n.tag || '资讯';
            const tone = ['利好', '偏暖'].includes(tagTxt)
              ? 'warm'
              : ['利空', '审慎'].includes(tagTxt)
                ? 'cold'
                : tagTxt === '重点'
                  ? 'key'
                  : 'neutral';
            return (
              <CardNewsRow
                key={i}
                template={template}
                tag={tagTxt}
                tone={tone}
                title={<HighlightedText text={n.title} />}
                detail={
                  n.detail ? (
                    <>
                      具体内容：<HighlightedText text={n.detail} />
                    </>
                  ) : undefined
                }
                hint={
                  n.watchpoint ? (
                    <>
                      盘前观察：<HighlightedText text={n.watchpoint} />
                    </>
                  ) : undefined
                }
                metaLeft={
                  n.sector ? (
                    <span style={{ color: pal.accentColor }}>
                      涉及行业/方向：<b>{n.sector}</b>
                    </span>
                  ) : undefined
                }
                metaRight={
                  n.pub_time || n.source
                    ? `出处：${n.source || '公开电报'}${n.pub_time ? ` · ${String(n.pub_time).slice(0, 16)}` : ''}`
                    : undefined
                }
                isLast={i === arr.length - 1}
              />
            );
          })}
        </div>
      </div>

      <div>
        <CardSectionHeader template={template} index="04" title="今日盘面阶段定调与关键观察路标" />
        <CardVerdictPanel
          template={template}
          verdictLabel="当前盘面定调"
          stageVerdict={resolvedVerdict}
          varsLabel="今日核心变量"
          keyVariables={resolvedVars}
          watchLabel="关键观察与应对路标"
          watchSignals={resolvedSignals}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
      </div>
    </>
  );

  const renderMorningVisualCard = () => {
    const eyebrowText = columnTitle;
    const metaRight = `${ws?.today_date || ''} · ${authorTag}`;
    const pal = getClientCardPalette(template);

    return (
      <ClientReportCanvas
        elementId="clean-morning-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow={`${columnTitle} · 极速一屏`}
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={compactSubtitle || cardSpec.subtitle || '晨间客观资讯 · 外盘分时映射 · 开盘观察'}
        leadVerdict={
          template === 'blackgold' && densityMode === 'thesis'
            ? resolvedVerdict || compactSubtitle
            : undefined
        }
        heroStats={heroStats}
        coverVerdictLabel="01 · 今日盘前核心定调"
        stageVerdict={resolvedVerdict}
        keyVariables={resolvedVars}
        coverWatchTitle="02 · 今日开盘关键观察"
        watchSignals={resolvedSignals}
        complianceFooter={resolvedFooter}
        bodyGap={template === 'wechat' ? 11 : densityMode === 'thesis' ? 15 : 14}
      >
        {densityMode === 'thesis' ? renderThesisModeBody(pal) : renderDetailModeBody(pal)}
      </ClientReportCanvas>
    );
  };

  return (
    <Card bodyStyle={{ padding: '8px 20px 20px' }}>
      <Tabs
        defaultActiveKey="visual_card"
        items={[
          {
            key: 'visual_card',
            label: (
              <span>
                <FileImageOutlined /> ① 图文晨报卡（3 套浅色模板 · 一键导出发客户）
              </span>
            ),
            children: (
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
                    <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
                    <Segmented
                      size="small"
                      value={densityMode}
                      onChange={(v) => setDensityMode(v as MorningDensityMode)}
                      options={[
                        { label: '极简观点', value: 'thesis' },
                        { label: '完整明细', value: 'detail' },
                      ]}
                    />
                    <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
                  </Space>
                  <Space wrap size={6}>
                    <Button
                      size="small"
                      type="primary"
                      icon={<CopyOutlined />}
                      loading={exportingImg}
                      disabled={!headlineCompliance.passed}
                      onClick={() => handleExportPng(true)}
                    >
                      {viewMode === 'cover' ? '复制封面卡发微信' : '复制长图直发微信'}
                    </Button>
                    <Button
                      size="small"
                      icon={<DownloadOutlined />}
                      loading={exportingImg}
                      disabled={!headlineCompliance.passed}
                      onClick={() => handleExportPng(false)}
                    >
                      {viewMode === 'cover' ? '下载封面 PNG' : '下载 PNG 长图'}
                    </Button>
                    <Button
                      size="small"
                      icon={<PrinterOutlined />}
                      disabled={!headlineCompliance.passed}
                      onClick={handlePrintCard}
                    >
                      PDF
                    </Button>
                  </Space>
                </div>

                <CardHeadlineEditorBar
                  value={customHeadline || effectiveHeadline}
                  templateHeadline={templateHeadline}
                  onChange={setCustomHeadline}
                  compliance={headlineCompliance}
                />

                <Card
                  size="small"
                  type="inner"
                  title="✍️ 我的盘前定调与关键观察（阶段定调 · 核心变量 · 观察信号 · 实时同步长卡）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<RobotOutlined />}
                      loading={polishingViewpoint}
                      onClick={onPolishViewpoint}
                    >
                      AI 润色补全定调
                    </Button>
                  }
                  bodyStyle={{ padding: '10px 12px' }}
                >
                  <Space direction="vertical" size={8} style={{ width: '100%' }}>
                    <Input.TextArea
                      rows={2}
                      placeholder="🎯 当前盘面定调（如：急跌后尚未出现恐慌出清与极致缩量，短期仍处靴子落地前的休整观望窗口）..."
                      value={stageVerdict}
                      onChange={(e) => onChangeViewpoint('stage_verdict', e.target.value)}
                      style={{ fontSize: 12.5 }}
                    />
                    <Input
                      size="small"
                      addonBefore="⚡ 今日核心变量"
                      placeholder="填今天最影响盘面的 1~2 个增量变化（如：纳指23小时交易放大科技日内波动）..."
                      value={keyVariables}
                      onChange={(e) => onChangeViewpoint('key_variables', e.target.value)}
                    />
                    <Input.TextArea
                      rows={2}
                      placeholder="👀 关键观察与应对路标（每行一条，1~3条即可，不凑绿黄红三态）..."
                      value={watchSignalsText}
                      onChange={(e) => onChangeViewpoint('watch_signals', e.target.value)}
                      style={{ fontSize: 12 }}
                    />
                  </Space>
                </Card>

                {renderMorningVisualCard()}
              </Space>
            ),
          },
          {
            key: 'wechat',
            label: (
              <span>
                <EditOutlined /> ② 微信纯文字重点版（可微调复制）
              </span>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Alert
                  type="success"
                  showIcon
                  message="已加入 🔴30秒核心看点 与 重点符号标注，适合直接复制粘贴到客户微信群"
                  action={
                    <Space wrap>
                      <StyleSampleActions sceneType="盘前早报" currentContent={wechatCopy} />
                      <Button
                        type="primary"
                        icon={<CopyOutlined />}
                        onClick={() => copyText(wechatCopy, `${columnTitle}微信早报`)}
                      >
                        一键复制发微信
                      </Button>
                    </Space>
                  }
                />
                <Input.TextArea
                  rows={18}
                  value={wechatCopy}
                  onChange={(e) => onChangeWechatCopy(e.target.value)}
                  style={{
                    fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif',
                    fontSize: 13.5,
                    lineHeight: 1.7,
                  }}
                />
              </Space>
            ),
          },
          {
            key: 'tiered',
            label: (
              <span>
                <SoundOutlined /> ③ 分层客户 1对1 口径（稳健 vs 成长）
              </span>
            ),
            children: (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Card
                  size="small"
                  style={{ borderLeft: '4px solid #1677ff' }}
                  title="🛡️ 面向【稳健 / 红利收息型客户】沟通口径（持有银行、水电、高股息、固收+）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<CopyOutlined />}
                      onClick={() => copyText(dividendScript, '稳健型客户沟通口径')}
                    >
                      复制话术
                    </Button>
                  }
                >
                  <Input.TextArea
                    rows={5}
                    value={dividendScript}
                    onChange={(e) => onChangeDividendScript(e.target.value)}
                    style={{ fontSize: 13.5, lineHeight: 1.65 }}
                  />
                </Card>

                <Card
                  size="small"
                  style={{ borderLeft: '4px solid #7c3aed' }}
                  title="🚀 面向【进取 / 硬科技成长型客户】沟通口径（持有半导体、AI算力、新能源、宽基）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<CopyOutlined />}
                      onClick={() => copyText(growthScript, '进取型客户沟通口径')}
                    >
                      复制话术
                    </Button>
                  }
                >
                  <Input.TextArea
                    rows={5}
                    value={growthScript}
                    onChange={(e) => onChangeGrowthScript(e.target.value)}
                    style={{ fontSize: 13.5, lineHeight: 1.65 }}
                  />
                </Card>
              </Space>
            ),
          },
        ]}
      />
    </Card>
  );
};
