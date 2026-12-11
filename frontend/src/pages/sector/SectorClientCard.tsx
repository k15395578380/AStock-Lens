import React, { useState } from 'react';
import { Button, Card, Col, Input, Row, Segmented, Space, Tooltip, Typography } from 'antd';
import {
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  FileImageOutlined,
  RobotOutlined,
  SaveOutlined,
} from '@ant-design/icons';
import { A_DOWN_COLOR, A_DOWN_COLOR_DARK, A_UP_COLOR, A_UP_COLOR_DARK, fmtNum, fmtPct } from '../../api';
import {
  CardHeadlineEditorBar,
  CardViewMode,
  CardViewModeSegmented,
} from '../../components/ClientCardHero';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import { getClientCardPalette } from '../../components/ClientCardTheme';
import {
  CardSectionHeader,
  CardVerdictPanel,
} from '../../components/ClientCardPrimitives';
import { CardHeroSpec, CardHeroStat, checkHeadlineCompliance } from '../../utils/complianceGuard';

const { Text } = Typography;

export type CardTemplateKey = 'classic' | 'blackgold' | 'wechat';

interface SectorClientCardProps {
  data: any;
  template: CardTemplateKey;
  onChangeTemplate: (tpl: CardTemplateKey) => void;
  cardTitle: string;
  onChangeCardTitle: (v: string) => void;
  authorTag: string;
  onChangeAuthorTag: (v: string) => void;
  savingCfg: boolean;
  onSaveConfig: (nextTpl?: CardTemplateKey) => void;
  stageVerdict: string;
  keyVariables: string;
  watchSignals: string[];
  onChangeVerdictField: (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => void;
  customFocus: string;
  onChangeCustomFocus: (v: string) => void;
  insightSource?: string;
  aiLoading: boolean;
  onGenerateAi: () => void;
  exportingImg: boolean;
  onExportPng: (copyToClipboard: boolean) => void;
  onCopyWechatText: () => void;
}

const VectorTrendSvg: React.FC<{ chart: any; dark?: boolean; height?: number }> = ({
  chart,
  dark = false,
  height = 148,
}) => {
  const dates: string[] = chart?.dates || [];
  const series: any[] = chart?.series || [];
  const bench = chart?.benchmark;
  const W = 520;
  const H = height;
  const padL = 42;
  const padR = 14;
  const padT = 16;
  const padB = 22;

  const allVals: number[] = [0];
  series.forEach((s) => (s.data || []).forEach((v: any) => typeof v === 'number' && allVals.push(v)));
  if (bench?.data) bench.data.forEach((v: any) => typeof v === 'number' && allVals.push(v));

  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const span = Math.max(2, maxV - minV);
  const yMin = minV - span * 0.08;
  const yMax = maxV + span * 0.08;

  const toX = (i: number, n: number) => padL + (n <= 1 ? 0 : (i / (n - 1)) * (W - padL - padR));
  const toY = (v: number) => padT + ((yMax - v) / (yMax - yMin)) * (H - padT - padB);

  const buildPoints = (arr: number[]) =>
    arr
      .map((v, idx) => (typeof v === 'number' ? `${toX(idx, arr.length).toFixed(1)},${toY(v).toFixed(1)}` : ''))
      .filter(Boolean)
      .join(' ');

  const zeroY = toY(0);
  const gridColor = dark ? 'rgba(255,255,255,0.10)' : '#e2e8f0';
  const labelColor = dark ? '#9ca3af' : '#64748b';
  const darkPalette = ['#f87171', '#60a5fa', '#facc15'];

  return (
    <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', overflow: 'visible' }}>
      <line x1={padL} y1={padT} x2={W - padR} y2={padT} stroke={gridColor} strokeWidth="1" strokeDasharray="3,3" />
      <line x1={padL} y1={zeroY} x2={W - padR} y2={zeroY} stroke={gridColor} strokeWidth="1.2" />
      <line x1={padL} y1={H - padB} x2={W - padR} y2={H - padB} stroke={gridColor} strokeWidth="1" strokeDasharray="3,3" />
      <text x={padL - 5} y={padT + 4} textAnchor="end" fontSize="10" fill={labelColor}>
        {`${maxV >= 0 ? '+' : ''}${maxV.toFixed(1)}%`}
      </text>
      <text x={padL - 5} y={zeroY + 3} textAnchor="end" fontSize="10" fill={labelColor}>0%</text>
      <text x={padL - 5} y={H - padB + 3} textAnchor="end" fontSize="10" fill={labelColor}>
        {`${minV >= 0 ? '+' : ''}${minV.toFixed(1)}%`}
      </text>
      {dates.length > 1 && (
        <>
          <text x={padL} y={H - 5} textAnchor="start" fontSize="10" fill={labelColor}>{dates[0]}</text>
          <text x={(padL + W - padR) / 2} y={H - 5} textAnchor="middle" fontSize="10" fill={labelColor}>
            {dates[Math.floor(dates.length / 2)]}
          </text>
          <text x={W - padR} y={H - 5} textAnchor="end" fontSize="10" fill={labelColor}>{dates[dates.length - 1]}</text>
        </>
      )}
      {bench?.data?.length > 1 && (
        <polyline
          fill="none"
          stroke={dark ? '#6b7280' : '#94a3b8'}
          strokeWidth="1.5"
          strokeDasharray="4,3"
          points={buildPoints(bench.data)}
        />
      )}
      {series.map((s, idx) => (
        <polyline
          key={s.key || idx}
          fill="none"
          stroke={dark ? darkPalette[idx % darkPalette.length] : s.color}
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={buildPoints(s.data || [])}
        />
      ))}
    </svg>
  );
};

export const SectorClientCard: React.FC<SectorClientCardProps> = ({
  data,
  template,
  onChangeTemplate,
  cardTitle,
  onChangeCardTitle,
  authorTag,
  onChangeAuthorTag,
  savingCfg,
  onSaveConfig,
  stageVerdict,
  keyVariables,
  watchSignals,
  onChangeVerdictField,
  customFocus,
  onChangeCustomFocus,
  insightSource = 'rule_draft',
  aiLoading,
  onGenerateAi,
  exportingImg,
  onExportPng,
  onCopyWechatText,
}) => {
  const [showEditor, setShowEditor] = useState(false);
  const [viewMode, setViewMode] = useState<CardViewMode>('full');
  const [customHeadline, setCustomHeadline] = useState<string>('');
  const baskets: any[] = data?.baskets || [];
  const chart = data?.chart || {};
  const card = data?.client_card || {};
  const footer = data?.config?.compliance_footer || '风险提示：以上客观行情与财务统计仅供市场交流参考，不构成任何证券投资建议。';
  const benchRet = chart?.benchmark?.period_return_pct;

  const valColor = (v: number | null | undefined, isDark: boolean) => {
    if (v === null || v === undefined) return isDark ? '#9ca3af' : '#64748b';
    if (v > 0) return isDark ? A_UP_COLOR_DARK : A_UP_COLOR;
    if (v < 0) return isDark ? A_DOWN_COLOR_DARK : A_DOWN_COLOR;
    return isDark ? '#d1d5db' : '#475569';
  };

  const backendHero: CardHeroSpec | undefined = data?.card_hero || card?.card_hero;
  const sortedBaskets = [...baskets].sort((a, b) => (b.period_return_pct ?? -999) - (a.period_return_pct ?? -999));
  const leadBasket = sortedBaskets[0];
  const fallbackHeroStats: CardHeroStat[] = [
    ...(baskets.slice(0, 2).map((b: any) => ({
      label: b.name || '行业篮子',
      value: fmtPct(b.period_return_pct),
      tone: ((b.period_return_pct ?? 0) > 0 ? 'up' : (b.period_return_pct ?? 0) < 0 ? 'down' : 'neutral') as 'up' | 'down' | 'neutral',
    }))),
    {
      label: '同期沪深300',
      value: fmtPct(benchRet),
      tone: ((benchRet ?? 0) > 0 ? 'up' : (benchRet ?? 0) < 0 ? 'down' : 'neutral') as 'up' | 'down' | 'neutral',
    },
  ].slice(0, 3);
  const templateHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    card.headline ||
    (leadBasket
      ? `${leadBasket.name}${data?.period_label || '区间'}${fmtPct(leadBasket.period_return_pct)}领跑对比篮子`
      : '行业与主题客观数据对比');
  const effectiveHeadline = (customHeadline.trim() || backendHero?.headline || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0 ? backendHero.hero_stats : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const renderCardBody = () => {
    const isDark = template === 'blackgold';
    const isWechat = template === 'wechat';
    const eyebrowText = isDark ? `PRIVATE WEALTH RESEARCH · ${cardTitle}` : `${cardTitle} · 买方深度比较`;
    const metaRight = `${data?.benchmark_date || ''}｜${authorTag}`;
    const subtitleText = `统计区间：${data?.period_label || ''}｜基准沪深300：${fmtPct(benchRet)}`;

    const pal = getClientCardPalette(template);

    return (
      <ClientReportCanvas
        elementId="sector-lens-client-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow={`${cardTitle} · 3秒速览卡`}
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={subtitleText}
        heroStats={heroStats}
        coverVerdictLabel="01 · 阶段表现定调"
        stageVerdict={stageVerdict}
        keyVariables={keyVariables}
        coverWatchTitle="02 · 关键观察与应对路标"
        watchSignals={watchSignals}
        complianceFooter={footer}
        bodyGap={isWechat ? 12 : 14}
      >
        {isDark ? (
          <>
          <div>
            <CardSectionHeader
              template={template}
              index="01"
              title="区间净值走势对比"
              rightMeta={
                <span>
                  {baskets.map((b, i) => (
                    <span key={b.key} style={{ marginLeft: 10, color: ['#f87171', '#60a5fa', '#facc15'][i % 3], fontWeight: 700 }}>
                      ● {b.name} ({fmtPct(b.period_return_pct)})
                    </span>
                  ))}
                </span>
              }
            />
            <div style={{ backgroundColor: pal.panelBg, borderRadius: 10, padding: '10px 12px', border: pal.panelBorder }}>
              <VectorTrendSvg chart={chart} dark height={140} />
            </div>
          </div>

          <div>
            <CardSectionHeader template={template} index="02" title="核心估值与盈利质量对比" rightMeta="中位数锚点" />
            <div style={{ display: 'flex', gap: 10 }}>
              {baskets.map((b) => {
                const fn = b.fundamentals || {};
                return (
                  <div
                    key={b.key}
                    style={{
                      flex: 1,
                      backgroundColor: pal.panelBg,
                      border: pal.panelBorder,
                      borderTop: '3px solid #E5C77A',
                      borderRadius: 10,
                      padding: '11px 13px',
                    }}
                  >
                    <div style={{ fontSize: 13.5, fontWeight: 700, color: '#FDE68A' }}>{b.name}</div>
                    <div style={{ fontSize: 20, fontWeight: 800, color: valColor(b.period_return_pct, true), margin: '4px 0 6px', fontVariantNumeric: 'tabular-nums' }}>
                      {fmtPct(b.period_return_pct)}
                    </div>
                    <div style={{ fontSize: 11.8, color: pal.subText, lineHeight: 1.8, fontVariantNumeric: 'tabular-nums' }}>
                      <div>当日表现：<b style={{ color: valColor(b.today_avg_pct, true) }}>{fmtPct(b.today_avg_pct)}</b></div>
                      <div>估值锚点：<b>PE {fmtNum(fn.median_pe, 1, 'x')}</b> / PB {fmtNum(fn.median_pb, 2, 'x')}</div>
                      <div>净利同比：<b style={{ color: valColor(fn.median_profit_yoy, true) }}>{fmtPct(fn.median_profit_yoy, 1)}</b></div>
                      <div>预期增速：<b style={{ color: valColor(fn.median_fwd_eps_growth, true) }}>{fmtPct(fn.median_fwd_eps_growth, 1)}</b></div>
                      <div>ROE 中位：<b>{fmtNum(fn.median_roe, 1, '%')}</b></div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div>
            <CardSectionHeader template={template} index="03" title="阶段表现定调与观察路标" />
            <CardVerdictPanel
              template={template}
              verdictLabel="阶段表现定调"
              stageVerdict={stageVerdict}
              varsLabel="核心驱动与资金分歧"
              keyVariables={keyVariables}
              watchLabel="关键观察与应对路标"
              watchSignals={watchSignals}
            />
          </div>
          </>
        ) : isWechat ? (
          <>
          <div>
            <CardSectionHeader template={template} index="01" title="核心结论与观察路标" />
            <CardVerdictPanel
              template={template}
              verdictLabel="核心结论"
              stageVerdict={stageVerdict}
              varsLabel="驱动分歧"
              keyVariables={keyVariables}
              watchLabel="接下来盯什么？"
              watchSignals={watchSignals}
            />
          </div>

          <div>
            <CardSectionHeader template={template} index="02" title="篮子收益与估值对比" />
            <div style={{ display: 'flex', gap: 10 }}>
              {baskets.map((b) => {
                const fn = b.fundamentals || {};
                return (
                  <div
                    key={b.key}
                    style={{
                      flex: 1,
                      backgroundColor: '#ffffff',
                      borderRadius: 10,
                      padding: '12px',
                      border: `1px solid ${pal.hairline}`,
                      borderTop: `4px solid ${b.color}`,
                    }}
                  >
                    <div style={{ fontSize: 14, fontWeight: 800, color: pal.cardText }}>{b.name}</div>
                    <div style={{ fontSize: 22, fontWeight: 800, color: valColor(b.period_return_pct, false), margin: '4px 0', fontVariantNumeric: 'tabular-nums' }}>
                      {fmtPct(b.period_return_pct)}
                    </div>
                    <div style={{ fontSize: 11.5, color: pal.mutedText }}>{data?.period_label}累计</div>
                    <div style={{ marginTop: 8, paddingTop: 8, borderTop: `1px dashed ${pal.hairline}`, fontSize: 12, lineHeight: 1.75, fontVariantNumeric: 'tabular-nums' }}>
                      <div>PE估值：<b>{fmtNum(fn.median_pe, 1, 'x')}</b></div>
                      <div>净利增速：<b style={{ color: valColor(fn.median_profit_yoy, false) }}>{fmtPct(fn.median_profit_yoy, 1)}</b></div>
                      <div>预期增速：<b style={{ color: valColor(fn.median_fwd_eps_growth, false) }}>{fmtPct(fn.median_fwd_eps_growth, 1)}</b></div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div style={{ backgroundColor: '#ffffff', borderRadius: 10, padding: '10px 12px', border: `1px solid ${pal.hairline}` }}>
            <CardSectionHeader template={template} index="03" title="区间净值走势" />
            <VectorTrendSvg chart={chart} height={124} />
          </div>
          </>
        ) : (
          <>
          <div>
            <CardSectionHeader
              template={template}
              index="01"
              title="等权净值走势对比"
              rightMeta={
                <span>
                  {baskets.map((b) => (
                    <span key={b.key} style={{ marginLeft: 10, color: b.color, fontWeight: 700 }}>
                      ● {b.name} {fmtPct(b.period_return_pct)}
                    </span>
                  ))}
                </span>
              }
            />
            <div style={{ backgroundColor: pal.panelBg, borderRadius: 10, padding: '10px 12px', border: pal.panelBorder }}>
              <VectorTrendSvg chart={chart} height={138} />
            </div>
          </div>

          <div>
            <CardSectionHeader template={template} index="02" title="核心估值与财务指标对比" rightMeta="中位数口径" />
            <div style={{ borderRadius: 10, overflow: 'hidden', border: pal.panelBorder }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>
                <thead>
                  <tr style={{ backgroundColor: '#f1f5f9', borderBottom: '2px solid #cbd5e1' }}>
                    <th style={{ textAlign: 'left', padding: '8px 10px', color: '#334155', fontWeight: 800 }}>核心指标(中位数)</th>
                    {baskets.map((b) => (
                      <th key={b.key} style={{ textAlign: 'right', padding: '8px 10px', color: b.color, fontWeight: 800 }}>{b.name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[
                    { label: '今日平均涨跌', fn: (b: any) => fmtPct(b.today_avg_pct), c: (b: any) => valColor(b.today_avg_pct, false) },
                    { label: `${data?.period_label}累计`, fn: (b: any) => fmtPct(b.period_return_pct), c: (b: any) => valColor(b.period_return_pct, false) },
                    { label: '相对沪深300超额', fn: (b: any) => fmtPct(b.excess_vs_hs300_pct), c: (b: any) => valColor(b.excess_vs_hs300_pct, false) },
                    { label: 'PE(TTM) / 动态PE', fn: (b: any) => `${fmtNum(b.fundamentals?.median_pe, 1, 'x')} / ${fmtNum(b.fundamentals?.median_fwd_pe, 1, 'x')}` },
                    { label: '市净率 PB', fn: (b: any) => fmtNum(b.fundamentals?.median_pb, 2, 'x') },
                    { label: '最新营收 / 净利同比', fn: (b: any) => `${fmtPct(b.fundamentals?.median_rev_yoy, 1)} / ${fmtPct(b.fundamentals?.median_profit_yoy, 1)}` },
                    { label: '一致预期EPS增速', fn: (b: any) => fmtPct(b.fundamentals?.median_fwd_eps_growth, 1), c: (b: any) => valColor(b.fundamentals?.median_fwd_eps_growth, false) },
                    { label: '毛利率 / ROE', fn: (b: any) => `${fmtNum(b.fundamentals?.median_gross_margin, 1, '%')} / ${fmtNum(b.fundamentals?.median_roe, 1, '%')}` },
                    { label: '当日成交额 / 换手', fn: (b: any) => `${fmtNum(b.total_amount_yi, 1, '亿')} / ${fmtNum(b.avg_turnover, 2, '%')}` },
                  ].map((row, rIdx) => (
                    <tr key={row.label} style={{ borderBottom: `1px solid ${pal.hairline}`, backgroundColor: rIdx % 2 === 1 ? '#f8fafc' : '#ffffff' }}>
                      <td style={{ padding: '7px 10px', color: pal.subText, fontWeight: 500 }}>{row.label}</td>
                      {baskets.map((b) => (
                        <td key={b.key} style={{ padding: '7px 10px', textAlign: 'right', fontWeight: 700, color: row.c ? row.c(b) : pal.cardText }}>
                          {row.fn(b)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <CardSectionHeader template={template} index="03" title="阶段表现定调与观察路标" />
            <CardVerdictPanel
              template={template}
              verdictLabel="阶段表现定调"
              stageVerdict={stageVerdict}
              varsLabel="核心驱动与资金分歧"
              keyVariables={keyVariables}
              watchLabel="关键观察与应对路标"
              watchSignals={watchSignals}
            />
          </div>
          </>
        )}
      </ClientReportCanvas>
    );
  };

  return (
    <Card
      size="small"
      title="🖼️ 对客汇报长图工作台（3 套模板切换 · 合规自检 · 一键发微信）"
      extra={
        <Segmented
          size="small"
          value={template}
          onChange={(v) => {
            const next = v as CardTemplateKey;
            onChangeTemplate(next);
            onSaveConfig(next);
          }}
          options={[
            { label: '研报经典白', value: 'classic' },
            { label: '私行黑金版', value: 'blackgold' },
            { label: '微信速览版', value: 'wechat' },
          ]}
        />
      }
    >
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        <Row justify="space-between" align="middle" gutter={[8, 8]}>
          <Col>
            <Space.Compact size="small">
              <Input
                value={cardTitle}
                onChange={(e) => onChangeCardTitle(e.target.value)}
                style={{ width: 145 }}
                placeholder="栏目抬头"
              />
              <Input
                value={authorTag}
                onChange={(e) => onChangeAuthorTag(e.target.value)}
                style={{ width: 110 }}
                placeholder="署名"
              />
              <Tooltip title="永久保存抬头、署名与默认模板">
                <Button icon={<SaveOutlined />} loading={savingCfg} onClick={() => onSaveConfig()} />
              </Tooltip>
            </Space.Compact>
          </Col>
          <Col>
            <Space wrap size={6}>
              <CardViewModeSegmented value={viewMode} onChange={setViewMode} />
              <Button size="small" icon={<EditOutlined />} onClick={() => setShowEditor(!showEditor)}>
                {showEditor ? '收起改稿' : '手工改稿'}
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<FileImageOutlined />}
                loading={exportingImg}
                disabled={!headlineCompliance.passed}
                onClick={() => onExportPng(true)}
              >
                {viewMode === 'cover' ? '复制封面卡发微信' : '复制长图发微信'}
              </Button>
              <Button size="small" icon={<DownloadOutlined />} loading={exportingImg} disabled={!headlineCompliance.passed} onClick={() => onExportPng(false)}>
                {viewMode === 'cover' ? '下载封面PNG' : '下载PNG'}
              </Button>
              <Button size="small" icon={<CopyOutlined />} onClick={onCopyWechatText}>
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

        <div
          style={{
            display: 'flex',
            gap: 8,
            alignItems: 'center',
            backgroundColor: '#f8fafc',
            border: '1px solid #e2e8f0',
            borderRadius: 6,
            padding: '6px 8px',
          }}
        >
          <Input
            size="small"
            allowClear
            style={{ flex: 1 }}
            value={customFocus}
            onChange={(e) => onChangeCustomFocus(e.target.value)}
            onPressEnter={onGenerateAi}
            placeholder="输入核心归因线索（如：黄仁勋事件压制海外链，国产链走自主替代）后回车或点右侧归因"
          />
          <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={aiLoading} onClick={onGenerateAi}>
            {aiLoading ? '结合快讯归因中...' : insightSource === 'ai' ? 'AI 重新归因' : 'AI 事件归因'}
          </Button>
        </div>

        {showEditor && (
          <Card size="small" type="inner" style={{ background: '#f8fafc' }}>
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>🎯 阶段表现定调：</Text>
                <Input.TextArea
                  rows={2}
                  value={stageVerdict}
                  onChange={(e) => onChangeVerdictField('stage_verdict', e.target.value)}
                />
              </div>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>⚡ 核心驱动与资金分歧：</Text>
                <Input.TextArea
                  rows={2}
                  value={keyVariables}
                  onChange={(e) => onChangeVerdictField('key_variables', e.target.value)}
                />
              </div>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>👀 关键观察与应对路标（每行一条，最多3条）：</Text>
                <Input.TextArea
                  rows={3}
                  value={watchSignals.join('\n')}
                  onChange={(e) => onChangeVerdictField('watch_signals', e.target.value)}
                />
              </div>
            </Space>
          </Card>
        )}

        <div style={{ maxWidth: 750, margin: '0 auto', width: '100%' }}>{renderCardBody()}</div>
      </Space>
    </Card>
  );
};
