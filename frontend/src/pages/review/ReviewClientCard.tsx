import React, { useState } from 'react';
import { Button, Card, Col, Input, Radio, Row, Space, Tooltip } from 'antd';
import { CopyOutlined, DownloadOutlined, EditOutlined, ReloadOutlined, RobotOutlined, SaveOutlined } from '@ant-design/icons';
import { A_DOWN_BAR, A_DOWN_COLOR, A_UP_BAR, A_UP_COLOR, fmtNum, fmtPct } from '../../api';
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
  CardNewsRow,
  CardSectionHeader,
  CardSectorRankGrid,
  CardVerdictPanel,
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
  const [customHeadline, setCustomHeadline] = useState<string>('');

  const sent = data.sentiment || {};
  const breadth = data.breadth || {};
  const diffYi = data.turnover_diff_yi;
  const diffPct = data.turnover_diff_pct;
  const card = data.client_card || {};
  const catalysts: any[] = data.news_catalysts || [];
  const topInds: any[] = data.industry_top || [];
  const botInds: any[] = data.industry_bottom || [];
  const priorVerif = data.prior_verification;

  const backendHero: CardHeroSpec | undefined = data?.card_hero || card?.card_hero;
  const shIdx = (data.indices || [])[0];
  const fallbackHeroStats: CardHeroStat[] = [
    {
      label: shIdx?.name || '上证指数',
      value: fmtPct(shIdx?.pct),
      tone: (shIdx?.pct ?? 0) > 0 ? 'up' : (shIdx?.pct ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '两市成交',
      value: data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()}亿` : '--',
      tone: (diffYi ?? 0) > 0 ? 'up' : (diffYi ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '涨跌家数',
      value: `${breadth.up ?? 0} / ${breadth.down ?? 0}`,
      tone: (breadth.up ?? 0) >= (breadth.down ?? 0) ? 'up' : 'down',
    },
  ];
  const templateHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    `两市成交${data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()}亿` : '--'}，${shIdx?.name || '沪指'}${fmtPct(shIdx?.pct)}`;
  const effectiveHeadline = (customHeadline.trim() || backendHero?.headline || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0 ? backendHero.hero_stats : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const renderReviewCardBody = () => {
    const eyebrowText = template === 'blackgold' ? `PRIVATE WEALTH RESEARCH · ${cardTitle}` : cardTitle;
    const metaRight = `${data.date || ''}｜${authorTag}`;
    const pal = getClientCardPalette(template);
    const dk = pal.isDark;

    return (
      <ClientReportCanvas
        elementId="clean-review-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow={`${cardTitle} · 3秒速览卡`}
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={card.subtitle || '大盘复盘 · 量价结构 · 资金动向与后市观察'}
        heroStats={heroStats}
        coverVerdictLabel="01 · 今日收盘核心定调"
        stageVerdict={card.stage_verdict}
        keyVariables={card.key_variables}
        coverWatchTitle="02 · 次日关键观察路标"
        watchSignals={card.watch_signals || []}
        complianceFooter={card.compliance_footer}
        bodyGap={template === 'wechat' ? 10 : 14}
      >
        {template === 'wechat' ? (
          <>
            {(card.stage_verdict || (card.watch_signals || []).length > 0) && (
              <div>
                <CardSectionHeader template={template} index="01" title="今日收盘核心定调与次日观察" />
                <CardVerdictPanel
                  template={template}
                  verdictLabel="收盘核心定调"
                  stageVerdict={card.stage_verdict}
                  varsLabel="核心变量"
                  keyVariables={card.key_variables}
                  watchLabel="次日关键观察"
                  watchSignals={card.watch_signals || []}
                  renderText={(txt) => <HighlightedText text={txt} />}
                />
              </div>
            )}

            <div>
              <CardSectionHeader template={template} index="02" title="核心指数与市场温度" />
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, marginBottom: 10 }}>
                {(data.indices || []).slice(0, 3).map((idx: any) => {
                  const up = (idx.pct ?? 0) >= 0;
                  return (
                    <div
                      key={idx.symbol || idx.name}
                      style={{
                        backgroundColor: '#ffffff',
                        borderRadius: 10,
                        padding: '9px 10px',
                        border: `1px solid ${pal.hairline}`,
                        borderTop: `3px solid ${up ? A_UP_BAR : A_DOWN_BAR}`,
                      }}
                    >
                      <div style={{ fontSize: 12, fontWeight: 700, color: pal.subText }}>{idx.name}</div>
                      <div style={{ fontSize: 17, fontWeight: 800, color: up ? A_UP_COLOR : A_DOWN_COLOR, marginTop: 2, fontVariantNumeric: 'tabular-nums' }}>
                        {fmtPct(idx.pct)}
                      </div>
                      <div style={{ fontSize: 11.5, color: pal.mutedText, fontVariantNumeric: 'tabular-nums' }}>{fmtNum(idx.price, 2)}</div>
                    </div>
                  );
                })}
              </div>

              <div style={{ backgroundColor: '#ffffff', borderRadius: 10, padding: '11px 13px', border: `1px solid ${pal.hairline}`, fontSize: 12.2, lineHeight: 1.7 }}>
                <div style={{ fontVariantNumeric: 'tabular-nums' }}>
                  <b>两市成交：</b>
                  <b style={{ color: pal.cardText }}>{data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()} 亿` : '--'}</b>
                  {diffYi !== null && diffYi !== undefined && (
                    <span style={{ color: diffYi >= 0 ? A_UP_COLOR : A_DOWN_COLOR, fontWeight: 700, marginLeft: 6 }}>
                      ({diffYi >= 0 ? `放量 +${diffYi}亿` : `缩量 ${diffYi}亿`})
                    </span>
                  )}
                  {' · '}情绪 <b style={{ color: A_UP_COLOR }}>{sent.temperature ?? '--'}℃</b> · 涨 <b style={{ color: A_UP_COLOR }}>{breadth.up ?? 0}</b> / 跌{' '}
                  <b style={{ color: A_DOWN_COLOR }}>{breadth.down ?? 0}</b>（涨停 <b style={{ color: A_UP_COLOR }}>{breadth.limit_up ?? 0}</b> 家）
                </div>
                <div style={{ marginTop: 4 }}>
                  <b style={{ color: A_UP_COLOR }}>领涨：</b>
                  {topInds.slice(0, 3).map((it: any) => `${it.name}(${fmtPct(it.pct)})`).join('、') || '--'}
                </div>
                <div style={{ marginTop: 2 }}>
                  <b style={{ color: A_DOWN_COLOR }}>回调：</b>
                  {botInds.slice(0, 3).map((it: any) => `${it.name}(${fmtPct(it.pct)})`).join('、') || '--'}
                </div>
              </div>
            </div>

            {catalysts.length > 0 && (
              <div style={{ backgroundColor: '#ffffff', borderRadius: 10, padding: '12px 14px', border: `1px solid ${pal.hairline}` }}>
                <CardSectionHeader template={template} index="03" title="核心催化归因" rightMeta="全时段核实" />
                {catalysts.slice(0, 3).map((n: any, i: number, arr: any[]) => {
                  const tagTxt = n.tag || '驱动';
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
                      isLast={i === arr.length - 1}
                    />
                  );
                })}
              </div>
            )}
          </>
        ) : (
          <>
          {(card.key_points || []).length > 0 && (
            <div style={{ backgroundColor: pal.highlightBoxBg, border: pal.highlightBoxBorder, borderRadius: 10, padding: '12px 14px' }}>
              <CardSectionHeader template={template} title="今日 30 秒核心看点速读" rightMeta="重点标注" />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {card.key_points.map((kp: any, idx: number) => (
                  <div key={idx} style={{ display: 'flex', alignItems: 'flex-start', gap: 9, fontSize: 12.5, lineHeight: 1.55 }}>
                    <span
                      style={{
                        display: 'inline-block',
                        backgroundColor: dk ? '#E5C77A' : '#B45309',
                        color: dk ? '#090C12' : '#ffffff',
                        fontWeight: 800,
                        fontSize: 11,
                        padding: '2px 7px',
                        borderRadius: 5,
                        flexShrink: 0,
                        marginTop: 1,
                        fontVariantNumeric: 'tabular-nums',
                      }}
                    >
                      看点{idx + 1}·{kp.tag}
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <b style={{ color: pal.cardText }}>
                        <HighlightedText text={kp.title} dark={dk} />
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
            <div style={{ backgroundColor: pal.verifBg, border: pal.verifBorder, borderRadius: 9, padding: '10px 13px', fontSize: 12, lineHeight: 1.55 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 3 }}>
                <b style={{ color: pal.verifTitle, minWidth: 0 }}>{priorVerif.source_label || '前序盘面定调与观察回溯'}</b>
                <span style={{ fontWeight: 700, color: dk ? '#FDE68A' : priorVerif.hit_color || '#0284c7', fontSize: 11.5, flexShrink: 0, whiteSpace: 'nowrap' }}>
                  收盘状态：{priorVerif.hit_label}
                </span>
              </div>
              {priorVerif.prior_signpost && (
                <div style={{ color: pal.mutedText, fontSize: 11.5 }}>原阶段定调：{priorVerif.prior_signpost}</div>
              )}
              <div style={{ color: pal.cardText, marginTop: 2 }}>{priorVerif.actual_summary}</div>
            </div>
          )}

          <div>
            <CardSectionHeader template={template} index="01" title="大盘六大核心指数与两市量能定格" />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
              {(data.indices || []).slice(0, 6).map((idx: any) => {
                const up = (idx.pct ?? 0) >= 0;
                return (
                  <div
                    key={idx.symbol || idx.name}
                    style={{
                      backgroundColor: pal.panelBg,
                      border: pal.panelBorder,
                      borderTop: `2.5px solid ${up ? pal.upBarFill : pal.downBarFill}`,
                      borderRadius: 9,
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
                    <div style={{ fontSize: 15.5, fontWeight: 800, color: up ? pal.upText : pal.downText, marginTop: 4, fontVariantNumeric: 'tabular-nums' }}>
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
                borderRadius: 9,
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
            <CardSectorRankGrid template={template} topItems={topInds} bottomItems={botInds} />
          </div>

          <div>
            <CardSectionHeader template={template} index="03" title="赚钱效应与涨停连板阶梯" />
            <div style={{ backgroundColor: pal.panelBg, padding: '11px 14px', borderRadius: 10, border: pal.panelBorder, fontSize: 12, lineHeight: 1.65, color: pal.subText }}>
              <div style={{ marginBottom: 7, fontVariantNumeric: 'tabular-nums' }}>
                情绪温度：<b style={{ color: pal.upText }}>{sent.temperature ?? '--'}℃</b> ｜ 昨涨停今溢价：
                <b style={{ color: (breadth.prev_zt_premium_pct ?? 0) >= 0 ? pal.upText : pal.downText }}>
                  {breadth.prev_zt_premium_pct !== null && breadth.prev_zt_premium_pct !== undefined
                    ? `${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
                    : '--'}
                </b>{' '}
                ｜ 炸板 <b style={{ color: pal.cardText }}>{breadth.broken ?? 0}</b> 家 ｜ 最高 <b style={{ color: pal.cardText }}>{breadth.max_board ?? 1}</b> 板
              </div>
              {(card.ladder_summary || []).length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  {card.ladder_summary.map((tier: any, idx: number) => {
                    const streak = Number(tier.streak ?? 0);
                    const tBg =
                      streak >= 3
                        ? pal.tagWarmBg
                        : streak === 2
                          ? pal.tagKeyBg
                          : pal.pillNeutralBg;
                    const tCol =
                      streak >= 3
                        ? pal.tagWarmText
                        : streak === 2
                          ? pal.tagKeyText
                          : pal.pillNeutralText;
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
                            borderRadius: 5,
                            flexShrink: 0,
                            whiteSpace: 'nowrap',
                            marginTop: 1,
                            fontVariantNumeric: 'tabular-nums',
                          }}
                        >
                          {tier.label}({tier.total_count}家)
                        </span>
                        <span style={{ color: pal.subText, flex: 1, minWidth: 0 }}>{(tier.stocks || []).join('、')}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          <div>
            <CardSectionHeader template={template} index="04" title="今日盘面核心驱动与催化" rightMeta="全时段核实归因" />
            <div style={{ backgroundColor: pal.panelBg, padding: '12px 14px', borderRadius: 10, border: pal.panelBorder }}>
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
                      title={<HighlightedText text={n.title} dark={dk} />}
                      hint={n.reason_hint ? <>↳ 传导逻辑：{n.reason_hint}</> : undefined}
                      metaLeft={<span>影响方向：<b>{n.sector}</b></span>}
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
              renderText={(txt) => <HighlightedText text={txt} dark={dk} />}
            />
          </div>

          </>
        )}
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
                  <Button size="small" icon={<SaveOutlined />} loading={savingCardCfg} onClick={onSaveAuthorTag} />
                </Tooltip>
              )}
            </Space.Compact>
          </Space>
        </Col>
        <Col>
          <Space wrap size={6}>
            <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
            <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
            {onRefreshCatalysts && (
              <Button size="small" icon={<ReloadOutlined />} loading={refreshingCatalysts} onClick={onRefreshCatalysts}>
                重新归因盘面催化
              </Button>
            )}
            <Button size="small" icon={<EditOutlined />} onClick={() => setShowScenarioEditor(!showScenarioEditor)}>
              {showScenarioEditor ? '收起定调面板' : '定调/修改观点'}
            </Button>
            <Button size="small" type="primary" icon={<CopyOutlined />} loading={exportingImg} disabled={!headlineCompliance.passed} onClick={() => onExportPng(true)}>
              {viewMode === 'cover' ? '复制封面卡发微信' : '复制长图发微信'}
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exportingImg} disabled={!headlineCompliance.passed} onClick={() => onExportPng(false)}>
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
              <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={polishingScenarios} onClick={onGenerateScenariosAi}>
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
