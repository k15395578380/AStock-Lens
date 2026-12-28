import React, { useState } from 'react';
import { Button, Segmented, Space } from 'antd';
import { CopyOutlined, DownloadOutlined, PrinterOutlined } from '@ant-design/icons';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import { CardSectionHeader } from '../../components/ClientCardPrimitives';
import { CardHeroStat } from '../../utils/complianceGuard';
import { exportCardElementToPng, printCardElement } from '../../utils/cardExport';

interface IpoWeeklyClientCardProps {
  ws: any;
  aiItemsIntro?: Record<string, { plain_intro?: string; watch_point?: string }>;
  bsePlan?: any;
}

const riskPillColors = (level: string, isDark: boolean) => {
  if (level === 'high') {
    return {
      bg: isDark ? 'rgba(239,68,68,0.22)' : '#FEF2F2',
      fg: isDark ? '#FCA5A5' : '#DC2626',
    };
  }
  if (level === 'medium') {
    return {
      bg: isDark ? 'rgba(245,158,11,0.22)' : '#FFFBEB',
      fg: isDark ? '#FDE68A' : '#B45309',
    };
  }
  if (level === 'unknown') {
    return {
      bg: isDark ? 'rgba(148,163,184,0.22)' : '#F1F5F9',
      fg: isDark ? '#CBD5E1' : '#475569',
    };
  }
  return {
    bg: isDark ? 'rgba(16,185,129,0.20)' : '#ECFDF5',
    fg: isDark ? '#6EE7B7' : '#047857',
  };
};

const splitDayLabel = (label: string, rawDate: string) => {
  const parts = String(label || '').trim().split(/\s+/);
  const mmdd = parts[0] || String(rawDate || '').slice(5, 10) || '--';
  const weekday = parts[1] || '';
  return { mmdd, weekday };
};

const eventTimeWindow = (ev: any) => {
  if (ev.event_type === 'pay') return '16:00前';
  if (ev.event_type === 'listing') return '09:30开盘';
  if (ev.board === '北交所') return '09:15~15:00';
  return '09:30~15:00';
};

export const IpoWeeklyClientCard: React.FC<IpoWeeklyClientCardProps> = ({
  ws,
  aiItemsIntro = {},
  bsePlan,
}) => {
  const [template, setTemplate] = useClientCardTemplate('ipo_radar', 'classic');
  const [cardDensity, setCardDensity] = useState<'compact' | 'full'>('compact');
  const [exporting, setExporting] = useState(false);

  const pal = getClientCardPalette(template);
  const dk = pal.isDark;
  const counts = ws?.summary_counts || {};
  const thermo = ws?.thermometer || {};
  const emptyReview = ws?.empty_week_review || {};
  const simLedger = ws?.sim_ledger || {};
  const activeBsePlan = bsePlan || ws?.bse_cash_plan || {};
  const bsePlans: any[] = activeBsePlan?.plans || [];
  const clashWarnings: string[] = activeBsePlan?.clash_warnings || [];
  const timeline: any[] = ws?.week_timeline || [];
  const activeDays = timeline.filter((d) => (d.events || []).length > 0);

  const aApply = Number(counts.week_a_apply || 0);
  const kzzApply = Number(counts.week_kzz_apply || 0);
  const totalPay = Number(counts.week_a_pay || 0) + Number(counts.week_kzz_pay || 0);
  const isEmptyWeek = Number(counts.week_total_events || 0) === 0;

  const headline = isEmptyWeek
    ? `${ws?.week_label || '本周'}打新空窗 · 高净值战绩复盘与资金待命`
    : `${ws?.week_label || '本周'}高净值打新日历：A股${aApply}只 · 转债${kzzApply}只`;

  const heroStats: CardHeroStat[] = isEmptyWeek
    ? [
        {
          label: '近30日上市样本',
          value: `${thermo.sample_count ?? 0} 只（破发率 ${thermo.break_rate_pct ?? '--'}%）`,
          tone:
            thermo.break_rate_pct !== null && thermo.break_rate_pct <= 10
              ? 'up'
              : 'neutral',
        },
        {
          label: '近期单签最高盈利',
          value: simLedger.max_profit_yuan
            ? `¥${Number(simLedger.max_profit_yuan).toLocaleString()} (${simLedger.max_profit_name})`
            : '--',
          tone: 'up',
        },
        {
          label: '北交参考百股线',
          value: activeBsePlan?.benchmark_100share_cash_wan
            ? `约 ${activeBsePlan.benchmark_100share_cash_wan} 万`
            : '样本补充中',
          tone: 'neutral',
        },
      ]
    : [
        {
          label: 'A股新股 / 缴款节点',
          value: `${aApply} 申购 / ${totalPay} 缴款`,
          tone: aApply > 0 ? 'up' : 'neutral',
        },
        {
          label: '可转债信用申购',
          value: `${kzzApply} 只`,
          tone: kzzApply > 0 ? 'up' : 'neutral',
        },
        {
          label: '近30日破发率 / 中位',
          value:
            thermo.break_rate_pct !== null && thermo.break_rate_pct !== undefined
              ? `${thermo.break_rate_pct}%（+${thermo.median_first_day_pct ?? '--'}%）`
              : '样本补充中',
          tone:
            thermo.break_rate_pct !== null && thermo.break_rate_pct <= 10
              ? 'up'
              : thermo.break_rate_pct >= 25
                ? 'down'
                : 'neutral',
        },
      ];

  const handlePrint = () => {
    printCardElement('ipo-weekly-client-card', `高净值打新周报 - ${ws?.week_label || ''}`, pal.cardBg);
  };

  const handleExport = async (copyToClipboard = false) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'ipo-weekly-client-card',
        filename: `高净值打新雷达_${cardDensity}_${template}_${ws?.week_start || 'week'}.png`,
        copyToClipboard,
        cardLabel: isEmptyWeek
          ? '《高净值打新空窗复盘》对客卡'
          : cardDensity === 'compact'
            ? '《高净值打新极速一屏卡（含北交百股门槛）》'
            : '《高净值打新排雷周报卡（含北交百股门槛）》',
        onFallback: handlePrint,
      });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* 视觉模板 + 卡片密度 + 导出操作（零操作摩擦，直接复制发微信） */}
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 8,
          background: '#f0f7ff',
          border: '1px solid #bae0ff',
          borderRadius: 8,
          padding: '8px 12px',
        }}
      >
        <Space wrap size={8}>
          <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
          {!isEmptyWeek && (
            <Segmented
              size="small"
              value={cardDensity}
              onChange={(v) => setCardDensity(v as 'compact' | 'full')}
              options={[
                { label: '极速一屏周历', value: 'compact' },
                { label: '完整排雷周报', value: 'full' },
              ]}
            />
          )}
        </Space>
        <Space wrap size={6}>
          <Button
            size="small"
            type="primary"
            icon={<CopyOutlined />}
            loading={exporting}
            onClick={() => handleExport(true)}
          >
            复制长图发微信
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            loading={exporting}
            onClick={() => handleExport(false)}
          >
            下载 PNG
          </Button>
          <Button size="small" icon={<PrinterOutlined />} onClick={handlePrint}>
            打印/PDF
          </Button>
        </Space>
      </div>

      <ClientReportCanvas
        elementId="ipo-weekly-client-card"
        template={template}
        viewMode="full"
        eyebrow={isEmptyWeek ? '高净值专享 · 空窗周战绩复盘' : '高净值专享 · 每周打新与北交百股门槛'}
        wechatEyebrow={isEmptyWeek ? '高净值空窗复盘' : '高净值打新 · 北交百股线'}
        metaRight={`${ws?.week_start || ''} ~ ${ws?.week_end || ''}`}
        headline={headline}
        subtitle={
          isEmptyWeek
            ? '本周暂未排期 · 复盘近 30 日新股表现 · 提前规划高净值账户资金与权限'
            : '沪深新股 · 北交所中100股最少需冻资金测算 · 可转债 · 解冻无缝衔接逆回购'
        }
        heroStats={heroStats}
        complianceFooter={ws?.compliance_footer}
        bodyGap={cardDensity === 'compact' || template === 'wechat' ? 11 : 14}
      >
        {/* 01 近 30 日水温 */}
        <div>
          <CardSectionHeader
            template={template}
            index="01"
            title="近 30 日 A 股新股水温（实证参考）"
            rightMeta={thermo.temp_label || '客观统计'}
          />
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 14px',
              display: 'grid',
              gridTemplateColumns: 'repeat(4, 1fr)',
              gap: 8,
            }}
          >
            <div>
              <div style={{ fontSize: 11, color: pal.mutedText }}>近期上市样本</div>
              <div style={{ fontSize: 15, fontWeight: 700, color: pal.cardText }}>
                {thermo.sample_count ?? 0} 只
              </div>
            </div>
            <div>
              <div style={{ fontSize: 11, color: pal.mutedText }}>首日破发率</div>
              <div
                style={{
                  fontSize: 15,
                  fontWeight: 700,
                  color:
                    thermo.break_rate_pct !== null && thermo.break_rate_pct > 20
                      ? pal.downText
                      : pal.upText,
                }}
              >
                {thermo.break_rate_pct !== null && thermo.break_rate_pct !== undefined
                  ? `${thermo.break_rate_pct}%`
                  : '--'}
              </div>
            </div>
            <div>
              <div style={{ fontSize: 11, color: pal.mutedText }}>首日涨幅中位数</div>
              <div style={{ fontSize: 15, fontWeight: 700, color: pal.upText }}>
                {thermo.median_first_day_pct !== null && thermo.median_first_day_pct !== undefined
                  ? `${thermo.median_first_day_pct > 0 ? '+' : ''}${thermo.median_first_day_pct}%`
                  : '--'}
              </div>
            </div>
            <div>
              <div style={{ fontSize: 11, color: pal.mutedText }}>单签盈利中位数</div>
              <div style={{ fontSize: 15, fontWeight: 700, color: pal.cardText }}>
                {thermo.median_profit_yuan !== null && thermo.median_profit_yuan !== undefined
                  ? `¥${Number(thermo.median_profit_yuan).toLocaleString()}`
                  : '--'}
              </div>
            </div>
          </div>
        </div>

        {/* 02 空窗周自动切换为战绩盘点 & 账户体检；否则展示周度时间轴 */}
        {isEmptyWeek ? (
          <>
            <div>
              <CardSectionHeader
                template={template}
                index="02"
                title="近期上市新股战绩盘点（Top 3 盈利样本）"
                rightMeta="客观实证 · 非收益承诺"
              />
              <div
                style={{
                  backgroundColor: pal.panelBg,
                  border: pal.panelBorder,
                  borderRadius: 10,
                  padding: '10px 13px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                {(emptyReview.top_winners || []).length > 0 ? (
                  (emptyReview.top_winners || []).map((w: any, i: number) => (
                    <div
                      key={w.code || i}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        padding: '6px 8px',
                        borderRadius: 6,
                        backgroundColor: dk ? 'rgba(255,255,255,0.03)' : '#FFFFFF',
                        border: `1px solid ${pal.hairline}`,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span
                          style={{
                            fontSize: 10.5,
                            fontWeight: 700,
                            padding: '1px 6px',
                            borderRadius: 4,
                            backgroundColor: pal.sectionBadgeBg,
                            color: pal.sectionBadgeText,
                          }}
                        >
                          TOP {i + 1} · {w.board}
                        </span>
                        <b style={{ fontSize: 13, color: pal.cardText }}>{w.name}</b>
                        <span style={{ fontSize: 11, color: pal.mutedText }}>{w.listing_date}</span>
                      </div>
                      <div style={{ fontSize: 12.5, fontWeight: 700, color: pal.upText }}>
                        {w.first_day_pct >= 0 ? '+' : ''}
                        {w.first_day_pct}%
                        {w.profit_per_lot ? (
                          <span style={{ marginLeft: 8, color: pal.cardText }}>
                            ¥{Number(w.profit_per_lot).toLocaleString()}/签
                          </span>
                        ) : null}
                      </div>
                    </div>
                  ))
                ) : (
                  <div style={{ textAlign: 'center', color: pal.mutedText, fontSize: 12 }}>
                    近期暂无新股上市样本
                  </div>
                )}
              </div>
            </div>
          </>
        ) : (
          <div>
            <CardSectionHeader
              template={template}
              index="02"
              title={`${ws?.week_label || '本周'} 申购 · 缴款 · 上市时间轴`}
              rightMeta={`共 ${counts.week_total_events || 0} 项 · ${cardDensity === 'compact' ? '极速一屏' : '完整排雷'}`}
            />
            <div style={{ display: 'flex', flexDirection: 'column' }}>
              {activeDays.map((day: any, dayIdx: number) => {
                const { mmdd, weekday } = splitDayLabel(day.label, day.date);
                const isFirst = dayIdx === 0;
                const isLast = dayIdx === activeDays.length - 1;
                const hasPay = (day.events || []).some((e: any) => e.event_type === 'pay');
                const railColor = dk ? 'rgba(148,163,184,0.32)' : '#CBD5E1';
                const dotColor = day.is_today
                  ? pal.upText
                  : hasPay
                    ? pal.highlightTitle
                    : pal.sectionTitle;

                return (
                  <div
                    key={day.date}
                    style={{
                      display: 'flex',
                      alignItems: 'stretch',
                      gap: 8,
                    }}
                  >
                    {/* 左侧时间戳列：日期 + 星期 + 节点数 */}
                    <div
                      style={{
                        width: 64,
                        flexShrink: 0,
                        textAlign: 'right',
                        paddingTop: 6,
                        paddingBottom: isLast ? 0 : cardDensity === 'compact' ? 8 : 10,
                      }}
                    >
                      <div
                        style={{
                          fontSize: 13.5,
                          fontWeight: 800,
                          lineHeight: 1.15,
                          fontVariantNumeric: 'tabular-nums',
                          color: day.is_today ? pal.upText : pal.sectionTitle,
                        }}
                      >
                        {mmdd}
                      </div>
                      <div style={{ marginTop: 3 }}>
                        <span
                          style={{
                            display: 'inline-block',
                            fontSize: 10,
                            fontWeight: 700,
                            padding: '1px 5px',
                            borderRadius: 4,
                            backgroundColor: day.is_today ? pal.tagKeyBg : pal.sectionBadgeBg,
                            color: day.is_today ? pal.tagKeyText : pal.sectionBadgeText,
                          }}
                        >
                          {day.is_today ? `今日·${weekday}` : weekday || '交易日'}
                        </span>
                      </div>
                      <div style={{ fontSize: 10, color: pal.mutedText, marginTop: 3 }}>
                        {(day.events || []).length} 项节点
                      </div>
                    </div>

                    {/* 竖向时间戳轴线与节点圆点 */}
                    <div
                      style={{
                        width: 16,
                        flexShrink: 0,
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                      }}
                    >
                      <div
                        style={{
                          width: 2,
                          height: 11,
                          backgroundColor: isFirst ? 'transparent' : railColor,
                        }}
                      />
                      <div
                        style={{
                          width: 10,
                          height: 10,
                          borderRadius: '50%',
                          flexShrink: 0,
                          border: `2px solid ${dotColor}`,
                          backgroundColor: day.is_today || hasPay ? dotColor : pal.cardBg,
                          boxShadow: day.is_today
                            ? dk
                              ? '0 0 0 3px rgba(248,113,113,0.25)'
                              : '0 0 0 3px rgba(220,38,38,0.16)'
                            : 'none',
                        }}
                      />
                      <div
                        style={{
                          width: 2,
                          flex: 1,
                          minHeight: 16,
                          backgroundColor: isLast ? 'transparent' : railColor,
                        }}
                      />
                    </div>

                    {/* 右侧当日新股 / 转债事件卡片 */}
                    <div
                      style={{
                        flex: 1,
                        minWidth: 0,
                        paddingBottom: isLast ? 0 : cardDensity === 'compact' ? 8 : 10,
                      }}
                    >
                      <div
                        style={{
                          backgroundColor: pal.panelBg,
                          border: day.is_today ? pal.highlightBoxBorder : pal.panelBorder,
                          borderRadius: 10,
                          padding: cardDensity === 'compact' ? '7px 10px' : '9px 12px',
                        }}
                      >
                        <div style={{ display: 'flex', flexDirection: 'column', gap: cardDensity === 'compact' ? 5 : 8 }}>
                          {(day.events || []).map((ev: any, idx: number) => {
                            const rc = riskPillColors(ev.risk_level, dk);
                            const isPay = ev.event_type === 'pay';
                            const aiRow = aiItemsIntro[ev.code];
                            const timeWin = eventTimeWindow(ev);

                            if (cardDensity === 'compact') {
                              return (
                                <div
                                  key={`${ev.code}-${ev.event_type}-${idx}`}
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    flexWrap: 'wrap',
                                    gap: 6,
                                    padding: '5px 8px',
                                    borderRadius: 6,
                                    backgroundColor: isPay
                                      ? pal.highlightBoxBg
                                      : dk
                                        ? 'rgba(255,255,255,0.03)'
                                        : '#FFFFFF',
                                    border: isPay ? pal.highlightBoxBorder : `1px solid ${pal.hairline}`,
                                  }}
                                >
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap' }}>
                                    <span
                                      style={{
                                        fontSize: 10,
                                        fontWeight: 700,
                                        padding: '1px 5px',
                                        borderRadius: 4,
                                        backgroundColor: isPay ? pal.tagKeyBg : pal.sectionBadgeBg,
                                        color: isPay ? pal.tagKeyText : pal.sectionBadgeText,
                                      }}
                                    >
                                      {ev.event_label} · {ev.board}
                                    </span>
                                    <span
                                      style={{
                                        fontSize: 10,
                                        fontVariantNumeric: 'tabular-nums',
                                        color: isPay ? pal.highlightTitle : pal.mutedText,
                                        fontWeight: isPay ? 700 : 500,
                                      }}
                                    >
                                      {timeWin}
                                    </span>
                                    <b style={{ fontSize: 12.5, color: pal.cardText }}>{ev.name}</b>
                                    <span style={{ fontSize: 11, color: pal.mutedText }}>
                                      ({ev.apply_code || ev.code})
                                    </span>
                                  </div>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                                    <span style={{ fontSize: 11.5, fontWeight: 600, color: pal.cardText }}>
                                      {ev.price_text}
                                      {ev.lot_cost_yuan && ev.event_type === 'apply'
                                        ? ` · ¥${Number(ev.lot_cost_yuan).toLocaleString()}/签`
                                        : ''}
                                    </span>
                                    <span
                                      style={{
                                        fontSize: 10,
                                        fontWeight: 600,
                                        padding: '1px 5px',
                                        borderRadius: 4,
                                        backgroundColor: rc.bg,
                                        color: rc.fg,
                                      }}
                                    >
                                      {ev.risk_label}
                                    </span>
                                  </div>
                                </div>
                              );
                            }

                            return (
                              <div
                                key={`${ev.code}-${ev.event_type}-${idx}`}
                                style={{
                                  padding: '8px 10px',
                                  borderRadius: 8,
                                  backgroundColor: isPay
                                    ? pal.highlightBoxBg
                                    : dk
                                      ? 'rgba(255,255,255,0.03)'
                                      : '#FFFFFF',
                                  border: isPay ? pal.highlightBoxBorder : `1px solid ${pal.hairline}`,
                                }}
                              >
                                <div
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    flexWrap: 'wrap',
                                    gap: 6,
                                  }}
                                >
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                                    <span
                                      style={{
                                        fontSize: 10.5,
                                        fontWeight: 700,
                                        padding: '1px 6px',
                                        borderRadius: 4,
                                        backgroundColor: isPay ? pal.tagKeyBg : pal.sectionBadgeBg,
                                        color: isPay ? pal.tagKeyText : pal.sectionBadgeText,
                                      }}
                                    >
                                      {ev.event_label} · {ev.board}
                                    </span>
                                    <span
                                      style={{
                                        fontSize: 10.5,
                                        fontVariantNumeric: 'tabular-nums',
                                        color: isPay ? pal.highlightTitle : pal.mutedText,
                                        fontWeight: isPay ? 700 : 500,
                                      }}
                                    >
                                      {timeWin}
                                    </span>
                                    <b style={{ fontSize: 13, color: pal.cardText }}>{ev.name}</b>
                                    <span style={{ fontSize: 11.5, color: pal.mutedText }}>
                                      ({ev.apply_code || ev.code})
                                    </span>
                                  </div>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                                    <b style={{ fontSize: 12.5, color: pal.cardText }}>
                                      {ev.price_text}
                                      {ev.lot_cost_yuan && ev.event_type === 'apply'
                                        ? ` (单签¥${Number(ev.lot_cost_yuan).toLocaleString()})`
                                        : ''}
                                    </b>
                                    <span
                                      style={{
                                        fontSize: 10.5,
                                        fontWeight: 600,
                                        padding: '1px 6px',
                                        borderRadius: 4,
                                        backgroundColor: rc.bg,
                                        color: rc.fg,
                                      }}
                                    >
                                      {ev.risk_label}
                                    </span>
                                  </div>
                                </div>

                                {(ev.industry || ev.main_business || aiRow?.plain_intro) && (
                                  <div style={{ fontSize: 11.5, color: pal.cardText, marginTop: 4, lineHeight: 1.5 }}>
                                    {ev.industry && (
                                      <span
                                        style={{
                                          display: 'inline-block',
                                          fontSize: 10.5,
                                          fontWeight: 600,
                                          padding: '0px 5px',
                                          borderRadius: 4,
                                          marginRight: 6,
                                          backgroundColor: pal.pillNeutralBg,
                                          color: pal.pillNeutralText,
                                        }}
                                      >
                                        {ev.industry}
                                      </span>
                                    )}
                                    {aiRow?.plain_intro || ev.main_business || ''}
                                    {aiRow?.watch_point ? `（${aiRow.watch_point}）` : ''}
                                  </div>
                                )}
                                {ev.val_label && (
                                  <div style={{ fontSize: 11.5, color: pal.subText, marginTop: 3 }}>
                                    估值与盘子：{ev.val_label}
                                    {ev.scale_tag ? ` · ${ev.scale_tag}` : ''}
                                    {(ev.profile_tags || []).length > 0
                                      ? ` · ${(ev.profile_tags || []).slice(0, 3).join(' / ')}`
                                      : ''}
                                  </div>
                                )}
                                <div style={{ fontSize: 11, color: pal.mutedText, marginTop: 3 }}>
                                  门槛与规则：{ev.account_rule}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 03 直接融入卡片的「北交所中 100 股最少需冻资金与日历」 */}
        <div>
          <CardSectionHeader
            template={template}
            index="03"
            title="北交所中 100 股最少需冻资金与日历"
            rightMeta={
              activeBsePlan?.benchmark_total_frozen_yi
                ? `近期北交总冻资中位约 ${activeBsePlan.benchmark_total_frozen_yi} 亿`
                : activeBsePlan?.benchmark_100share_cash_wan
                  ? `近期百股线中位约 ${activeBsePlan.benchmark_100share_cash_wan} 万`
                  : '现金申购 · T+2解冻'
            }
          />
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 13px',
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
            }}
          >
            {clashWarnings.length > 0 && (
              <div
                style={{
                  backgroundColor: dk ? 'rgba(245,158,11,0.18)' : '#FFFBEB',
                  border: `1px solid ${dk ? 'rgba(245,158,11,0.4)' : '#FCD34D'}`,
                  borderRadius: 7,
                  padding: '7px 10px',
                  fontSize: 11.5,
                  color: dk ? '#FDE68A' : '#92400E',
                  lineHeight: 1.5,
                }}
              >
                {clashWarnings.map((cw, i) => (
                  <div key={i}>⚠️ {cw}</div>
                ))}
              </div>
            )}

            {bsePlans.length > 0 ? (
              <div style={{ display: 'flex', flexDirection: 'column' }}>
                {bsePlans.slice(0, 4).map((p: any, pIdx: number) => {
                  const visiblePlans = bsePlans.slice(0, 4);
                  const isFirst = pIdx === 0;
                  const isLast = pIdx === visiblePlans.length - 1;
                  const applyPart = splitDayLabel(p.apply_label, p.apply_date);
                  const unfreezePart = splitDayLabel(p.unfreeze_label, p.unfreeze_date);
                  const railColor = dk ? 'rgba(148,163,184,0.32)' : '#CBD5E1';
                  return (
                    <div key={p.code} style={{ display: 'flex', alignItems: 'stretch', gap: 8 }}>
                      {/* 左侧北交冻资时间戳列 */}
                      <div
                        style={{
                          width: 62,
                          flexShrink: 0,
                          textAlign: 'right',
                          paddingTop: 7,
                          paddingBottom: isLast ? 0 : 8,
                        }}
                      >
                        <div
                          style={{
                            fontSize: 12.5,
                            fontWeight: 800,
                            fontVariantNumeric: 'tabular-nums',
                            color: pal.sectionTitle,
                            lineHeight: 1.2,
                          }}
                        >
                          {applyPart.mmdd}
                        </div>
                        <div style={{ fontSize: 10, color: pal.mutedText, marginTop: 1 }}>
                          {applyPart.weekday || '申购日'} 申
                        </div>
                        <div
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            color: pal.highlightTitle,
                            marginTop: 4,
                            lineHeight: 1.2,
                          }}
                        >
                          ↓ 占{p.freeze_days}天
                        </div>
                        <div
                          style={{
                            fontSize: 11,
                            fontWeight: 700,
                            fontVariantNumeric: 'tabular-nums',
                            color: dk ? '#6EE7B7' : '#047857',
                            marginTop: 2,
                          }}
                        >
                          {unfreezePart.mmdd}解
                        </div>
                      </div>

                      {/* 竖向时间戳轴线 */}
                      <div
                        style={{
                          width: 14,
                          flexShrink: 0,
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                        }}
                      >
                        <div
                          style={{
                            width: 2,
                            height: 11,
                            backgroundColor: isFirst ? 'transparent' : railColor,
                          }}
                        />
                        <div
                          style={{
                            width: 9,
                            height: 9,
                            borderRadius: '50%',
                            flexShrink: 0,
                            border: `2px solid ${pal.highlightTitle}`,
                            backgroundColor: pal.cardBg,
                          }}
                        />
                        <div
                          style={{
                            width: 2,
                            flex: 1,
                            minHeight: 16,
                            backgroundColor: isLast ? 'transparent' : railColor,
                          }}
                        />
                      </div>

                      {/* 右侧北交百股门槛卡片 */}
                      <div style={{ flex: 1, minWidth: 0, paddingBottom: isLast ? 0 : 8 }}>
                        <div
                          style={{
                            padding: '9px 11px',
                            borderRadius: 8,
                            backgroundColor: dk ? 'rgba(255,255,255,0.03)' : '#FFFFFF',
                            border: `1px solid ${pal.hairline}`,
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              flexWrap: 'wrap',
                              gap: 6,
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                              <b style={{ fontSize: 13.5, color: pal.cardText }}>{p.name}</b>
                              <span style={{ fontSize: 11, color: pal.mutedText }}>
                                09:15~15:00 现金申购 · {p.unfreeze_label || p.unfreeze_date} 早间解冻
                              </span>
                            </div>
                            {p.est_100_profit_yuan ? (
                              <span style={{ fontSize: 11.5, fontWeight: 700, color: pal.upText }}>
                                100股参考首日盈利约 ¥{Number(p.est_100_profit_yuan).toLocaleString()}
                              </span>
                            ) : null}
                          </div>

                          {/* 核心数字：中 100 股最少需要冻结多少资金（含未定价强熔断与小盘顶格封顶分支） */}
                          <div
                            style={{
                              marginTop: 6,
                              padding: '6px 9px',
                              borderRadius: 6,
                              backgroundColor: pal.highlightBoxBg,
                              border: pal.highlightBoxBorder,
                              display: 'flex',
                              flexWrap: 'wrap',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 6,
                            }}
                          >
                            {p.threshold_mode === 'pending_price' ? (
                              <div style={{ fontSize: 12, color: pal.cardText }}>
                                <span style={{ color: pal.highlightTitle, fontWeight: 700 }}>发行价待披露：</span>
                                <b>定价后自动测算顶格上限与百股门槛</b>
                                {p.online_issue_wan_shares ? (
                                  <span style={{ fontSize: 11, color: pal.subText, marginLeft: 6 }}>
                                    （网上发行 {p.online_issue_wan_shares} 万股
                                    {p.apply_upper_wan_shares ? ` · 单户上限 ${p.apply_upper_wan_shares} 万股` : ''}）
                                  </span>
                                ) : null}
                              </div>
                            ) : p.threshold_mode === 'fractional_cap' ? (
                              <div style={{ fontSize: 12.5, color: pal.cardText }}>
                                <span style={{ color: pal.highlightTitle, fontWeight: 700 }}>小盘顶格封顶：</span>
                                <b style={{ fontSize: 14, color: pal.upText }}>
                                  单户顶格约 {p.top_cash_wan ?? '--'} 万元
                                </b>
                                <span style={{ fontSize: 11, color: pal.subText, marginLeft: 6 }}>
                                  （全员拼 100 股碎股 · 无 200 股档位）
                                </span>
                              </div>
                            ) : (
                              <div style={{ fontSize: 12.5, color: pal.cardText }}>
                                <span style={{ color: pal.highlightTitle, fontWeight: 700 }}>中 100 股最少需冻：</span>
                                <b style={{ fontSize: 14.5, color: pal.upText }}>
                                  {p.min_cash_100_wan ? `约 ${p.min_cash_100_wan} 万元` : '待定价后测算'}
                                </b>
                                {p.min_cash_100_low_wan && p.min_cash_100_high_wan ? (
                                  <span style={{ fontSize: 11, color: pal.subText, marginLeft: 5 }}>
                                    （区间 {p.min_cash_100_low_wan}~{p.min_cash_100_high_wan} 万）
                                  </span>
                                ) : null}
                              </div>
                            )}
                            <span style={{ fontSize: 10.5, color: pal.mutedText }}>{p.ref_100share_source}</span>
                          </div>

                          {p.threshold_mode === 'normal' && (p.cash_100_plus_wan || p.cash_200_wan) ? (
                            <div style={{ fontSize: 11.5, color: pal.subText, marginTop: 5 }}>
                              进阶备款参考：
                              {p.cash_100_plus_wan ? (
                                <b style={{ color: pal.cardText }}>稳100冲200股约 {p.cash_100_plus_wan} 万</b>
                              ) : null}
                              {p.cash_100_plus_wan && p.cash_200_wan ? ' ｜ ' : null}
                              {p.cash_200_wan ? (
                                <b style={{ color: pal.cardText }}>稳拿200股约 {p.cash_200_wan} 万</b>
                              ) : null}
                              {p.top_cash_wan ? `（单户顶格 ${p.top_cash_wan} 万）` : ''}
                            </div>
                          ) : p.threshold_mode === 'pending_price' && p.min_cash_formula_note ? (
                            <div style={{ fontSize: 11, color: pal.subText, marginTop: 4 }}>
                              {p.min_cash_formula_note}
                            </div>
                          ) : null}

                          <div style={{ fontSize: 11, color: pal.highlightTitle, marginTop: 4 }}>
                            💡 资金无缝衔接：{p.reverse_repo_tip}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div style={{ fontSize: 12, color: pal.subText, lineHeight: 1.6 }}>
                近期暂未查询到待申购北交所新股
                {activeBsePlan?.benchmark_100share_cash_wan
                  ? `（近期北交所中 100 股门槛中位约 ${activeBsePlan.benchmark_100share_cash_wan} 万元）`
                  : ''}
                ；闲置资金可先配置国债逆回购或短债理财待命，有新排期时将提前测算中 100 股最少需冻资金与冻资日历。
              </div>
            )}
          </div>
        </div>

        <div
          style={{
            backgroundColor: pal.highlightBoxBg,
            border: pal.highlightBoxBorder,
            borderRadius: 9,
            padding: '10px 13px',
            fontSize: 11.5,
            lineHeight: 1.6,
            color: pal.subText,
          }}
        >
          <b style={{ color: pal.highlightTitle }}>高净值账户操作纪律备忘：</b>
          ① 沪深双边市值分开计算，中签后须在 T+2 日 16:00 前留足资金防弃购（12 个月累计弃购 3 次暂停打新半年）；
          ② 北交所全额预缴现金、T+2 早间解冻，解冻当日 15:00 前可立即衔接国债逆回购，避免大额资金闲置；
          ③ 如需按您账户实际可用现金档位单独测算，随时发我金额数字即可。
        </div>
      </ClientReportCanvas>
    </div>
  );
};

interface IpoSingleStockCardProps {
  item: any;
  aiIntro?: { plain_intro?: string; watch_point?: string };
  bsePlan?: any;
  complianceFooter?: string;
  clientView?: boolean;
}

export const IpoSingleStockCard: React.FC<IpoSingleStockCardProps> = ({
  item,
  aiIntro,
  bsePlan,
  complianceFooter,
  clientView = false,
}) => {
  const [template, setTemplate] = useClientCardTemplate('ipo_single', 'classic');
  const [exporting, setExporting] = useState(false);

  if (!item) return null;

  const pal = getClientCardPalette(template);
  const dk = pal.isDark;
  const rc = riskPillColors(item.risk_level, dk);
  const elId = `ipo-single-card-${item.code}`;
  const isBse = item.board === '北交所';

  // 从 bsePlan.plans 中匹配当前北交所标的的实时档位测算
  const matchedBsePlan = isBse
    ? (bsePlan?.plans || []).find((p: any) => p.code === item.code) || null
    : null;

  const bseHeroLabel =
    matchedBsePlan?.threshold_mode === 'pending_price'
      ? '百股门槛 / 顶格资金'
      : matchedBsePlan?.threshold_mode === 'fractional_cap'
        ? '小盘顶格（全员碎股）'
        : '中100股最少需冻 / 顶格';
  const bseHeroValue =
    matchedBsePlan?.threshold_mode === 'pending_price'
      ? '发行价待披露'
      : matchedBsePlan?.threshold_mode === 'fractional_cap'
        ? `顶格约 ${matchedBsePlan?.top_cash_wan ?? item.top_cash_wan ?? '--'} 万`
        : `约${matchedBsePlan?.min_cash_100_wan ?? item.est_100share_cash_wan ?? '--'}万 / ${matchedBsePlan?.top_cash_wan ?? item.top_cash_wan ?? '--'}万`;

  const heroStats: CardHeroStat[] = [
    {
      label: '发行价 / 单签缴款',
      value: item.issue_price
        ? `¥${item.issue_price} / ¥${Number(item.lot_cost_yuan || 0).toLocaleString()}`
        : '待定价',
      tone: 'neutral',
    },
    {
      label: '发行PE vs 行业PE',
      value: `${item.issue_pe ?? '--'}x / ${item.industry_pe ?? '--'}x`,
      tone: item.val_status === 'green' ? 'up' : item.val_status === 'red' ? 'down' : 'neutral',
    },
    {
      label: isBse ? bseHeroLabel : '募资盘子',
      value: isBse ? bseHeroValue : item.scale_tag || '待披露',
      tone: isBse && matchedBsePlan?.threshold_mode !== 'pending_price' ? 'up' : 'neutral',
    },
  ];

  const handlePrint = () => {
    printCardElement(elId, `${item.name} 新股1分钟速览卡`, pal.cardBg);
  };

  const handleExport = async (copyToClipboard = false) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: elId,
        filename: `新股速览_${item.name}_${item.code}.png`,
        copyToClipboard,
        cardLabel: `《${item.name}》单股速览卡`,
        onFallback: handlePrint,
      });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {!clientView && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 8,
            background: '#f0f7ff',
            border: '1px solid #bae0ff',
            borderRadius: 8,
            padding: '8px 12px',
          }}
        >
          <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
          <Space wrap size={6}>
            <Button
              size="small"
              type="primary"
              icon={<CopyOutlined />}
              loading={exporting}
              onClick={() => handleExport(true)}
            >
              复制单股卡发微信
            </Button>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              loading={exporting}
              onClick={() => handleExport(false)}
            >
              下载 PNG
            </Button>
          </Space>
        </div>
      )}

      <ClientReportCanvas
        elementId={elId}
        template={clientView ? 'classic' : template}
        viewMode="full"
        eyebrow={clientView ? `新股核心指标速览 · ${item.board}` : `高净值 1分钟新股速览卡 · ${item.board}`}
        wechatEyebrow={`新股1分钟 · ${item.board}`}
        metaRight={`申购代码 ${item.apply_code || item.code}`}
        headline={`${item.name}（${item.code}）· ${item.industry || '制造业'}`}
        subtitle={`申购日 ${item.apply_date || '--'} · 缴款日 ${item.pay_date || '--'} · ${item.stage_label || ''}`}
        heroStats={heroStats}
        complianceFooter={complianceFooter}
        bodyGap={11}
      >
        <div
          style={{
            backgroundColor: pal.panelBg,
            border: pal.panelBorder,
            borderRadius: 10,
            padding: '10px 13px',
          }}
        >
          <div style={{ fontSize: 12, fontWeight: 700, color: pal.sectionTitle, marginBottom: 6 }}>
            一、公司是做什么的（主营业务）
          </div>
          <div style={{ fontSize: 12.5, color: pal.cardText, lineHeight: 1.6 }}>
            {aiIntro?.plain_intro || item.main_business || '主营业务信息待交易所进一步披露。'}
          </div>
          {aiIntro?.watch_point && (
            <div style={{ fontSize: 12, color: pal.highlightTitle, marginTop: 6 }}>
              核心看点：{aiIntro.watch_point}
            </div>
          )}
        </div>

        <div
          style={{
            backgroundColor: pal.panelBg,
            border: pal.panelBorder,
            borderRadius: 10,
            padding: '10px 13px',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: 6,
            }}
          >
            <span style={{ fontSize: 12, fontWeight: 700, color: pal.sectionTitle }}>
              二、白盒估值与破发排雷结论
            </span>
            <span
              style={{
                fontSize: 11,
                fontWeight: 700,
                padding: '2px 8px',
                borderRadius: 4,
                backgroundColor: rc.bg,
                color: rc.fg,
              }}
            >
              {item.risk_label}
            </span>
          </div>
          <div style={{ fontSize: 12, color: pal.cardText, lineHeight: 1.6 }}>
            <div>估值位置：{item.val_label}</div>
            {(item.risk_reasons || []).length > 0 && (
              <div style={{ marginTop: 4, color: pal.subText }}>
                重点提示：{(item.risk_reasons || []).join('；')}
              </div>
            )}
          </div>
        </div>

        {/* 北交所单股卡专属：中 100 股最少需冻资金（三档目标门槛） */}
        {isBse && matchedBsePlan && (
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 10,
              padding: '10px 13px',
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: 8,
              }}
            >
              <span style={{ fontSize: 12, fontWeight: 700, color: pal.sectionTitle }}>
                三、中 100 股最少需冻结多少资金？（冻资 {matchedBsePlan.freeze_days} 天）
              </span>
              <span style={{ fontSize: 11, color: pal.mutedText }}>
                {matchedBsePlan.apply_label} → {matchedBsePlan.unfreeze_label} 解冻
              </span>
            </div>
            {matchedBsePlan.threshold_mode === 'pending_price' ? (
              <div
                style={{
                  padding: '9px 11px',
                  borderRadius: 7,
                  backgroundColor: pal.highlightBoxBg,
                  border: pal.highlightBoxBorder,
                  fontSize: 12,
                  color: pal.cardText,
                  lineHeight: 1.6,
                }}
              >
                <b style={{ color: pal.highlightTitle }}>发行价待披露 · 暂不测算：</b>
                定价与顶格资金公布后自动测算百股门槛
                {matchedBsePlan.online_issue_wan_shares
                  ? `（网上发行 ${matchedBsePlan.online_issue_wan_shares} 万股${matchedBsePlan.apply_upper_wan_shares ? ` · 单户上限 ${matchedBsePlan.apply_upper_wan_shares} 万股` : ''}）`
                  : ''}
                。
              </div>
            ) : matchedBsePlan.threshold_mode === 'fractional_cap' ? (
              <div
                style={{
                  padding: '9px 11px',
                  borderRadius: 7,
                  backgroundColor: pal.highlightBoxBg,
                  border: pal.highlightBoxBorder,
                  fontSize: 12,
                  color: pal.cardText,
                  lineHeight: 1.6,
                }}
              >
                <b style={{ color: pal.highlightTitle }}>小盘顶格封顶 · 全员拼 100 股碎股：</b>
                单户顶格仅约 <b style={{ color: pal.upText }}>{matchedBsePlan.top_cash_wan ?? '--'} 万元</b>
                ，理论正股百股线高于顶格上限，不存在稳拿正股或 200 股档位。
              </div>
            ) : (
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(3, 1fr)',
                  gap: 8,
                }}
              >
                <div
                  style={{
                    padding: '8px 9px',
                    borderRadius: 7,
                    backgroundColor: pal.highlightBoxBg,
                    border: pal.highlightBoxBorder,
                  }}
                >
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: pal.highlightTitle }}>
                    保底中 100 股（正股线）
                  </div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: pal.upText, marginTop: 2 }}>
                    {matchedBsePlan.min_cash_100_wan ? `约 ${matchedBsePlan.min_cash_100_wan} 万` : '待测算'}
                  </div>
                  <div style={{ fontSize: 10.5, color: pal.subText, marginTop: 2 }}>
                    {matchedBsePlan.min_cash_100_low_wan && matchedBsePlan.min_cash_100_high_wan
                      ? `区间 ${matchedBsePlan.min_cash_100_low_wan}~${matchedBsePlan.min_cash_100_high_wan} 万`
                      : '随总冻资浮动'}
                  </div>
                </div>
                <div
                  style={{
                    padding: '8px 9px',
                    borderRadius: 7,
                    backgroundColor: dk ? 'rgba(255,255,255,0.04)' : '#FFFFFF',
                    border: `1px solid ${pal.hairline}`,
                  }}
                >
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: pal.sectionTitle }}>
                    稳 100 冲 200 股（碎股档）
                  </div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: pal.cardText, marginTop: 2 }}>
                    {matchedBsePlan.cash_100_plus_wan ? `约 ${matchedBsePlan.cash_100_plus_wan} 万` : '超顶格上限'}
                  </div>
                  <div style={{ fontSize: 10.5, color: pal.mutedText, marginTop: 2 }}>
                    {matchedBsePlan.cash_100_plus_wan ? '余量靠前冲刺碎股' : '以顶格为准'}
                  </div>
                </div>
                <div
                  style={{
                    padding: '8px 9px',
                    borderRadius: 7,
                    backgroundColor: dk ? 'rgba(255,255,255,0.04)' : '#FFFFFF',
                    border: `1px solid ${pal.hairline}`,
                  }}
                >
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: pal.sectionTitle }}>
                    稳拿 200 股（双正股）
                  </div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: pal.cardText, marginTop: 2 }}>
                    {matchedBsePlan.cash_200_wan ? `约 ${matchedBsePlan.cash_200_wan} 万` : '超顶格上限'}
                  </div>
                  <div style={{ fontSize: 10.5, color: pal.mutedText, marginTop: 2 }}>
                    {matchedBsePlan.top_cash_wan ? `顶格约 ${matchedBsePlan.top_cash_wan} 万` : '按实盘波动'}
                  </div>
                </div>
              </div>
            )}
            {matchedBsePlan.min_cash_formula_note && (
              <div style={{ fontSize: 11, color: pal.subText, marginTop: 7 }}>
                测算依据：{matchedBsePlan.min_cash_formula_note}
                {matchedBsePlan.est_100_profit_yuan
                  ? ` ｜ 100股参考首日盈利约 ¥${Number(matchedBsePlan.est_100_profit_yuan).toLocaleString()}`
                  : ''}
              </div>
            )}
            <div style={{ fontSize: 11, color: pal.highlightTitle, marginTop: 4 }}>
              💡 {matchedBsePlan.reverse_repo_tip}
            </div>
          </div>
        )}

        <div
          style={{
            backgroundColor: pal.highlightBoxBg,
            border: pal.highlightBoxBorder,
            borderRadius: 9,
            padding: '9px 12px',
            fontSize: 11.5,
            color: pal.subText,
            lineHeight: 1.6,
          }}
        >
          <b style={{ color: pal.highlightTitle }}>申购门槛与规则：</b>
          {item.account_rule}
        </div>
      </ClientReportCanvas>
    </div>
  );
};
