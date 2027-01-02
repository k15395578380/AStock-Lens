import { Dakang } from '../../components/Dakang';
import { MarketThread, priorRows, ResearchRows, intradayLines } from '../../components/MarketThread';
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
import { SyncOutlined } from '@ant-design/icons';
import { ActionStripNode } from './MorningActionStrip';
import { HighlightedText, MiniIntradaySvg } from './MorningShared';

interface MorningClientCardProps {
  ws: any;
  columnTitle: string;
  authorTag: string;
  complianceFooter: string;
  pickedNewsItems: any[];
  aiCardNews: any[] | null;
  todayActionStrip?: ActionStripNode[];
  includeActionStrip?: boolean;
  wechatCopy: string;
  onChangeWechatCopy: (v: string) => void;
  onSyncLocalWechat?: (overrideHeadline?: string) => void;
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
  todayActionStrip = [],
  includeActionStrip = true,
  wechatCopy,
  onChangeWechatCopy,
  onSyncLocalWechat,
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

  const formatYiCompact = (yi: number | undefined | null) => {
    if (!yi) return '--';
    return Math.abs(yi) >= 10000 ? `${(yi / 10000).toFixed(2)}万亿` : `${Math.round(yi)}亿`;
  };
  const fallbackHeadline =
    backendHero?.headline ||
    backendHero?.template_headline ||
    (intradayList[0]?.pct != null
      ? `${intradayList[0].name} ${fmtPct(intradayList[0].pct)}${snap.total_turnover_yi ? ` · 前日成交 ${formatYiCompact(snap.total_turnover_yi)}` : ''}`
      : `${ws?.today_date ? `${ws.today_date.slice(5)} ` : ''}盘前数据速览`);
  React.useEffect(()=>setCustomHeadline(''),[ws?.today_date, ws?.ai_headline]);
  const aiTitle = String(ws?.ai_headline || '').trim();
  const isClicheMorningTitle = /开盘先看低位承接|开盘看强势能否延续/.test(aiTitle);
  const templateHeadline =
    aiTitle && !isClicheMorningTitle && !/我|咱/.test(aiTitle) && checkHeadlineCompliance(aiTitle).passed
      ? aiTitle
      : fallbackHeadline;
  const effectiveHeadline = (customHeadline.trim() || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0
      ? backendHero.hero_stats
      : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const copyText = async (txt: string, label: string) => {
    await copyTextWithComplianceCheck(txt, label);
  };

  const handlePrintCard = () => {
    const pal = getClientCardPalette(template);
    printCardElement('clean-morning-card', `${columnTitle} - ${ws?.today_date || ''}`, pal.cardBg);
  };

  const handleExportPng = async (copyToClipboard = false) => {
    if (!headlineCompliance.passed) return;
    setExportingImg(true);
    try {
      const modeSuffix = viewMode === 'cover' ? '_封面卡' : '';
      await exportCardElementToPng({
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
    snap.total_turnover_yi && '上个交易日成交 '+snap.total_turnover_yi+'亿',
    topInds[0]?.name && '强势 '+topInds[0].name,
    botInds[0]?.name && '弱势 '+botInds[0].name,
  ].filter(Boolean)
    .join(' · ');


  const renderActionNodesBox = (pal: ReturnType<typeof getClientCardPalette>, maxItems = 4) => {
    if (!includeActionStrip || !todayActionStrip || todayActionStrip.length === 0) return null;
    return (
      <div
        style={{
          backgroundColor: pal.highlightBoxBg,
          border: pal.highlightBoxBorder,
          borderRadius: pal.isEditorial ? 4 : 8,
          padding: '9px 12px',
          display: 'flex',
          flexDirection: 'column',
          gap: 5,
        }}
      >
        <div style={{ fontSize: 11.5, fontWeight: 800, color: pal.highlightTitle }}>
          📅 今日必做时间节点（打新 · 缴款 · 资金 · 宏观）
        </div>
        {todayActionStrip.slice(0, maxItems).map((nd) => (
          <div
            key={nd.id}
            style={{
              display: 'flex',
              alignItems: 'baseline',
              gap: 7,
              fontSize: 11.8,
              lineHeight: 1.45,
              color: pal.cardText,
            }}
          >
            <span
              style={{
                fontWeight: 800,
                fontSize: 10.8,
                color: pal.accentColor,
                fontVariantNumeric: 'tabular-nums',
                flexShrink: 0,
                minWidth: 64,
              }}
            >
              {nd.time_window}
            </span>
            <span style={{ fontWeight: 700, color: pal.highlightTitle, flexShrink: 0 }}>[{nd.tag}]</span>
            <span style={{ flex: 1, minWidth: 0 }}>
              <b>{nd.title}</b>
              {nd.detail ? <span style={{ color: pal.mutedText }}> · {nd.detail}</span> : null}
            </span>
          </div>
        ))}
      </div>
    );
  };

  const renderCompactPriorBadge = (pal: ReturnType<typeof getClientCardPalette>) => {
    if (priorVerif?.available) {
      return (
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 8,
            fontSize: 11.2,
            color: pal.mutedText,
            backgroundColor: pal.subtleBg,
            borderRadius: pal.isEditorial ? 3 : 6,
            padding: '5px 10px',
          }}
        >
          <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            昨日路标回溯：{priorVerif.hit_summary || priorVerif.actual_summary || '已印证'}
          </span>
          <b style={{ color: priorVerif.hit_color || pal.accentColor, flexShrink: 0, whiteSpace: 'nowrap' }}>
            {priorVerif.hit_label}
          </b>
        </div>
      );
    }
    const prev = ws?.yesterday_handoff;
    if (prev?.verdict) {
      return (
        <div
          style={{
            fontSize: 11.2,
            color: pal.mutedText,
            backgroundColor: pal.subtleBg,
            borderRadius: pal.isEditorial ? 3 : 6,
            padding: '5px 10px',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          承接 {prev.date} 定调：{prev.verdict}
        </div>
      );
    }
    return null;
  };

  const renderCompactDataStrip = (pal: ReturnType<typeof getClientCardPalette>) => {
    const pickedOverseas = intradayList.slice(0, 2);
    const firstRate = rateAnchors[0];
    const tiles: { label: string; value: string; sub?: string; tone?: 'up' | 'down' | 'neutral' }[] = [
      ...pickedOverseas.map((it: any) => ({
        label: it.name,
        value: fmtPct(it.pct),
        sub: it.last != null ? String(it.last) : undefined,
        tone: ((it.pct ?? 0) > 0 ? 'up' : (it.pct ?? 0) < 0 ? 'down' : 'neutral') as 'up' | 'down' | 'neutral',
      })),
      ...(firstRate
        ? [
            {
              label: String(firstRate.name || '汇率/长债').replace('收益率', ''),
              value: String(firstRate.value ?? '--'),
              sub: rateAnchors[1] ? `${String(rateAnchors[1].name || '').replace('收益率', '')} ${rateAnchors[1].value}` : undefined,
              tone: 'neutral' as const,
            },
          ]
        : []),
      {
        label: '昨日A股成交',
        value: snap.total_turnover_yi ? `${snap.total_turnover_yi}亿` : '--',
        sub:
          snap.breadth?.up != null && snap.breadth?.down != null
            ? `涨${snap.breadth.up} / 跌${snap.breadth.down}`
            : undefined,
        tone: 'neutral' as const,
      },
    ].slice(0, 4);

    return (
      <div
        style={{
          backgroundColor: pal.panelBg,
          border: pal.panelBorder,
          borderRadius: pal.isEditorial ? 4 : 8,
          padding: '9px 11px',
          display: 'flex',
          flexDirection: 'column',
          gap: 7,
        }}
      >
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: `repeat(${tiles.length}, minmax(0, 1fr))`,
            gap: 8,
          }}
        >
          {tiles.map((t, idx) => (
            <div
              key={idx}
              style={{
                borderLeft: idx > 0 ? `1px solid ${pal.hairline}` : 'none',
                paddingLeft: idx > 0 ? 8 : 0,
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: 10.8, color: pal.mutedText, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {t.label}
              </div>
              <div
                style={{
                  fontSize: 13.5,
                  fontWeight: 800,
                  fontVariantNumeric: 'tabular-nums',
                  color: t.tone === 'up' ? pal.upText : t.tone === 'down' ? pal.downText : pal.cardText,
                  marginTop: 1,
                }}
              >
                {t.value}
              </div>
              {t.sub && (
                <div style={{ fontSize: 10.4, color: pal.mutedText, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {t.sub}
                </div>
              )}
            </div>
          ))}
        </div>
        {(topInds.length > 0 || botInds.length > 0) && (
          <div
            style={{
              borderTop: `1px dashed ${pal.hairline}`,
              paddingTop: 6,
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              gap: 6,
              fontSize: 11.2,
              color: pal.subText,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            {topInds.length > 0 && (
              <span>
                <b style={{ color: pal.upText }}>昨日领涨：</b>
                {topInds
                  .slice(0, 2)
                  .map((it: any) => `${it.name} ${fmtPct(it.pct)}`)
                  .join(' · ')}
              </span>
            )}
            {botInds.length > 0 && (
              <span>
                <b style={{ color: pal.downText }}>昨日领跌：</b>
                {botInds
                  .slice(0, 2)
                  .map((it: any) => `${it.name} ${fmtPct(it.pct)}`)
                  .join(' · ')}
              </span>
            )}
          </div>
        )}
      </div>
    );
  };

  const renderCompactNewsList = (pal: ReturnType<typeof getClientCardPalette>, maxItems = 3) => {
    if (displayNews.length === 0) return null;
    return (
      <div>
        <CardSectionHeader template={template} index="03" title="昨夜精选要闻" rightMeta="严控3条 · 2行速读" />
        <div
          style={{
            backgroundColor: template === 'wechat' ? '#FFFFFF' : pal.panelBg,
            border: pal.panelBorder,
            borderRadius: pal.isEditorial ? 4 : 8,
            padding: '10px 13px',
          }}
        >
          {displayNews.slice(0, maxItems).map((n: any, i: number, arr: any[]) => {
            const tagTxt = n.tag || '资讯';
            const tone = ['利好', '偏暖'].includes(tagTxt)
              ? 'warm'
              : ['利空', '审慎'].includes(tagTxt)
                ? 'cold'
                : tagTxt === '重点'
                  ? 'key'
                  : 'neutral';
            const secShort = String(n.sector || '').split('；')[0].split('/')[0].trim();
            const rawHint = String(n.watchpoint || '').trim() || String(n.detail || '').trim();
            const shortHint = rawHint.length > 52 ? `${rawHint.slice(0, 52)}…` : rawHint;
            return (
              <CardNewsRow
                key={i}
                template={template}
                tag={secShort && secShort !== '宏观与市场综合' ? secShort : tagTxt}
                tone={tone}
                title={<HighlightedText text={n.title} />}
                hint={shortHint ? <>↳ {shortHint}</> : undefined}
                isLast={i === arr.length - 1}
              />
            );
          })}
        </div>
      </div>
    );
  };

  const renderThesisModeBody = (pal: ReturnType<typeof getClientCardPalette>) => (
    <>
      {/* 块 1：定调与路标 + 昨日印证一行灰字徽标 */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {renderCompactPriorBadge(pal)}
        {resolvedVerdict && template !== 'blackgold' && (
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderLeft: `3.5px solid ${pal.accentColor}`,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: '9px 12px',
              fontSize: 12.6,
              lineHeight: 1.55,
              color: pal.cardText,
            }}
          >
            <div style={{ fontSize: 11, fontWeight: 800, color: pal.accentColor, marginBottom: 3 }}>01 · 今日盘面定调</div>
            <HighlightedText text={resolvedVerdict} />
          </div>
        )}
        <CardDefenseLines
          template={template}
          variant={template === 'blackgold' ? 'editorial' : undefined}
          title="今日开盘观察与应对路标"
          items={defenseItems.slice(0, 2)}
          renderText={(txt) => <HighlightedText text={txt} />}
        />
      </div>

      {/* 块 2：跨市场与 A 股紧凑速览条（单行数字磁贴 + 领涨/领跌 Top2） */}
      <div>
        <CardSectionHeader template={template} index="02" title="隔夜与昨日量价速览" rightMeta="零重复硬数据" />
        {renderCompactDataStrip(pal)}
      </div>

      {/* 块 3：今日必做时间节点（有事高亮，无事自动隐藏，三套模板全覆盖） */}
      {renderActionNodesBox(pal, 4)}

      {/* 块 4：昨夜精选要闻（严控 3 条，每条 2 行） */}
      {renderCompactNewsList(pal, 3)}
    </>
  );

  const renderDetailModeBody = (pal: ReturnType<typeof getClientCardPalette>) => (
    <>
      <div>
        <CardSectionHeader template={template} title="盘前判断与开盘计划" />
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
      <MarketThread pal={pal} title="此前判断" rows={priorRows(ws?.previous_views)} />
      {renderActionNodesBox(pal, 5)}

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

    </>
  );

  const renderMorningVisualCard = () => {
    const eyebrowText = columnTitle;
    const metaRight = `${ws?.today_date || ''} · dakang`;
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
    <Dakang phase="morning" title={effectiveHeadline} day={ws?.today_date} data={ws} id="clean-morning-card" view={resolvedVerdict} reason={resolvedVars} watch={resolvedSignals} footer={resolvedFooter}>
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
                        { label: '一屏精简(黄金4块)', value: 'thesis' },
                        { label: '完整深度', value: 'detail' },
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
                  message="已按「黄金 4 块」去重排版（定调路标 · 隔夜量价 · 今日必做 · 精选 3 条要闻），适合直接发高净值客户群"
                  action={
                    <Space wrap>
                      {onSyncLocalWechat && (
                        <Button size="small" icon={<SyncOutlined />} onClick={() => onSyncLocalWechat(effectiveHeadline)}>
                          同步勾选与定调(零Token)
                        </Button>
                      )}
                      <StyleSampleActions sceneType="盘前早报" currentContent={wechatCopy} />
                      <Button
                        type="primary"
                        icon={<CopyOutlined />}
                        onClick={() => copyText(wechatCopy.replace(/^【[^】]+】/, () => '【'+effectiveHeadline+'】'), `${columnTitle}微信早报`)}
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
                <SoundOutlined /> ③ 高净值 1对1 口径（现金底仓 vs 权益主线）
              </span>
            ),
            children: (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Card
                  size="small"
                  style={{ borderLeft: '4px solid #b45309' }}
                  title="🏦 高净值 · 现金效率与稳健底仓口径（≥50万 · 逆回购 / 北交冻资 / 红利固收压舱石）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<CopyOutlined />}
                      onClick={() => copyText(dividendScript, '高净值现金底仓沟通口径')}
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
                  style={{ borderLeft: '4px solid #1677ff' }}
                  title="📈 高净值 · 权益主线与仓位纪律口径（≥50万 · 景气主线 / 宽基 / 开盘量能节奏）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<CopyOutlined />}
                      onClick={() => copyText(growthScript, '高净值权益主线沟通口径')}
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
    </Dakang>
  );
};
