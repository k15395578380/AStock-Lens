import React, { useState } from 'react';
import { Alert, Button, Card, Col, Input, Row, Select, Space, Typography } from 'antd';
import { CopyOutlined, DownloadOutlined, RobotOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { A_DOWN_BAR, A_DOWN_COLOR, A_UP_BAR, A_UP_COLOR, fmtPct } from '../../api';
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
  CardVerdictPanel,
} from '../../components/ClientCardPrimitives';
import { CardHeroSpec, CardHeroStat, checkHeadlineCompliance } from '../../utils/complianceGuard';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../../utils/cardExport';

const { Text } = Typography;

interface IntradayFlashCardProps {
  instantBrief: any;
  savedSnapshots: any[];
  compareSnapTime: string;
  onChangeCompareSnapTime: (val: string) => void;
  aiBrief: any;
  aiLoading?: boolean;
  customFocus?: string;
  onChangeCustomFocus?: (val: string) => void;
  onGenerateAiBrief?: () => void;
  onChangeVerdict?: (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => void;
}

export const IntradayFlashCard: React.FC<IntradayFlashCardProps> = ({
  instantBrief,
  savedSnapshots,
  compareSnapTime,
  onChangeCompareSnapTime,
  aiBrief,
  aiLoading = false,
  customFocus = '',
  onChangeCustomFocus,
  onGenerateAiBrief,
  onChangeVerdict,
}) => {
  const [exportingImg, setExportingImg] = useState(false);
  const [template, setTemplate] = useClientCardTemplate('intraday', 'classic');
  const [viewMode, setViewMode] = useState<CardViewMode>('full');
  const [customHeadline, setCustomHeadline] = useState<string>('');

  const brief = instantBrief || {};
  const badge = brief.verdict_badge || { text: '盘中结构轮动', bg: '#d97706' };
  const brSum = brief.breadth_summary || {};
  const volSum = brief.volume_summary || {};
  const leaders = brief.leaders || {};
  const catalysts: any[] = brief.news_catalysts || [];
  const watchSignals: string[] = brief.watch_signals || brief.afternoon_watchpoints || [];

  const upRatioBar = Math.max(5, Math.min(95, Number(brSum.up_ratio_pct ?? 50)));
  const snaps: any[] = savedSnapshots || [];
  const baseSnap = snaps.find((s) => s.snap_time === compareSnapTime);
  const curSh = (brief.indices_summary || []).find((x: any) => x.name.includes('上证'))?.pct;
  const curCy = (brief.indices_summary || []).find((x: any) => x.name.includes('创业板'))?.pct;

  const backendHero: CardHeroSpec | undefined = brief?.card_hero;
  const fallbackHeroStats: CardHeroStat[] = [
    {
      label: '上证指数',
      value: fmtPct(curSh),
      tone: (curSh ?? 0) > 0 ? 'up' : (curSh ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '预计全天成交',
      value: volSum.est_full_day_yi ? `${volSum.est_full_day_yi}亿` : '--',
      tone: (volSum.vol_diff_pct ?? 0) > 0 ? 'up' : (volSum.vol_diff_pct ?? 0) < 0 ? 'down' : 'neutral',
    },
    {
      label: '涨跌家数',
      value: `${brSum.up_count ?? 0} / ${brSum.down_count ?? 0}`,
      tone: (brSum.up_count ?? 0) >= (brSum.down_count ?? 0) ? 'up' : 'down',
    },
  ];
  const templateHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    `沪指${fmtPct(curSh)}，预计全天成交${volSum.est_full_day_yi ?? '--'}亿（${volSum.label || '平量'}）`;
  const effectiveHeadline = (customHeadline.trim() || backendHero?.headline || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0 ? backendHero.hero_stats : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const copyFlashText = async (txt: string) => {
    await copyTextWithComplianceCheck(txt, '《盘中快报》文字版');
  };

  const handleExportFlashPng = async (copyToClipboard = false) => {
    if (!headlineCompliance.passed) return;
    setExportingImg(true);
    try {
      const modeSuffix = viewMode === 'cover' ? '_封面卡' : '';
      await exportCardElementToPng({
        elementId: 'intraday-flash-card',
        filename: `盘中快报_${template}${modeSuffix}_${brief.curve_date || ''}_${(brief.snapshot_time || '').replace(':', '')}.png`,
        copyToClipboard,
        cardLabel: viewMode === 'cover' ? '《盘中快报》封面速览卡' : '《盘中快报》长图',
      });
    } finally {
      setExportingImg(false);
    }
  };

  const renderFlashCardBody = () => {
    const eyebrowText = template === 'blackgold' ? 'PRIVATE WEALTH RESEARCH · 盘中快报' : '盘中快报';
    const metaRight = `${(brief.curve_date || '').slice(5)} ${brief.snapshot_time || '--'}｜${badge.text}`;
    const pal = getClientCardPalette(template);
    const dk = pal.isDark;
    const medVal = Number(brSum.median_pct ?? 0);
    const medColor = medVal > 0 ? pal.upText : medVal < 0 ? pal.downText : pal.mutedText;

    return (
      <ClientReportCanvas
        elementId="intraday-flash-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow="盘中快报 · 3秒速览卡"
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={`${(brief.curve_date || '').slice(5)} ${brief.snapshot_time || '--'} · 大盘与资金节奏速览`}
        heroStats={heroStats}
        coverVerdictLabel="01 · 盘中核心定调"
        stageVerdict={brief.stage_verdict}
        keyVariables={brief.key_variables}
        coverWatchTitle={`02 · ${brief.scenario_title || '后半程关键观察'}`}
        watchSignals={watchSignals}
        complianceFooter={brief.compliance_footer}
        bodyGap={template === 'wechat' ? 10 : 12}
      >
        {template === 'wechat' ? (
          <>
            {(brief.stage_verdict || watchSignals.length > 0) && (
              <div>
                <CardSectionHeader template={template} index="01" title="盘中核心定调与关键观察" />
                <CardVerdictPanel
                  template={template}
                  verdictLabel="盘中核心定调"
                  stageVerdict={brief.stage_verdict}
                  varsLabel="核心变量"
                  keyVariables={brief.key_variables}
                  watchLabel={brief.scenario_title || '后半程关键观察'}
                  watchSignals={watchSignals}
                />
              </div>
            )}

            <div>
              <CardSectionHeader template={template} index="02" title="核心指数与市场广度" />
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6, marginBottom: 10 }}>
                {(brief.indices_summary || []).map((idx: any) => {
                  const up = (idx.pct ?? 0) >= 0;
                  return (
                    <div
                      key={idx.name}
                      style={{
                        backgroundColor: '#ffffff',
                        borderRadius: 9,
                        padding: '8px 6px',
                        textAlign: 'center',
                        border: `1px solid ${pal.hairline}`,
                        borderTop: `3px solid ${up ? A_UP_BAR : A_DOWN_BAR}`,
                      }}
                    >
                      <div style={{ fontSize: 11.5, color: pal.subText, fontWeight: 600 }}>{idx.name.replace('指数', '')}</div>
                      <div style={{ fontSize: 14, fontWeight: 800, color: up ? A_UP_COLOR : A_DOWN_COLOR, marginTop: 2, fontVariantNumeric: 'tabular-nums' }}>
                        {fmtPct(idx.pct)}
                      </div>
                      <div style={{ fontSize: 11, color: pal.mutedText, fontVariantNumeric: 'tabular-nums' }}>{idx.price}</div>
                    </div>
                  );
                })}
              </div>

              <div style={{ backgroundColor: '#ffffff', borderRadius: 10, padding: '10px 12px', border: `1px solid ${pal.hairline}`, fontSize: 12, lineHeight: 1.65 }}>
                <div style={{ height: 6, borderRadius: 3, overflow: 'hidden', display: 'flex', backgroundColor: '#e2e8f0', marginBottom: 7 }}>
                  <div style={{ width: `${upRatioBar}%`, backgroundColor: A_UP_BAR }} />
                  <div style={{ width: `${100 - upRatioBar}%`, backgroundColor: A_DOWN_BAR }} />
                </div>
                <div style={{ fontVariantNumeric: 'tabular-nums', color: pal.subText }}>
                  涨 <b style={{ color: A_UP_COLOR }}>{brSum.up_count ?? 0}</b> / 跌 <b style={{ color: A_DOWN_COLOR }}>{brSum.down_count ?? 0}</b> 家 · 涨停{' '}
                  <b style={{ color: A_UP_COLOR }}>{brSum.limit_up_count ?? 0}</b> 家 · 预计全天 <b>{volSum.est_full_day_yi ?? '--'} 亿</b>（
                  <b style={{ color: (volSum.vol_diff_pct ?? 0) >= 0 ? A_UP_COLOR : A_DOWN_COLOR }}>{volSum.label}</b>）
                </div>
                <div style={{ marginTop: 4 }}>
                  <b style={{ color: A_UP_COLOR }}>领涨：</b>
                  {(leaders.up_sectors || [])
                    .slice(0, 3)
                    .map((s: any) => `${s.name}(${fmtPct(s.pct)})`)
                    .join('、') || '--'}
                </div>
                {(leaders.down_sectors || []).length > 0 && (
                  <div style={{ marginTop: 2 }}>
                    <b style={{ color: A_DOWN_COLOR }}>承压：</b>
                    {(leaders.down_sectors || [])
                      .slice(0, 3)
                      .map((s: any) => `${s.name}(${fmtPct(s.pct)})`)
                      .join('、')}
                  </div>
                )}
              </div>
            </div>
          </>
        ) : (
          <>
            <div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 7 }}>
                {(brief.indices_summary || []).map((idx: any) => {
                  const up = (idx.pct ?? 0) >= 0;
                  return (
                    <div
                      key={idx.name}
                      style={{
                        backgroundColor: dk ? pal.panelBg : up ? '#fff5f5' : '#f2fbf5',
                        border: dk ? pal.panelBorder : `1px solid ${up ? '#fecdd3' : '#bbf7d0'}`,
                        borderTop: `3px solid ${up ? pal.upBarFill : pal.downBarFill}`,
                        borderRadius: 9,
                        padding: '8px 6px',
                        textAlign: 'center',
                      }}
                    >
                      <div style={{ fontSize: 11.5, color: pal.subText, fontWeight: 600 }}>{idx.name.replace('指数', '')}</div>
                      <div style={{ fontSize: 14, fontWeight: 800, color: up ? pal.upText : pal.downText, marginTop: 2, fontVariantNumeric: 'tabular-nums' }}>
                        {idx.price}
                      </div>
                      <div style={{ fontSize: 11.5, fontWeight: 700, color: up ? pal.upText : pal.downText, fontVariantNumeric: 'tabular-nums' }}>
                        {fmtPct(idx.pct)}
                      </div>
                    </div>
                  );
                })}
              </div>

              <div style={{ marginTop: 10 }}>
                <div style={{ height: 7, borderRadius: 4, overflow: 'hidden', display: 'flex', backgroundColor: dk ? '#1f2937' : '#e2e8f0' }}>
                  <div style={{ width: `${upRatioBar}%`, backgroundColor: pal.upBarFill }} />
                  <div style={{ width: `${100 - upRatioBar}%`, backgroundColor: pal.downBarFill }} />
                </div>
                <div style={{ textAlign: 'center', fontSize: 12, marginTop: 6, color: pal.subText, fontVariantNumeric: 'tabular-nums' }}>
                  涨 <b style={{ color: pal.upText }}>{brSum.up_count ?? 0}</b> 家 / 跌{' '}
                  <b style={{ color: pal.downText }}>{brSum.down_count ?? 0}</b> 家 · 涨停{' '}
                  <b style={{ color: pal.upText }}>{brSum.limit_up_count ?? 0}</b> 家 · 跌停{' '}
                  <b style={{ color: pal.downText }}>{brSum.limit_down_count ?? 0}</b> 家 · 中位数{' '}
                  <b style={{ color: medColor }}>{fmtPct(brSum.median_pct)}</b>
                </div>
              </div>
            </div>

            <div style={{ backgroundColor: pal.panelBg, border: pal.panelBorder, borderRadius: 10, padding: '11px 14px', fontSize: 12.2, lineHeight: 1.65, color: pal.subText }}>
              <div style={{ fontVariantNumeric: 'tabular-nums' }}>
                <b style={{ color: pal.cardText }}>成交量能：</b>
                已成交 <b style={{ color: pal.cardText }}>{volSum.current_turnover_yi ?? '--'} 亿</b> ｜ 预计全天{' '}
                <b style={{ color: pal.cardText }}>{volSum.est_full_day_yi ?? '--'} 亿</b>（
                <span style={{ color: (volSum.vol_diff_pct ?? 0) >= 0 ? pal.upText : pal.downText, fontWeight: 700 }}>
                  {volSum.label}
                </span>
                ）
              </div>
              <div style={{ marginTop: 4 }}><b style={{ color: pal.cardText }}>资金主攻方向：</b>{brief.main_capital_focus || '--'}</div>
              <div style={{ marginTop: 4 }}><b style={{ color: pal.cardText }}>权重与题材节奏：</b>{brief.rhythm_summary || '--'}</div>
            </div>

            <div>
              <CardSectionHeader template={template} index="01" title="领涨主线" />
              <div style={{ backgroundColor: pal.panelBg, border: pal.panelBorder, borderRadius: 10, padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: 7 }}>
                {(leaders.up_sectors || []).map((s: any, idx: number, arr: any[]) => (
                  <div
                    key={s.name}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      fontSize: 12.5,
                      paddingBottom: idx < arr.length - 1 ? 6 : 0,
                      borderBottom: idx < arr.length - 1 ? `1px dashed ${pal.hairline}` : 'none',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <b style={{ color: pal.cardText }}>{s.name}</b>
                      <span style={{ color: pal.upText, fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>{fmtPct(s.pct)}</span>
                    </div>
                    <span style={{ backgroundColor: pal.pillNeutralBg, color: pal.pillNeutralText, fontSize: 11.5, padding: '2px 8px', borderRadius: 5, fontVariantNumeric: 'tabular-nums' }}>
                      领涨：{s.leader} {s.leader_pct !== null && s.leader_pct !== undefined ? fmtPct(s.leader_pct) : ''}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <CardSectionHeader template={template} index="02" title="领跌方向" />
              <div style={{ backgroundColor: pal.panelBg, border: pal.panelBorder, borderRadius: 10, padding: '10px 14px', display: 'flex', flexWrap: 'wrap', gap: 14, fontSize: 12.5 }}>
                {(leaders.down_sectors || []).map((s: any) => (
                  <span key={s.name} style={{ fontVariantNumeric: 'tabular-nums' }}>
                    <b style={{ color: pal.subText }}>{s.name}</b>{' '}
                    <span style={{ color: pal.downText, fontWeight: 800 }}>{fmtPct(s.pct)}</span>
                  </span>
                ))}
              </div>
            </div>

            <div>
              <CardSectionHeader template={template} index="03" title="核心催化消息" />
              <div style={{ backgroundColor: pal.panelBg, border: pal.panelBorder, borderRadius: 10, padding: '10px 14px', fontSize: 12.2, lineHeight: 1.6 }}>
                {catalysts.length > 0 ? (
                  catalysts.slice(0, 2).map((c: any, idx: number, arr: any[]) => (
                    <CardNewsRow
                      key={idx}
                      template={template}
                      tag={c.source || '快讯'}
                      tone="key"
                      title={c.title}
                      metaRight={c.time || undefined}
                      isLast={idx === arr.length - 1}
                    />
                  ))
                ) : (
                  <div style={{ color: pal.mutedText, wordBreak: 'break-word' }}>• {brief.fallback_note}</div>
                )}
              </div>
            </div>

            {(brief.stage_verdict || watchSignals.length > 0) && (
              <div>
                <CardSectionHeader template={template} index="04" title={`盘面阶段定调与${brief.scenario_title || '关键观察路标'}`} />
                <CardVerdictPanel
                  template={template}
                  verdictLabel="当前盘面定调"
                  stageVerdict={brief.stage_verdict}
                  varsLabel="盘中核心变量"
                  keyVariables={brief.key_variables}
                  watchLabel={brief.scenario_title || '关键观察与应对路标'}
                  watchSignals={watchSignals}
                />
              </div>
            )}
          </>
        )}
      </ClientReportCanvas>
    );
  };

  return (
    <Card size="small" bodyStyle={{ padding: '14px 18px' }}>
      <Row justify="space-between" align="middle" gutter={[10, 10]} style={{ marginBottom: 12 }}>
        <Col>
          <Space wrap>
            <ThunderboltOutlined style={{ color: '#1677ff' }} />
            <b>《盘中快报》对客汇报长卡（3 套模板切换 · 一键发微信）</b>
            {snaps.length > 0 && (
              <>
                <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>对比快照：</Text>
                <Select
                  size="small"
                  style={{ width: 118 }}
                  value={compareSnapTime}
                  onChange={onChangeCompareSnapTime}
                  options={snaps.map((s) => ({ value: s.snap_time, label: `${s.snap_time} 快照` }))}
                />
              </>
            )}
          </Space>
        </Col>
        <Col>
          <Space wrap>
            <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
            <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
            <Button size="small" icon={<CopyOutlined />} onClick={() => copyFlashText(brief.wechat_flash_text)}>
              复制文字版快报
            </Button>
            <Button size="small" type="primary" icon={<CopyOutlined />} loading={exportingImg} disabled={!headlineCompliance.passed} onClick={() => handleExportFlashPng(true)}>
              {viewMode === 'cover' ? '复制封面卡发微信' : '复制长图发微信'}
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exportingImg} disabled={!headlineCompliance.passed} onClick={() => handleExportFlashPng(false)}>
              {viewMode === 'cover' ? '下载封面 PNG' : '下载 PNG 长图'}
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

      <Row gutter={[16, 16]} align="top">
        <Col xs={24} lg={12}>{renderFlashCardBody()}</Col>

        <Col xs={24} lg={12}>
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {baseSnap && (
              <Card size="small" title={`🔄 对比 ${baseSnap.snap_time} 历史快照变化`}>
                <Row gutter={[10, 8]} style={{ fontSize: 12.5 }}>
                  <Col span={8}>
                    上证变化：
                    <b>
                      {curSh !== undefined && baseSnap.sh_pct !== undefined
                        ? `${(curSh - baseSnap.sh_pct) >= 0 ? '+' : ''}${(curSh - baseSnap.sh_pct).toFixed(2)}%`
                        : '--'}
                    </b>
                  </Col>
                  <Col span={8}>
                    创业板变化：
                    <b>
                      {curCy !== undefined && baseSnap.cy_pct !== undefined
                        ? `${(curCy - baseSnap.cy_pct) >= 0 ? '+' : ''}${(curCy - baseSnap.cy_pct).toFixed(2)}%`
                        : '--'}
                    </b>
                  </Col>
                  <Col span={8}>
                    上涨家数变化：
                    <b>
                      {(brSum.up_count ?? 0) - (baseSnap.up_count ?? 0) >= 0 ? '+' : ''}
                      {(brSum.up_count ?? 0) - (baseSnap.up_count ?? 0)} 家
                    </b>
                  </Col>
                  <Col span={8}>
                    涨停家数变化：
                    <b>
                      {(brSum.limit_up_count ?? 0) - (baseSnap.limit_up ?? 0) >= 0 ? '+' : ''}
                      {(brSum.limit_up_count ?? 0) - (baseSnap.limit_up ?? 0)} 家
                    </b>
                  </Col>
                  <Col span={16}>
                    预计全天量能变化：
                    <b>
                      {(volSum.est_full_day_yi ?? 0) - (baseSnap.est_full_day_yi ?? 0) >= 0 ? '+' : ''}
                      {((volSum.est_full_day_yi ?? 0) - (baseSnap.est_full_day_yi ?? 0)).toFixed(0)} 亿
                    </b>
                  </Col>
                </Row>
              </Card>
            )}

            <Card
              size="small"
              title="✍️ 盘中阶段定调 & 关键观察信号（实时同步左侧长卡）"
              extra={
                onGenerateAiBrief && (
                  <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={aiLoading} onClick={onGenerateAiBrief}>
                    AI 生成简评与定调
                  </Button>
                )
              }
            >
              <Space direction="vertical" size={7} style={{ width: '100%' }}>
                <Input
                  size="small"
                  placeholder="一句话定调（选填，如：早盘普跌但未出恐慌盘，午后先看宽基承接不急于抢反弹）"
                  value={customFocus}
                  onChange={(e) => onChangeCustomFocus?.(e.target.value)}
                  onPressEnter={() => onGenerateAiBrief?.()}
                />
                <Input.TextArea
                  rows={2}
                  placeholder="🎯 当前盘面定调..."
                  value={brief.stage_verdict || ''}
                  onChange={(e) => onChangeVerdict?.('stage_verdict', e.target.value)}
                  style={{ fontSize: 12 }}
                />
                <Input
                  size="small"
                  addonBefore="⚡ 核心变量"
                  value={brief.key_variables || ''}
                  onChange={(e) => onChangeVerdict?.('key_variables', e.target.value)}
                />
                <Input.TextArea
                  rows={2}
                  placeholder="👀 关键观察与应对路标（每行一条，1~3条即可）..."
                  value={watchSignals.join('\n')}
                  onChange={(e) => onChangeVerdict?.('watch_signals', e.target.value)}
                  style={{ fontSize: 12 }}
                />
              </Space>
            </Card>

            {aiBrief?.brief_text ? (
              <Alert
                type="info"
                showIcon
                message={`AI 盘中即时简评（${aiBrief.snapshot_time} · ${aiBrief.model}）`}
                description={<div style={{ whiteSpace: 'pre-wrap', fontSize: 12.5, lineHeight: 1.65 }}>{aiBrief.brief_text}</div>}
              />
            ) : (
              <Alert
                type="info"
                showIcon
                message="点击右上角「生成 AI 盘中简评」，可一键输出 200 字通俗客观盘中诊断"
                description="提示：你可以先点击「定格当前快照」存下早盘盘面，下午再打开时就能直观对比全天资金回流或冲高回落。"
              />
            )}
          </Space>
        </Col>
      </Row>
    </Card>
  );
};
