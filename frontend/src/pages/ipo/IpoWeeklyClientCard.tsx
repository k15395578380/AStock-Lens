import React, { useState } from 'react';
import { Button, Space } from 'antd';
import { CopyOutlined, DownloadOutlined, PrinterOutlined } from '@ant-design/icons';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import { ClientReportCanvas } from '../../components/ClientReportCanvas';
import { CardSectionHeader } from '../../components/ClientCardPrimitives';
import { CardHeroStat } from '../../utils/complianceGuard';
import { exportCardElementToPng } from '../../utils/cardExport';

interface IpoWeeklyClientCardProps {
  ws: any;
  aiItemsIntro?: Record<string, { plain_intro?: string; watch_point?: string }>;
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
  return {
    bg: isDark ? 'rgba(16,185,129,0.20)' : '#ECFDF5',
    fg: isDark ? '#6EE7B7' : '#047857',
  };
};

export const IpoWeeklyClientCard: React.FC<IpoWeeklyClientCardProps> = ({
  ws,
  aiItemsIntro = {},
}) => {
  const [template, setTemplate] = useClientCardTemplate('ipo_radar', 'classic');
  const [exporting, setExporting] = useState(false);

  const pal = getClientCardPalette(template);
  const dk = pal.isDark;
  const counts = ws?.summary_counts || {};
  const thermo = ws?.thermometer || {};
  const timeline: any[] = ws?.week_timeline || [];
  const activeDays = timeline.filter((d) => (d.events || []).length > 0);

  const aApply = Number(counts.week_a_apply || 0);
  const kzzApply = Number(counts.week_kzz_apply || 0);
  const hkApply = Number(counts.week_hk_apply || 0);
  const aPay = Number(counts.week_a_pay || 0);

  const headline =
    counts.week_total_events > 0
      ? `${ws?.week_label || '本周'}打新日历：A股${aApply}只 · 转债${kzzApply}只 · 港股${hkApply}只`
      : `${ws?.week_label || '本周'}暂无新股与转债申购排期`;

  const heroStats: CardHeroStat[] = [
    {
      label: 'A股新股 / 缴款',
      value: `${aApply} 申购 / ${aPay} 缴款`,
      tone: aApply > 0 ? 'up' : 'neutral',
    },
    {
      label: '可转债 + 港股',
      value: `${kzzApply} 债 / ${hkApply} 港股`,
      tone: kzzApply + hkApply > 0 ? 'up' : 'neutral',
    },
    {
      label: '近30日A股破发率',
      value:
        thermo.break_rate_pct !== null && thermo.break_rate_pct !== undefined
          ? `${thermo.break_rate_pct}%（中位+${thermo.median_first_day_pct ?? '--'}%）`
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
    const el = document.getElementById('ipo-weekly-client-card');
    if (!el) return;
    const win = window.open('', '_blank', 'width=760,height=980');
    if (!win) return;
    const bg = template === 'blackgold' ? '#090C12' : '#ffffff';
    win.document.write(`
      <html>
        <head>
          <title>每周打新雷达 - ${ws?.week_label || ''}</title>
          <style>
            body { margin: 20px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; background: ${bg}; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
          </style>
        </head>
        <body>${el.outerHTML}<script>setTimeout(() => window.print(), 250);</script></body>
      </html>
    `);
    win.document.close();
  };

  const handleExport = async (copyToClipboard = false) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'ipo-weekly-client-card',
        filename: `每周打新雷达_${template}_${ws?.week_start || 'week'}.png`,
        copyToClipboard,
        cardLabel: '《每周打新雷达》对客卡',
        onFallback: handlePrint,
      });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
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
        eyebrow={dk ? 'PRIVATE WEALTH · 每周打新雷达' : '每周打新雷达 · 跨市场白盒日历'}
        wechatEyebrow="每周打新雷达 · 3秒速览卡"
        metaRight={`${ws?.week_start || ''} ~ ${ws?.week_end || ''}`}
        headline={headline}
        subtitle="A 股新股（含北交所） · 可转债 · 港股打新 · 白盒估值与资金门槛对照"
        heroStats={heroStats}
        complianceFooter={ws?.compliance_footer}
        bodyGap={template === 'wechat' ? 11 : 14}
      >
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

        <div>
          <CardSectionHeader
            template={template}
            index="02"
            title={`${ws?.week_label || '本周'} 申购与缴款时间轴`}
            rightMeta={activeDays.length > 0 ? `共 ${counts.week_total_events || 0} 项安排` : '暂未排期'}
          />
          {activeDays.length === 0 ? (
            <div
              style={{
                backgroundColor: pal.panelBg,
                border: pal.panelBorder,
                borderRadius: 10,
                padding: '16px 14px',
                textAlign: 'center',
                color: pal.mutedText,
                fontSize: 12.5,
              }}
            >
              该周暂未查询到 A 股新股、可转债或港股招股排期，如有临时新增将在盘前速递自动提醒。
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {activeDays.map((day: any) => (
                <div
                  key={day.date}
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
                      paddingBottom: 6,
                      borderBottom: `1px solid ${pal.hairline}`,
                    }}
                  >
                    <span style={{ fontWeight: 700, fontSize: 13, color: pal.sectionTitle }}>
                      {day.label}
                      {day.is_today ? ' · 今日' : ''}
                    </span>
                    <span style={{ fontSize: 11, color: pal.mutedText }}>
                      {(day.events || []).length} 项
                    </span>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {(day.events || []).map((ev: any, idx: number) => {
                      const rc = riskPillColors(ev.risk_level, dk);
                      const isPay = ev.event_type === 'pay';
                      const aiRow = aiItemsIntro[ev.code];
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
                              <b style={{ fontSize: 13, color: pal.cardText }}>
                                {ev.name}
                              </b>
                              <span style={{ fontSize: 11.5, color: pal.mutedText }}>
                                ({ev.apply_code || ev.code})
                              </span>
                            </div>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <b style={{ fontSize: 12.5, color: pal.cardText }}>{ev.price_text}</b>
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
                              估值与节点：{ev.val_label}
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
              ))}
            </div>
          )}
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
          <b style={{ color: pal.highlightTitle }}>操作纪律备忘：</b>
          ① 沪深主板/科创/创业按 T-2 日前 20 日日均市值配售，中签后须在 T+2 日 16:00 前留足资金防弃购（12 个月累计弃购 3 次暂停打新半年）；
          ② 北交所新股须在申购日全额预缴现金；③ 可转债零市值零资金信用申购，港股新股首日无涨跌幅限制。
        </div>
      </ClientReportCanvas>
    </div>
  );
};
