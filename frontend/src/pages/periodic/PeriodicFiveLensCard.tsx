import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Input, Modal, Segmented, Space, Tag, Tooltip, Typography, message } from 'antd';
import {
  CameraOutlined,
  CheckCircleOutlined,
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  EyeOutlined,
  FilePdfOutlined,
  PrinterOutlined,
  SaveOutlined,
  UserAddOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../../api';
import {
  ClientCardTemplateSegmented,
  getClientCardPalette,
  useClientCardTemplate,
} from '../../components/ClientCardTheme';
import { StyleSampleActions } from '../../components/StyleSampleActions';
import { copyTextWithComplianceCheck, exportCardElementToPng, validateExport } from '../../utils/cardExport';
import {
  AnnualMatrixHeatmap,
  AnnualQuartersStrip,
  AttributionWaterfallBar,
  CrossAssetBarChart,
  ForecastTimelineStrip,
  IndexKpiStrip,
  IndustryDivergingBars,
  MacroCompassVisual,
  NormalizedCurveSvg,
  SentimentGaugeSvg,
  TransmissionGrid,
  WeeklyRhythmStrip,
} from './PeriodicReportVisuals';
import { buildPeriodicPdfHtml } from './periodicPdfBuilder';
import { HighlightedText } from '../review/HighlightedText';

const { Text } = Typography;
const { TextArea } = Input;

interface PeriodicFiveLensCardProps {
  data: any;
  onReportUpdated: (nextReport: any) => void;
}

type CardLayoutMode = 'brief' | 'poster' | 'compact';

const formatPeriodicTitle = (cardTitle?: string, metaLabel?: string): string => {
  const base = String(cardTitle || '').trim();
  const sub = String(metaLabel || '').trim();
  if (!base) return sub || '周期战略研报';
  if (!sub) return base;
  if (base === sub || sub.includes(base)) return sub;
  if (base.endsWith('战略研报') && sub.endsWith('战略研报')) return sub;
  return `${base} · ${sub}`;
};

export const PeriodicFiveLensCard: React.FC<PeriodicFiveLensCardProps> = ({ data, onReportUpdated }) => {
  const [template, setTemplate] = useClientCardTemplate('periodic_report', 'classic');
  const [layoutMode, setLayoutMode] = useState<CardLayoutMode>('brief');
  const palette = getClientCardPalette(template);
  const isDark = palette.isDark;

  const granularity: string = data?.granularity || 'weekly';
  const report = data?.report || {};
  const meta = data?.meta || {};
  const cfg = data?.config || {};
  const bounds = data?.bounds || {};

  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [pdfDownloading, setPdfDownloading] = useState(false);
  const [pdfPreviewOpen, setPdfPreviewOpen] = useState(false);
  const [vipClientName, setVipClientName] = useState('');
  const [vipCodesInput, setVipCodesInput] = useState('');
  const [vipHoldings, setVipHoldings] = useState<any[]>([]);
  const [vipLoading, setVipLoading] = useState(false);
  const [draft, setDraft] = useState<any>({});
  const iframeRef = useRef<HTMLIFrameElement | null>(null);

  useEffect(() => {
    setDraft(
      JSON.parse(
        JSON.stringify({
          executive_summary: report.executive_summary || '',
          review: report.review || {},
          macro_transmission: report.macro_transmission || {},
          outlook: report.outlook || {},
          advice: report.advice || {},
        }),
      ),
    );
    setEditing(false);
  }, [report.updated_at, data?.granularity, data?.period_key_date, data?.period_end]);

  const view = editing ? draft : report;
  const rev = view.review || {};
  const mac = view.macro_transmission || {};
  const out = view.outlook || {};
  const adv = view.advice || {};
  const priorVerif = rev.prior_verification || {};

  const isBrief = layoutMode === 'brief' && !editing;
  const isFullPoster = layoutMode === 'poster' && !editing;
  const vipSuffix = vipClientName.trim() ? `_敬呈${vipClientName.trim()}` : '';
  const pdfFilename = `${meta.label || '周期战略研报'}${vipSuffix}_完整版_${data?.period_key_date || data?.period_end || 'latest'}.pdf`;

  const pdfHtml = useMemo(
    () => buildPeriodicPdfHtml(data, view, template, { clientName: vipClientName, holdings: vipHoldings }),
    [data, view, template, vipClientName, vipHoldings],
  );

  const handleGenerateVipPage = async () => {
    const raw = vipCodesInput.trim();
    if (!raw) {
      message.warning('请先输入 VIP 客户持仓代码或名称（多个用空格或逗号分隔）');
      return;
    }
    setVipLoading(true);
    try {
      const res = await apiFetch('/api/stock-research/analyze', {
        method: 'POST',
        body: JSON.stringify({ raw_text: raw, force: false }),
      });
      const items = Array.isArray(res?.items) ? res.items : [];
      if (items.length === 0) {
        message.warning('未能识别到有效标的，请检查代码或名称');
        return;
      }
      setVipHoldings(items);
      message.success(`已为${vipClientName.trim() || 'VIP 客户'}生成专属第 5 页（${items.length} 只持仓体检）`);
    } catch (e: any) {
      message.error(e.message || '持仓体检生成失败');
    } finally {
      setVipLoading(false);
    }
  };

  const handleSaveEdit = async () => {
    setSaving(true);
    try {
      const res = await apiFetch('/api/periodic-reports/five-lenses', {
        method: 'PUT',
        body: JSON.stringify({
          granularity,
          period_start: data?.period_start,
          period_end: data?.period_end,
          period_key_date: data?.period_key_date || data?.period_end,
          ...draft,
        }),
      });
      onReportUpdated({
        ...report,
        ...draft,
        wechat_copy: res.wechat_copy || report.wechat_copy,
        compliance: res.compliance || report.compliance,
        style_audit: res.style_audit || report.style_audit,
        source_mode: 'custom',
        updated_at: new Date().toLocaleString(),
      });
      setEditing(false);
      message.success('周期战略研报修订已保存并同步更新微信版与 PDF');
    } catch (e: any) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleExportPng = async (copyToClipboard: boolean) => {
    if (editing) {
      message.warning('请先保存当前编辑状态，再导出高清对客长图');
      return;
    }
    setExporting(true);
    try {
      await exportCardElementToPng({
        facts: data,
        elementId: 'periodic-narrative-export-card',
        filename: `${meta.label || '周期战略研报'}_${layoutMode === 'brief' ? '一页通简报' : '全景画报'}_${data?.period_key_date || data?.period_end || 'latest'}.png`,
        copyToClipboard,
        cardLabel: `${meta.label || '周期战略研报'}${layoutMode === 'brief' ? '一页通简报' : '全景画报'}`,
        fixedWidth: 750,
        scale: 2,
      });
    } finally {
      setExporting(false);
    }
  };

  /** 通道 A：浏览器原生矢量 PDF 导出（零依赖，通过隐藏/预览 iframe 打印为 PDF） */
  const validatePdf = () => {
    const doc = new DOMParser().parseFromString(pdfHtml, 'text/html');
    return validateExport(doc.body.textContent || '', data);
  };

  const previewPdf = async () => {
    if (await validatePdf()) setPdfPreviewOpen(true);
  };

  const handleBrowserNativePdf = async () => {
    if (!(await validatePdf())) return;
    const win = iframeRef.current?.contentWindow;
    if (win) {
      win.focus();
      win.print();
      return;
    }
    const printWin = window.open('', '_blank', 'width=900,height=1000');
    if (!printWin) {
      message.warning('浏览器拦截了弹窗，请点击「预览完整 PDF」后在预览窗中导出');
      setPdfPreviewOpen(true);
      return;
    }
    printWin.document.open();
    printWin.document.write(pdfHtml);
    printWin.document.close();
    setTimeout(() => {
      printWin.focus();
      printWin.print();
    }, 350);
  };

  /** 通道 B：后端本机 Chrome Headless 静默一键下载 .pdf（若不可用自动回落通道 A） */
  const handleSilentDownloadPdf = async () => {
    if (editing) {
      message.warning('请先保存当前编辑状态，再导出完整版 PDF');
      return;
    }
    setPdfDownloading(true);
    try {
      const resp = await fetch('/api/periodic-reports/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ html: pdfHtml, filename: pdfFilename, granularity, period_key_date: data.period_key_date }),
      });
      if (!resp.ok) {
        let errDetail = 'PDF 静默导出暂不可用';
        try {
          const j = await resp.json();
          errDetail = j.detail || errDetail;
        } catch {
          // ignore
        }
        if (resp.status === 503) {
          message.info(`${errDetail}，已为您打开原生矢量 PDF 预览`);
          await previewPdf();
          return;
        }
        throw new Error(errDetail);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = pdfFilename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      message.success(`完整版机构研报 PDF 已静默下载：${pdfFilename}`);
    } catch (e: any) {
      message.error(e.message || 'PDF 下载失败');
    } finally {
      setPdfDownloading(false);
    }
  };

  const sourceBadge =
    report.source_mode === 'ai'
      ? { color: 'blue', text: `AI 深度研报 · ${report.model || 'LLM'}` }
      : report.source_mode === 'custom'
        ? { color: 'purple', text: '投顾精修定稿' }
        : { color: 'default', text: 'DuckDB 宏观基线（点击上方 AI 深化叙事）' };

  const complianceHits: string[] = report.compliance?.hits || [];
  const styleAuditHits: string[] = report.style_audit?.hits || [];
  const styleAuditPassed = report.style_audit?.passed !== false && styleAuditHits.length === 0;
  const groundingPassed = report.grounding?.passed !== false;

  const isEditorial = palette.isEditorial;
  const heroAccent = palette.accentColor;
  const sectionAccent = palette.sectionTitle;

  const patchSection = (sec: string, field: string, val: any) => {
    setDraft((prev: any) => ({
      ...prev,
      [sec]: { ...(prev[sec] || {}), [field]: val },
    }));
  };

  const renderSectionHeader = (num: string, title: string, tag?: string) => (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        marginBottom: 8,
        paddingBottom: 6,
        borderBottom: isEditorial ? '1px solid #E7E2D8' : `1px solid ${palette.hairline}`,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
        {isEditorial ? (
          <span
            style={{
              fontFamily: palette.serifFont,
              fontSize: 15,
              fontWeight: 900,
              color: heroAccent,
              letterSpacing: 0.5,
              lineHeight: 1,
            }}
          >
            {num}
          </span>
        ) : (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 22,
              height: 22,
              borderRadius: 5,
              background: palette.sectionBadgeBg,
              color: palette.sectionBadgeText,
              fontSize: 11.5,
              fontWeight: 800,
            }}
          >
            {num}
          </span>
        )}
        <span
          style={{
            fontSize: 14.5,
            fontWeight: 800,
            color: sectionAccent,
            letterSpacing: 0.3,
            fontFamily: isEditorial ? palette.serifFont : palette.sansFont,
          }}
        >
          {title}
        </span>
      </div>
      {tag && <span style={{ fontSize: 10.5, fontWeight: 600, color: palette.mutedText }}>{tag}</span>}
    </div>
  );

  return (
    <>
      <Card
        size="small"
        styles={{ header: { padding: '8px 12px' }, title: { whiteSpace: 'normal' } }}
        title={
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, whiteSpace: 'normal' }}>
            <Space size={6} wrap>
              <span>对客双轨发布台（一页通简报 PNG + 完整研报 PDF）</span>
              <Tag color={sourceBadge.color} style={{ margin: 0 }}>{sourceBadge.text}</Tag>
              {groundingPassed && (
                <Tooltip title="fact_guard 数字核验通过">
                  <Tag icon={<CheckCircleOutlined />} color="success" style={{ margin: 0 }}>数字核验</Tag>
                </Tooltip>
              )}
              {styleAuditPassed ? (
                <Tooltip title="已通过去AI腔校验：无“若…则…”机械套话或模板化分桶">
                  <Tag icon={<CheckCircleOutlined />} color="cyan" style={{ margin: 0 }}>去AI腔通过</Tag>
                </Tooltip>
              ) : (
                <Tag color="orange" style={{ margin: 0 }}>AI套话提示 ({styleAuditHits.length})</Tag>
              )}
            </Space>
            <Space size={6} wrap>
              <Segmented
                size="small"
                value={layoutMode}
                onChange={(v) => setLayoutMode(v as CardLayoutMode)}
                options={[
                  { label: '一页通简报', value: 'brief' },
                  { label: '全景画报', value: 'poster' },
                  { label: '精简文字', value: 'compact' },
                ]}
              />
              <ClientCardTemplateSegmented value={template} onChange={setTemplate} />
              {!editing ? (
                <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(true)}>精修定稿</Button>
              ) : (
                <Space size={4}>
                  <Button size="small" onClick={() => setEditing(false)}>取消</Button>
                  <Button size="small" type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSaveEdit}>保存定稿</Button>
                </Space>
              )}
            </Space>
          </div>
        }
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            marginBottom: 12,
            paddingBottom: 10,
            borderBottom: '1px solid #F1F5F9',
          }}
        >
          <Space size={6} wrap>
            <Button
              size="small"
              type="primary"
              ghost
              icon={<CopyOutlined />}
              onClick={() => copyTextWithComplianceCheck(report.wechat_copy || '', `${meta.label || '周期研报'}微信版`, data)}
            >
              复制微信文字
            </Button>
            <Button size="small" icon={<CameraOutlined />} loading={exporting} onClick={() => handleExportPng(true)}>
              复制一页通长图
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exporting} onClick={() => handleExportPng(false)}>
              下载 PNG
            </Button>
            <Button size="small" icon={<EyeOutlined />} onClick={previewPdf}>
              预览完整 PDF
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<FilePdfOutlined />}
              loading={pdfDownloading}
              onClick={handleSilentDownloadPdf}
            >
              下载完整 PDF
            </Button>
          </Space>
          <StyleSampleActions sceneType={`${meta.short_label || '周期'}展望`} currentContent={report.wechat_copy || ''} />
        </div>

        {complianceHits.length > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 10, fontSize: 12 }}
            message={`合规敏感词提示：检测到「${complianceHits.join('、')}」，建议点击「精修定稿」替换为中性客观表述。`}
          />
        )}

        {styleAuditHits.length > 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 10, fontSize: 12 }}
            message={`去AI腔提示：检测到模板化句式（${styleAuditHits.join('、')}），建议直接用大白话写清操作思路。`}
          />
        )}

        {/* 可导出 750px 投研一页通主体（一页通简报 / 全景画报 / 精简文字） */}
        <div
          id="periodic-narrative-export-card"
          style={{
            background: palette.cardBg,
            border: palette.cardBorder,
            borderRadius: isEditorial ? 6 : 12,
            overflow: 'hidden',
            color: palette.cardText,
            fontFamily: palette.sansFont,
          }}
        >
          {/* 顶部全浅色三套差异化报头 */}
          {isEditorial ? (
            <div
              style={{
                background: palette.cardBg,
                color: palette.cardText,
                padding: '18px 22px 16px',
                borderTop: '3px double #1C1917',
                borderBottom: `1px solid ${palette.hairline}`,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 10, paddingBottom: 8, borderBottom: '1px solid #E7E2D8' }}>
                <span style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: 1.4, color: heroAccent, fontFamily: palette.serifFont }}>
                  {meta.horizon_tag || '周期战略研报'}{isBrief ? ' · 一页通简报' : ''}
                </span>
                <span style={{ fontSize: 11, fontWeight: 600, color: palette.mutedText }}>
                  {bounds.review_label || `${data?.period_start} ~ ${data?.period_end}`}
                </span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
                <div style={{ fontSize: 21, fontWeight: 900, letterSpacing: 0.4, color: '#1C1917', fontFamily: palette.serifFont }}>
                  {formatPeriodicTitle(cfg.card_title, meta.label || '周度战略研报')}
                </div>
                {data?.macro?.regime_label && (
                  <span style={{ fontSize: 11, fontWeight: 700, color: heroAccent }}>
                    宏观坐标：{data.macro.regime_label}
                  </span>
                )}
              </div>

              {editing ? (
                <TextArea
                  rows={2}
                  value={draft.executive_summary || ''}
                  onChange={(e) => setDraft((p: any) => ({ ...p, executive_summary: e.target.value }))}
                  style={{ background: '#fff', color: '#0F172A' }}
                />
              ) : (
                <div style={{ fontSize: 13.5, lineHeight: 1.7, color: '#292524', paddingLeft: 12, borderLeft: `3px solid ${heroAccent}` }}>
                  {view.executive_summary ? <HighlightedText text={view.executive_summary} /> : '暂无总定调'}
                </div>
              )}
            </div>
          ) : (
            <div
              style={{
                background: palette.cardBg,
                color: palette.cardText,
                borderBottom: `1px solid ${palette.hairline}`,
              }}
            >
              <div
                style={{
                  background: '#F4F6F9',
                  padding: '8px 20px',
                  borderBottom: '1px solid #E5E7EB',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: 6,
                }}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 11.5, fontWeight: 700, color: '#334155' }}>
                  <span style={{ width: 7, height: 7, borderRadius: '50%', background: heroAccent, display: 'inline-block' }} />
                  {meta.horizon_tag || '周期战略研报'}{isBrief ? ' · 一页通简报' : ''}
                </span>
                <span style={{ fontSize: 11, fontWeight: 600, color: '#64748B' }}>
                  {bounds.review_label || `${data?.period_start} ~ ${data?.period_end}`}
                </span>
              </div>

              <div style={{ padding: '16px 20px 15px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8, marginBottom: 9 }}>
                  <div style={{ fontSize: 20, fontWeight: 900, letterSpacing: -0.2, color: '#0F172A' }}>
                    {formatPeriodicTitle(cfg.card_title, meta.label || '周度战略研报')}
                  </div>
                  {data?.macro?.regime_label && (
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        padding: '2px 8px',
                        borderRadius: 999,
                        background: palette.accentSoftBg,
                        color: heroAccent,
                      }}
                    >
                      宏观坐标：{data.macro.regime_label}
                    </span>
                  )}
                </div>

                {editing ? (
                  <TextArea
                    rows={2}
                    value={draft.executive_summary || ''}
                    onChange={(e) => setDraft((p: any) => ({ ...p, executive_summary: e.target.value }))}
                    style={{ background: '#fff', color: '#0F172A' }}
                  />
                ) : (
                  <div
                    style={{
                      fontSize: 13.5,
                      lineHeight: 1.68,
                      color: '#1E293B',
                      background: palette.accentSoftBg,
                      padding: '9px 12px',
                      borderRadius: 6,
                      borderLeft: `3px solid ${heroAccent}`,
                    }}
                  >
                    {view.executive_summary ? <HighlightedText text={view.executive_summary} /> : '暂无总定调'}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 5 列核心宽基 + 成交额 KPI 徽章条 + 市场情绪温度计（简报与全景画报均展示） */}
          {(isBrief || isFullPoster) && (
            <>
              <IndexKpiStrip indices={data?.indices || []} turnover={data?.turnover || {}} palette={palette} />
              <SentimentGaugeSvg turnover={data?.turnover} styleDiag={data?.style_diagnostics} palette={palette} />
            </>
          )}

          <div style={{ padding: '14px 18px', display: 'flex', flexDirection: 'column', gap: 13 }}>
            {/* 一、谁涨了、谁跌了 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '12px 15px' }}>
              {renderSectionHeader('01', '谁涨了、谁跌了', `${bounds.review_short || '本期'}复盘`)}

              {priorVerif.has_prior && (
                <div style={{ background: palette.verifBg, border: palette.verifBorder, borderRadius: 6, padding: '7px 10px', marginBottom: 9, fontSize: 12, lineHeight: 1.55 }}>
                  <div style={{ fontWeight: 700, color: palette.verifTitle, marginBottom: 2 }}>上期观点验真（{priorVerif.prior_date}）</div>
                  <div style={{ color: palette.subText }}>前瞻：<HighlightedText text={priorVerif.prior_thesis} dark={isDark} /></div>
                  <div style={{ color: palette.cardText, fontWeight: 600 }}><HighlightedText text={priorVerif.actual_outcome} dark={isDark} /></div>
                </div>
              )}

              {/* 一页通简报：只留核心走势图 + 盈利估值归因；全景画报：全量图表展开 */}
              {(isBrief || isFullPoster) && <NormalizedCurveSvg indexChart={data?.index_chart} palette={palette} />}
              {(isBrief || isFullPoster) && <AttributionWaterfallBar attribution={data?.attribution} palette={palette} />}
              {isFullPoster && (
                <>
                  {granularity === 'weekly' && <WeeklyRhythmStrip weeklyRhythm={data?.weekly_rhythm || []} palette={palette} />}
                  {granularity === 'annual' && <AnnualQuartersStrip annualQuarters={data?.annual_quarters || []} palette={palette} />}
                  <CrossAssetBarChart crossAssets={data?.cross_assets || []} palette={palette} />
                  <IndustryDivergingBars industries={data?.industries || {}} styleDiag={data?.style_diagnostics} palette={palette} />
                </>
              )}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={rev.headline || ''} onChange={(e) => patchSection('review', 'headline', e.target.value)} />
                  <TextArea rows={3} value={rev.recap || ''} onChange={(e) => patchSection('review', 'recap', e.target.value)} />
                </Space>
              ) : (
                <>
                  {rev.headline && <div style={{ fontSize: 13.5, fontWeight: 700, color: palette.cardText, marginBottom: 4 }}><HighlightedText text={rev.headline} dark={isDark} /></div>}
                  <div style={{ fontSize: 12.8, lineHeight: 1.7, color: palette.subText, marginBottom: !isBrief && (rev.anomalies || []).length ? 8 : 0 }}>
                    <HighlightedText text={rev.recap} dark={isDark} />
                  </div>
                  {!isBrief && (rev.anomalies || []).length > 0 && (
                    <div style={{ background: palette.subtleBg, borderRadius: 6, padding: '7px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
                      {(rev.anomalies || []).map((a: string, i: number) => (
                        <div key={i} style={{ fontSize: 12, lineHeight: 1.55, color: palette.cardText }}>
                          <span style={{ color: '#D97706', fontWeight: 700, marginRight: 5 }}>▸</span>
                          <HighlightedText text={a} dark={isDark} />
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>

            {/* 二、为什么这么走 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '12px 15px' }}>
              {renderSectionHeader('02', '为什么这么走', '宏观与资金大白话')}

              {isFullPoster && <MacroCompassVisual macro={data?.macro} palette={palette} />}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={mac.headline || ''} onChange={(e) => patchSection('macro_transmission', 'headline', e.target.value)} />
                  <TextArea rows={3} value={mac.analysis || ''} onChange={(e) => patchSection('macro_transmission', 'analysis', e.target.value)} />
                </Space>
              ) : (
                <>
                  {mac.headline && <div style={{ fontSize: 13.5, fontWeight: 700, color: palette.cardText, marginBottom: 4 }}><HighlightedText text={mac.headline} dark={isDark} /></div>}
                  <div style={{ fontSize: 12.8, lineHeight: 1.7, color: palette.subText }}><HighlightedText text={mac.analysis} dark={isDark} /></div>
                  {isFullPoster ? (
                    <TransmissionGrid matrix={data?.macro?.transmission_matrix || []} palette={palette} />
                  ) : (
                    (mac.transmission_points || []).length > 0 && (
                      <div style={{ marginTop: 6, background: palette.subtleBg, borderRadius: 6, padding: '7px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
                        {(mac.transmission_points || []).slice(0, isBrief ? 2 : 4).map((tp: string, i: number) => (
                          <div key={i} style={{ fontSize: 12, lineHeight: 1.55, color: palette.cardText }}>
                            <span style={{ color: sectionAccent, fontWeight: 700, marginRight: 5 }}>▸</span>
                            <HighlightedText text={tp} dark={isDark} />
                          </div>
                        ))}
                      </div>
                    )
                  )}
                </>
              )}
            </div>

            {/* 三、接下来看什么 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '12px 15px' }}>
              {renderSectionHeader('03', '接下来看什么', `${bounds.forecast_short || '下阶段'}观察重点`)}
              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={out.headline || ''} onChange={(e) => patchSection('outlook', 'headline', e.target.value)} />
                  <TextArea rows={2} value={out.base_case || ''} onChange={(e) => patchSection('outlook', 'base_case', e.target.value)} placeholder="大概率怎么走" />
                  <TextArea rows={2} value={out.upside_catalyst || ''} onChange={(e) => patchSection('outlook', 'upside_catalyst', e.target.value)} placeholder="什么情况会走强" />
                  <TextArea rows={2} value={out.pressure_scenario || ''} onChange={(e) => patchSection('outlook', 'pressure_scenario', e.target.value)} placeholder="需要防什么风险" />
                </Space>
              ) : (
                <>
                  {out.headline && <div style={{ fontSize: 13.5, fontWeight: 700, color: palette.cardText, marginBottom: 7 }}><HighlightedText text={out.headline} dark={isDark} /></div>}
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
                    <div style={{ background: palette.varBg, borderLeft: palette.varBorder, borderRadius: 5, padding: '8px 10px', fontSize: 12.5, lineHeight: 1.65, color: palette.subText }}>
                      <b style={{ color: palette.varLabel }}>核心判断：</b>
                      <HighlightedText text={out.base_case} dark={isDark} />
                    </div>
                    {!isBrief && (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                        {out.upside_catalyst && (
                          <div style={{ background: palette.watchBg, borderLeft: palette.watchBorder, borderRadius: 5, padding: '8px 10px', fontSize: 12.2, lineHeight: 1.6, color: palette.subText }}>
                            <b style={{ color: palette.watchLabel }}>走强信号：</b>
                            <HighlightedText text={out.upside_catalyst} dark={isDark} />
                          </div>
                        )}
                        {out.pressure_scenario && (
                          <div style={{ background: palette.subtleBg, borderLeft: '3px solid #DC2626', borderRadius: 5, padding: '8px 10px', fontSize: 12.2, lineHeight: 1.6, color: palette.subText }}>
                            <b style={{ color: '#DC2626' }}>风险底线：</b>
                            <HighlightedText text={out.pressure_scenario} dark={isDark} />
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {isFullPoster && (
                    <>
                      {granularity === 'annual' && <AnnualMatrixHeatmap annualMatrix={data?.annual_matrix} palette={palette} />}
                      <ForecastTimelineStrip
                        granularity={granularity}
                        upcomingCal={data?.upcoming_calendar || []}
                        ipoDigest={data?.ipo_digest}
                        annualRoadmap={data?.annual_roadmap || []}
                        palette={palette}
                      />
                    </>
                  )}
                </>
              )}
            </div>

            {/* 四、后续操作思路 */}
            <div style={{ background: palette.highlightBoxBg, border: palette.highlightBoxBorder, borderRadius: 8, padding: '12px 15px' }}>
              {renderSectionHeader('04', `${bounds.forecast_short ? `${bounds.forecast_short}操作思路` : '后续操作思路'}`, '直接给结论')}
              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%', marginBottom: 8 }}>
                  <Input size="small" value={adv.stance_headline || ''} onChange={(e) => patchSection('advice', 'stance_headline', e.target.value)} placeholder="核心操作定调" />
                  <TextArea rows={3} value={adv.primary_playbook || ''} onChange={(e) => patchSection('advice', 'primary_playbook', e.target.value)} placeholder="具体操作思路" />
                  <TextArea rows={2} value={adv.trap_to_avoid || ''} onChange={(e) => patchSection('advice', 'trap_to_avoid', e.target.value)} placeholder="需要避开的坑" />
                  <TextArea rows={2} value={adv.wrong_if || ''} onChange={(e) => patchSection('advice', 'wrong_if', e.target.value)} placeholder="看错与修正线" />
                </Space>
              ) : (
                <>
                  {adv.stance_headline && (
                    <div style={{ fontSize: 14, fontWeight: 800, color: palette.highlightTitle, background: palette.verdictBg, borderLeft: palette.verdictBorder, borderRadius: 5, padding: '8px 11px', marginBottom: 9 }}>
                      <HighlightedText text={adv.stance_headline} dark={isDark} />
                    </div>
                  )}
                  {adv.primary_playbook && (
                    <div style={{ fontSize: 13, lineHeight: 1.74, color: palette.cardText, background: palette.panelBg, border: palette.panelBorder, borderRadius: 6, padding: '10px 12px', marginBottom: 10 }}>
                      <HighlightedText text={adv.primary_playbook} dark={isDark} />
                    </div>
                  )}
                </>
              )}

              {(adv.focus_directions || []).length > 0 && (
                <div style={{ display: 'grid', gridTemplateColumns: (adv.focus_directions || []).length >= 2 ? '1fr 1fr' : '1fr', gap: 8 }}>
                  {(adv.focus_directions || []).map((d: any, i: number) => (
                    <div key={i} style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 6, padding: '8px 11px' }}>
                      <div style={{ fontSize: 12.6, fontWeight: 700, color: palette.cardText, marginBottom: 3 }}>
                        <span style={{ color: palette.highlightTitle, marginRight: 5 }}>0{i + 1}</span>
                        {d.direction}
                      </div>
                      <div style={{ fontSize: 11.8, color: palette.subText, lineHeight: 1.56 }}><HighlightedText text={d.why} dark={isDark} /></div>
                      {d.anchor && (
                        <div style={{ fontSize: 10.8, color: palette.mutedText, marginTop: 4, paddingTop: 4, borderTop: `1px dashed ${palette.hairline}` }}>
                          跟踪锚点：<HighlightedText text={d.anchor} dark={isDark} />
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {!editing && (adv.trap_to_avoid || adv.wrong_if) && (
                <div style={{ display: 'grid', gridTemplateColumns: adv.trap_to_avoid && adv.wrong_if ? '1fr 1fr' : '1fr', gap: 8, marginTop: 9 }}>
                  {adv.trap_to_avoid && (
                    <div style={{ background: palette.panelBg, borderLeft: '3px solid #D97706', borderRadius: 5, padding: '7px 10px', fontSize: 11.8, color: palette.subText, lineHeight: 1.58 }}>
                      <b style={{ color: '#D97706' }}>需要避开的坑：</b>
                      <HighlightedText text={adv.trap_to_avoid} dark={isDark} />
                    </div>
                  )}
                  {adv.wrong_if && (
                    <div style={{ background: palette.panelBg, borderLeft: '3px solid #DC2626', borderRadius: 5, padding: '7px 10px', fontSize: 11.8, color: palette.subText, lineHeight: 1.58 }}>
                      <b style={{ color: '#DC2626' }}>看错与修正线：</b>
                      <HighlightedText text={adv.wrong_if} dark={isDark} />
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* 一页通简报专属转化钩子：引导私聊获取完整版 A4 PDF */}
            {isBrief && (
              <div
                style={{
                  background: palette.subtleBg,
                  border: `1px dashed ${palette.sectionTitle}`,
                  borderRadius: 7,
                  padding: '8px 12px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  fontSize: 11.5,
                }}
              >
                <span style={{ color: palette.cardText, fontWeight: 700 }}>
                  完整版 A4 深度研报 PDF（含全行业拥挤度台账、6维宏观斜率表与完整催化日历）
                </span>
                <span style={{ color: palette.sectionTitle, fontWeight: 800, whiteSpace: 'nowrap', marginLeft: 8 }}>
                  私聊回复「{meta.short_label || '研报'}」获取 →
                </span>
              </div>
            )}
          </div>

          {/* 合规页脚 */}
          <div
            style={{
              padding: '10px 18px 14px',
              borderTop: palette.footerBorder,
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              gap: 12,
              fontSize: 10.8,
              color: palette.mutedText,
              lineHeight: 1.55,
            }}
          >
            <span>{cfg.compliance_footer}</span>
            <span style={{ whiteSpace: 'nowrap', fontWeight: 700, color: palette.subText }}>{cfg.author_tag || '投研服务专席'}</span>
          </div>
        </div>

        {report.updated_at && (
          <div style={{ marginTop: 8, textAlign: 'right' }}>
            <Text type="secondary" style={{ fontSize: 11.5 }}>
              最近更新：{report.updated_at}
            </Text>
          </div>
        )}
      </Card>

      {/* 通道 A + 通道 B 完整版 A4 PDF 预览与双轨导出弹窗 */}
      <Modal
        open={pdfPreviewOpen}
        onCancel={() => setPdfPreviewOpen(false)}
        width={940}
        centered
        footer={null}
        title={
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingRight: 28, flexWrap: 'wrap', gap: 8 }}>
            <Space size={8}>
              <FilePdfOutlined style={{ color: '#DC2626' }} />
              <span>完整版 A4 机构研报 PDF 预览（{vipHoldings.length > 0 ? '5页含VIP专页' : '4页分页'} · 纯矢量排版）</span>
            </Space>
            <Space size={8}>
              <Button size="small" icon={<PrinterOutlined />} onClick={handleBrowserNativePdf}>
                浏览器原生导出 PDF（通道A）
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<DownloadOutlined />}
                loading={pdfDownloading}
                onClick={handleSilentDownloadPdf}
              >
                一键静默下载 .pdf（通道B）
              </Button>
            </Space>
          </div>
        }
      >
        {/* P1 VIP 客户专属第 5 页（宏微合订本）快捷定制条 */}
        <div
          style={{
            background: '#F8FAFC',
            border: '1px solid #E2E8F0',
            borderRadius: 8,
            padding: '8px 10px',
            marginBottom: 10,
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
          }}
        >
          <Space size={4}>
            <UserAddOutlined style={{ color: '#B45309' }} />
            <Text strong style={{ fontSize: 12 }}>VIP 专属定制（宏微合订第5页）：</Text>
          </Space>
          <Input
            size="small"
            value={vipClientName}
            onChange={(e) => setVipClientName(e.target.value)}
            placeholder="客户称呼（如：陈总）"
            style={{ width: 140 }}
            allowClear
          />
          <Input
            size="small"
            value={vipCodesInput}
            onChange={(e) => setVipCodesInput(e.target.value)}
            placeholder="持仓代码/名称（如：600519 宁德时代）"
            style={{ width: 250 }}
            allowClear
            onPressEnter={handleGenerateVipPage}
          />
          <Button size="small" type="primary" ghost loading={vipLoading} onClick={handleGenerateVipPage}>
            生成专属第5页
          </Button>
          {vipHoldings.length > 0 && (
            <Button size="small" onClick={() => setVipHoldings([])}>
              移除第5页 ({vipHoldings.length})
            </Button>
          )}
        </div>

        <div style={{ background: '#E2E8F0', padding: 12, borderRadius: 8 }}>
          <iframe
            ref={iframeRef}
            title="periodic-pdf-preview"
            srcDoc={pdfHtml}
            style={{
              width: '100%',
              height: '72vh',
              border: '1px solid #CBD5E1',
              borderRadius: 6,
              background: '#FFFFFF',
            }}
          />
        </div>
      </Modal>
    </>
  );
};
