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
import { fmtNum, fmtPct } from '../../api';
import {
  CardHeadlineEditorBar,
  CardViewMode,
  CardViewModeSegmented,
} from '../../components/ClientCardHero';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import {
  CLIENT_CARD_TEMPLATE_OPTIONS,
  getClientCardPalette,
} from '../../components/ClientCardTheme';
import {
  CardDefenseLines,
  CardSectionHeader,
  CardVerdictPanel,
} from '../../components/ClientCardPrimitives';
import { CardHeroSpec, CardHeroStat, checkHeadlineCompliance } from '../../utils/complianceGuard';

const { Text } = Typography;

export type CardTemplateKey = 'classic' | 'blackgold' | 'wechat';
type SectorDensityMode = 'thesis' | 'detail';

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

function deriveSectorThesis(verdict: string | undefined, fallback: string): string {
  const raw = String(verdict || '').trim();
  if (!raw) return fallback;
  const firstClause = raw.split(/[。；;\n]/)[0].trim();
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

const VectorTrendSvg: React.FC<{ chart: any; height?: number }> = ({ chart, height = 140 }) => {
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
      .map((v, idx) =>
        typeof v === 'number' ? `${toX(idx, arr.length).toFixed(1)},${toY(v).toFixed(1)}` : '',
      )
      .filter(Boolean)
      .join(' ');

  const zeroY = toY(0);
  const gridColor = '#E5E7EB';
  const labelColor = '#6B7280';

  return (
    <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', overflow: 'visible' }}>
      <line x1={padL} y1={padT} x2={W - padR} y2={padT} stroke={gridColor} strokeWidth="1" strokeDasharray="3,3" />
      <line x1={padL} y1={zeroY} x2={W - padR} y2={zeroY} stroke="#CBD5E1" strokeWidth="1.2" />
      <line x1={padL} y1={H - padB} x2={W - padR} y2={H - padB} stroke={gridColor} strokeWidth="1" strokeDasharray="3,3" />
      <text x={padL - 5} y={padT + 4} textAnchor="end" fontSize="10" fill={labelColor}>
        {`${maxV >= 0 ? '+' : ''}${maxV.toFixed(1)}%`}
      </text>
      <text x={padL - 5} y={zeroY + 3} textAnchor="end" fontSize="10" fill={labelColor}>
        0%
      </text>
      <text x={padL - 5} y={H - padB + 3} textAnchor="end" fontSize="10" fill={labelColor}>
        {`${minV >= 0 ? '+' : ''}${minV.toFixed(1)}%`}
      </text>
      {dates.length > 1 && (
        <>
          <text x={padL} y={H - 5} textAnchor="start" fontSize="10" fill={labelColor}>
            {dates[0]}
          </text>
          <text x={(padL + W - padR) / 2} y={H - 5} textAnchor="middle" fontSize="10" fill={labelColor}>
            {dates[Math.floor(dates.length / 2)]}
          </text>
          <text x={W - padR} y={H - 5} textAnchor="end" fontSize="10" fill={labelColor}>
            {dates[dates.length - 1]}
          </text>
        </>
      )}
      {bench?.data?.length > 1 && (
        <polyline
          fill="none"
          stroke="#94A3B8"
          strokeWidth="1.5"
          strokeDasharray="4,3"
          points={buildPoints(bench.data)}
        />
      )}
      {series.map((s, idx) => (
        <polyline
          key={s.key || idx}
          fill="none"
          stroke={s.color || ['#DC2626', '#1D4ED8', '#D97706'][idx % 3]}
          strokeWidth="2.3"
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
  const [densityMode, setDensityMode] = useState<SectorDensityMode>('thesis');
  const [customHeadline, setCustomHeadline] = useState<string>('');
  const baskets: any[] = data?.baskets || [];
  const chart = data?.chart || {};
  const card = data?.client_card || {};
  const footer =
    data?.config?.compliance_footer ||
    '风险提示：以上客观行情与财务统计仅供市场交流参考，不构成任何证券投资建议。';
  const benchRet = chart?.benchmark?.period_return_pct;

  const pal = getClientCardPalette(template);
  const valColor = (v: number | null | undefined) => {
    if (v === null || v === undefined) return pal.mutedText;
    if (v > 0) return pal.upText;
    if (v < 0) return pal.downText;
    return pal.subText;
  };

  const backendHero: CardHeroSpec | undefined = data?.card_hero || card?.card_hero;
  const sortedBaskets = [...baskets].sort(
    (a, b) => (b.period_return_pct ?? -999) - (a.period_return_pct ?? -999),
  );
  const leadBasket = sortedBaskets[0];
  const fallbackHeroStats: CardHeroStat[] = [
    ...baskets.slice(0, 2).map((b: any) => ({
      label: b.name || '行业篮子',
      value: fmtPct(b.period_return_pct),
      tone: ((b.period_return_pct ?? 0) > 0 ? 'up' : (b.period_return_pct ?? 0) < 0 ? 'down' : 'neutral') as
        | 'up'
        | 'down'
        | 'neutral',
    })),
    {
      label: '沪深300',
      value: fmtPct(benchRet),
      tone: ((benchRet ?? 0) > 0 ? 'up' : (benchRet ?? 0) < 0 ? 'down' : 'neutral') as
        | 'up'
        | 'down'
        | 'neutral',
    },
  ].slice(0, 3);

  const fallbackHeadline =
    backendHero?.template_headline ||
    backendHero?.headline ||
    card.headline ||
    (leadBasket
      ? `${leadBasket.name}${data?.period_label || '区间'}${fmtPct(leadBasket.period_return_pct)}领跑对比篮子`
      : '行业与主题客观数据对比');
  const templateHeadline = deriveSectorThesis(stageVerdict, fallbackHeadline);
  const effectiveHeadline = (customHeadline.trim() || templateHeadline).trim();
  const heroStats: CardHeroStat[] =
    backendHero?.hero_stats && backendHero.hero_stats.length > 0
      ? backendHero.hero_stats
      : fallbackHeroStats;
  const headlineCompliance = checkHeadlineCompliance(effectiveHeadline);

  const defenseItems: string[] =
    (watchSignals || []).filter(Boolean).length > 0
      ? watchSignals
      : stageVerdict
        ? [stageVerdict]
        : [];

  const renderBasketCards = (compact = false) => (
    <div style={{ display: 'grid', gridTemplateColumns: `repeat(${Math.max(1, baskets.length)}, minmax(0, 1fr))`, gap: 10 }}>
      {baskets.map((b) => {
        const fn = b.fundamentals || {};
        return (
          <div
            key={b.key}
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderTop: `2.5px solid ${b.color || pal.accentColor}`,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: compact ? '9px 11px' : '11px 13px',
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 800, color: pal.cardText }}>{b.name}</div>
            <div
              style={{
                fontSize: compact ? 18 : 20,
                fontWeight: 800,
                color: valColor(b.period_return_pct),
                margin: '3px 0 6px',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {fmtPct(b.period_return_pct)}
            </div>
            <div
              style={{
                fontSize: 11.6,
                color: pal.subText,
                lineHeight: 1.75,
                fontVariantNumeric: 'tabular-nums',
                borderTop: `1px solid ${pal.hairline}`,
                paddingTop: 6,
              }}
            >
              <div>
                PE(TTM)：<b style={{ color: pal.cardText }}>{fmtNum(fn.median_pe, 1, 'x')}</b>
              </div>
              <div>
                净利同比：<b style={{ color: valColor(fn.median_profit_yoy) }}>{fmtPct(fn.median_profit_yoy, 1)}</b>
              </div>
              <div>
                预期增速：<b style={{ color: valColor(fn.median_fwd_eps_growth) }}>{fmtPct(fn.median_fwd_eps_growth, 1)}</b>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );

  const renderThesisModeBody = () => {
    if (template === 'blackgold') {
      return (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1.15fr 1px 0.85fr',
            gap: 18,
            alignItems: 'start',
          }}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div>
              <CardSectionHeader template={template} index="01" title="区间净值走势" />
              <div
                style={{
                  backgroundColor: pal.panelBg,
                  borderRadius: 4,
                  padding: '8px 10px',
                  border: pal.panelBorder,
                }}
              >
                <VectorTrendSvg chart={chart} height={128} />
              </div>
            </div>
            {renderBasketCards(true)}
          </div>

          <div style={{ width: 1, height: '100%', backgroundColor: pal.hairline }} />

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <CardDefenseLines
              template={template}
              variant="editorial"
              title="关键观察与应对路标"
              items={defenseItems}
            />
            {keyVariables && (
              <div
                style={{
                  paddingTop: 10,
                  borderTop: `1px solid ${pal.hairline}`,
                  fontSize: 11.8,
                  color: pal.subText,
                  lineHeight: 1.6,
                }}
              >
                <b style={{ color: pal.accentColor }}>核心分歧：</b>
                {keyVariables}
              </div>
            )}
          </div>
        </div>
      );
    }

    if (template === 'wechat') {
      return (
        <>
          {renderBasketCards(true)}
          <div
            style={{
              backgroundColor: '#FFFFFF',
              borderRadius: 9,
              padding: '9px 11px',
              border: pal.panelBorder,
            }}
          >
            <VectorTrendSvg chart={chart} height={116} />
          </div>
          <CardDefenseLines template={template} title="接下来盯什么" items={defenseItems.slice(0, 2)} />
        </>
      );
    }

    return (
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
          <div
            style={{
              backgroundColor: pal.panelBg,
              borderRadius: 9,
              padding: '10px 12px',
              border: pal.panelBorder,
            }}
          >
            <VectorTrendSvg chart={chart} height={134} />
          </div>
        </div>

        <div>
          <CardSectionHeader template={template} index="02" title="核心估值与盈利增速对比" rightMeta="中位数锚点" />
          {renderBasketCards(false)}
        </div>

        <CardDefenseLines template={template} title="关键观察与应对路标" items={defenseItems} />
      </>
    );
  };

  const renderDetailModeBody = () => (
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
        <div
          style={{
            backgroundColor: pal.panelBg,
            borderRadius: pal.isEditorial ? 4 : 9,
            padding: '10px 12px',
            border: pal.panelBorder,
          }}
        >
          <VectorTrendSvg chart={chart} height={138} />
        </div>
      </div>

      <div>
        <CardSectionHeader template={template} index="02" title="核心估值与财务指标对比" rightMeta="中位数口径" />
        <div style={{ borderRadius: pal.isEditorial ? 4 : 9, overflow: 'hidden', border: pal.panelBorder }}>
          <table
            style={{
              width: '100%',
              borderCollapse: 'collapse',
              fontSize: 12,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <thead>
              <tr style={{ backgroundColor: pal.subtleBg, borderBottom: `1.5px solid ${pal.hairline}` }}>
                <th style={{ textAlign: 'left', padding: '8px 10px', color: pal.subText, fontWeight: 800 }}>
                  核心指标(中位数)
                </th>
                {baskets.map((b) => (
                  <th key={b.key} style={{ textAlign: 'right', padding: '8px 10px', color: b.color, fontWeight: 800 }}>
                    {b.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                { label: '今日平均涨跌', fn: (b: any) => fmtPct(b.today_avg_pct), c: (b: any) => valColor(b.today_avg_pct) },
                { label: `${data?.period_label}累计`, fn: (b: any) => fmtPct(b.period_return_pct), c: (b: any) => valColor(b.period_return_pct) },
                { label: '相对沪深300超额', fn: (b: any) => fmtPct(b.excess_vs_hs300_pct), c: (b: any) => valColor(b.excess_vs_hs300_pct) },
                { label: 'PE(TTM) / 动态PE', fn: (b: any) => `${fmtNum(b.fundamentals?.median_pe, 1, 'x')} / ${fmtNum(b.fundamentals?.median_fwd_pe, 1, 'x')}` },
                { label: '市净率 PB', fn: (b: any) => fmtNum(b.fundamentals?.median_pb, 2, 'x') },
                { label: '最新营收 / 净利同比', fn: (b: any) => `${fmtPct(b.fundamentals?.median_rev_yoy, 1)} / ${fmtPct(b.fundamentals?.median_profit_yoy, 1)}` },
                { label: '一致预期EPS增速', fn: (b: any) => fmtPct(b.fundamentals?.median_fwd_eps_growth, 1), c: (b: any) => valColor(b.fundamentals?.median_fwd_eps_growth) },
                { label: '毛利率 / ROE', fn: (b: any) => `${fmtNum(b.fundamentals?.median_gross_margin, 1, '%')} / ${fmtNum(b.fundamentals?.median_roe, 1, '%')}` },
                { label: '当日成交额 / 换手', fn: (b: any) => `${fmtNum(b.total_amount_yi, 1, '亿')} / ${fmtNum(b.avg_turnover, 2, '%')}` },
              ].map((row, rIdx) => (
                <tr
                  key={row.label}
                  style={{
                    borderBottom: `1px solid ${pal.hairline}`,
                    backgroundColor: rIdx % 2 === 1 ? pal.panelBg : '#FFFFFF',
                  }}
                >
                  <td style={{ padding: '7px 10px', color: pal.subText, fontWeight: 500 }}>{row.label}</td>
                  {baskets.map((b) => (
                    <td
                      key={b.key}
                      style={{
                        padding: '7px 10px',
                        textAlign: 'right',
                        fontWeight: 700,
                        color: row.c ? row.c(b) : pal.cardText,
                      }}
                    >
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
  );

  const renderCardBody = () => {
    const eyebrowText = cardTitle;
    const metaRight = `${data?.benchmark_date || ''} · ${authorTag}`;
    const subtitleText = `统计区间：${data?.period_label || ''} · 同期沪深300：${fmtPct(benchRet)}`;

    return (
      <ClientReportCanvas
        elementId="sector-lens-client-card"
        template={template}
        viewMode={viewMode}
        eyebrow={eyebrowText}
        wechatEyebrow={`${cardTitle} · 极速一屏`}
        metaRight={metaRight}
        headline={effectiveHeadline}
        subtitle={subtitleText}
        leadVerdict={
          template === 'blackgold' && densityMode === 'thesis' ? stageVerdict : undefined
        }
        heroStats={heroStats}
        coverVerdictLabel="01 · 阶段表现定调"
        stageVerdict={stageVerdict}
        keyVariables={keyVariables}
        coverWatchTitle="02 · 关键观察与应对路标"
        watchSignals={watchSignals}
        complianceFooter={footer}
        bodyGap={template === 'wechat' ? 11 : 14}
      >
        {densityMode === 'thesis' ? renderThesisModeBody() : renderDetailModeBody()}
      </ClientReportCanvas>
    );
  };

  return (
    <Card
      size="small"
      title="🖼️ 对客汇报长图工作台（3 套浅色模板 · 合规自检 · 一键发微信）"
      extra={
        <Segmented
          size="small"
          value={template}
          onChange={(v) => {
            const next = v as CardTemplateKey;
            onChangeTemplate(next);
            onSaveConfig(next);
          }}
          options={CLIENT_CARD_TEMPLATE_OPTIONS}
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
              <Segmented
                size="small"
                value={densityMode}
                onChange={(v) => setDensityMode(v as SectorDensityMode)}
                options={[
                  { label: '极简观点', value: 'thesis' },
                  { label: '完整明细', value: 'detail' },
                ]}
              />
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
              <Button
                size="small"
                icon={<DownloadOutlined />}
                loading={exportingImg}
                disabled={!headlineCompliance.passed}
                onClick={() => onExportPng(false)}
              >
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
          <Button
            size="small"
            type="primary"
            ghost
            icon={<RobotOutlined />}
            loading={aiLoading}
            onClick={onGenerateAi}
          >
            {aiLoading ? '结合快讯归因中...' : insightSource === 'ai' ? 'AI 重新归因' : 'AI 事件归因'}
          </Button>
        </div>

        {showEditor && (
          <Card size="small" type="inner" style={{ background: '#f8fafc' }}>
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>
                  🎯 阶段表现定调：
                </Text>
                <Input.TextArea
                  rows={2}
                  value={stageVerdict}
                  onChange={(e) => onChangeVerdictField('stage_verdict', e.target.value)}
                />
              </div>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>
                  ⚡ 核心驱动与资金分歧：
                </Text>
                <Input.TextArea
                  rows={2}
                  value={keyVariables}
                  onChange={(e) => onChangeVerdictField('key_variables', e.target.value)}
                />
              </div>
              <div>
                <Text type="secondary" style={{ fontSize: 11.5 }}>
                  👀 关键观察与应对路标（每行一条，最多3条）：
                </Text>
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
