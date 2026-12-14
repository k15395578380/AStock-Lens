import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Input, Modal, Segmented, Space, Tag, Tooltip, Typography, message } from 'antd';
import {
  CameraOutlined,
  CheckCircleOutlined,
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
import { exportCardElementToPng } from '../../utils/cardExport';
import {
  AttributionWaterfallBar,
  IndexKpiStrip,
  NormalizedCurveSvg,
  SentimentGaugeSvg,
} from './PeriodicReportVisuals';
import { PeriodicWechatOutreachBox } from './PeriodicWechatOutreachBox';
import { buildPeriodicPdfHtml } from './periodicPdfBuilder';
import { HighlightedText } from '../review/HighlightedText';

const { Text } = Typography;
const { TextArea } = Input;

interface PeriodicFiveLensCardProps {
  data: any;
  onReportUpdated: (nextReport: any) => void;
}

type CardLayoutMode = 'brief' | 'compact';

const FALLBACK_SECTION_LABELS: Record<string, Record<string, { num: string; eyebrow: string; tag: string }>> = {
  weekly: {
    review: { num: '01', eyebrow: '本周定价主线', tag: '复盘与核心矛盾' },
    macro: { num: '02', eyebrow: '资金与结构异动', tag: '资金流向与风格博弈' },
    outlook: { num: '03', eyebrow: '下周关键催化', tag: '事件节点与推演边界' },
    advice: { num: '04', eyebrow: '应对策略与观察锚', tag: '高净值配置应对' },
  },
  monthly: {
    review: { num: '01', eyebrow: '月度宏观与流动性坐标', tag: '周期水位与边际变化' },
    macro: { num: '02', eyebrow: '产业景气度与主线切换', tag: '盈利估值与行业轮动' },
    outlook: { num: '03', eyebrow: '赔率与拥挤度体检', tag: '胜率赔率与情景推演' },
    advice: { num: '04', eyebrow: '下月配置再平衡', tag: '仓位结构与修正线' },
  },
  annual: {
    review: { num: '01', eyebrow: '年度周期审计与复盘', tag: '长周期回报与归因' },
    macro: { num: '02', eyebrow: '估值锚与大类资产赔率', tag: '历史分位与跨资产比价' },
    outlook: { num: '03', eyebrow: '来年三大结构性主线', tag: '长期趋势与情景推演' },
    advice: { num: '04', eyebrow: '四季路线图与风控底线', tag: '年度蓝图与再平衡锚' },
  },
};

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
  const sectionLabels = data?.section_labels || FALLBACK_SECTION_LABELS[granularity] || FALLBACK_SECTION_LABELS.weekly;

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
          wechat_outreach: report.wechat_outreach || {},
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
  const outreach = view.wechat_outreach || report.wechat_outreach || {};
  const priorVerif = rev.prior_verification || {};

  const isBrief = layoutMode === 'brief' && !editing;
  const vipSuffix = vipClientName.trim() ? `_敬呈${vipClientName.trim()}` : '';
  const pdfFilename = `${meta.label || '周期战略研报'}${vipSuffix}_私行杂志版_${data?.period_key_date || data?.period_end || 'latest'}.pdf`;

  const pdfHtml = useMemo(
    () => (pdfPreviewOpen ? buildPeriodicPdfHtml(data, view, template, { clientName: vipClientName, holdings: vipHoldings }) : ''),
    [pdfPreviewOpen, data, view, template, vipClientName, vipHoldings],
  );
  const resolvePdfHtmlNow = () =>
    pdfHtml || buildPeriodicPdfHtml(data, view, template, { clientName: vipClientName, holdings: vipHoldings });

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
      message.success(`已为${vipClientName.trim() || 'VIP 客户'}生成专属持仓体检页（${items.length} 只标的）`);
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
        wechat_outreach: res.wechat_outreach || draft.wechat_outreach || report.wechat_outreach,
        compliance: res.compliance || report.compliance,
        grounding: res.grounding,
        style_audit: res.style_audit || report.style_audit,
        source_mode: 'custom',
        updated_at: new Date().toLocaleString(),
      });
      setEditing(false);
      message.success('周期研报修订已保存并同步更新微信破冰短文与 PDF');
    } catch (e: any) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleExportPng = async (copyToClipboard: boolean) => {
    if (editing) {
      message.warning('请先保存当前编辑状态，再导出高清手机轻简报');
      return;
    }
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'periodic-narrative-export-card',
        filename: `${meta.label || '周期研报'}_手机轻简报_${data?.period_key_date || data?.period_end || 'latest'}.png`,
        copyToClipboard,
        cardLabel: `${meta.label || '周期研报'}手机轻简报`,
        fixedWidth: 680,
        scale: 2,
      });
    } finally {
      setExporting(false);
    }
  };

  const handleBrowserNativePdf = () => {
    const win = iframeRef.current?.contentWindow;
    if (win) {
      win.focus();
      win.print();
      return;
    }
    const printWin = window.open('', '_blank', 'width=900,height=1000');
    if (!printWin) {
      message.warning('浏览器拦截了弹窗，请点击「预览杂志 PDF」后在预览窗中导出');
      setPdfPreviewOpen(true);
      return;
    }
    printWin.document.open();
    printWin.document.write(resolvePdfHtmlNow());
    printWin.document.close();
    setTimeout(() => {
      printWin.focus();
      printWin.print();
    }, 350);
  };

  const handleSilentDownloadPdf = async () => {
    if (editing) {
      message.warning('请先保存当前编辑状态，再导出完整版 PDF');
      return;
    }
    setPdfDownloading(true);
    try {
      const htmlNow = resolvePdfHtmlNow();
      const resp = await fetch('/api/periodic-reports/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          html: htmlNow,
          filename: pdfFilename,
          template_ver: template,
          client_scope: vipClientName.trim(),
        }),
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
          setPdfPreviewOpen(true);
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
      message.success(`杂志版研报 PDF 已下载：${pdfFilename}`);
    } catch (e: any) {
      message.warning(`${e.message || '静默下载受限'}，已自动打开原生 PDF 预览`);
      setPdfPreviewOpen(true);
    } finally {
      setPdfDownloading(false);
    }
  };

  const sourceBadge =
    report.source_mode === 'ai'
      ? { color: 'blue', text: `双阶段深度研报 · ${report.model || 'LLM'}` }
      : report.source_mode === 'custom'
        ? { color: 'purple', text: '投顾精修定稿' }
        : { color: 'default', text: '本地基线（点击上方 AI 深度推理）' };

  const complianceHits: string[] = report.compliance?.hits || [];
  const styleAuditHits: string[] = report.style_audit?.hits || [];
  const styleAuditPassed = report.style_audit?.passed !== false && styleAuditHits.length === 0;
  const groundingPassed = report.grounding?.passed === true && report.grounding?.checked_count > 0;

  const isEditorial = palette.isEditorial;
  const heroAccent = palette.accentColor;
  const sectionAccent = palette.sectionTitle;

  const patchSection = (sec: string, field: string, val: any) => {
    setDraft((prev: any) => ({
      ...prev,
      [sec]: { ...(prev[sec] || {}), [field]: val },
    }));
  };

  const renderSectionHeader = (
    secKey: 'review' | 'macro' | 'outlook' | 'advice',
    dynamicHeadline?: string,
  ) => {
    const metaSec = sectionLabels[secKey] || { num: '01', eyebrow: '核心观点', tag: '' };
    return (
      <div
        style={{
          marginBottom: 10,
          paddingBottom: 8,
          borderBottom: isEditorial ? '1px solid #E7E2D8' : `1px solid ${palette.hairline}`,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
          <span
            style={{
              fontSize: 11.5,
              fontWeight: 700,
              letterSpacing: 1.1,
              color: heroAccent,
              textTransform: 'uppercase',
            }}
          >
            {metaSec.num} · {metaSec.eyebrow}
          </span>
          {metaSec.tag && (
            <span style={{ fontSize: 10.5, fontWeight: 600, color: palette.mutedText }}>
              {metaSec.tag}
            </span>
          )}
        </div>
        {!editing && dynamicHeadline && (
          <div
            style={{
              fontSize: 16,
              fontWeight: 800,
              lineHeight: 1.42,
              color: palette.cardText,
              fontFamily: isEditorial ? palette.serifFont : palette.sansFont,
            }}
          >
            <HighlightedText text={dynamicHeadline} dark={isDark} />
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      <Card
        size="small"
        styles={{ header: { padding: '8px 12px' }, title: { whiteSpace: 'normal' } }}
        title={
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, whiteSpace: 'normal' }}>
            <Space size={6} wrap>
              <span>对客三轨发布台（破冰短文 + 手机轻简报 + 私行杂志 PDF）</span>
              <Tag color={sourceBadge.color} style={{ margin: 0 }}>{sourceBadge.text}</Tag>
              {groundingPassed && (
                <Tooltip title="fact_guard 数字核验通过">
                  <Tag icon={<CheckCircleOutlined />} color="success" style={{ margin: 0 }}>数字核验</Tag>
                </Tooltip>
              )}
              {styleAuditPassed ? (
                <Tooltip title="已通过去AI腔校验">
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
                  { label: '手机轻简报（30秒）', value: 'brief' },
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
            <Button size="small" icon={<CameraOutlined />} loading={exporting} onClick={() => handleExportPng(true)}>
              复制手机轻简报图
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exporting} onClick={() => handleExportPng(false)}>
              下载 PNG
            </Button>
            <Button size="small" icon={<EyeOutlined />} onClick={() => setPdfPreviewOpen(true)}>
              预览杂志 PDF
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<FilePdfOutlined />}
              loading={pdfDownloading}
              onClick={handleSilentDownloadPdf}
            >
              下载私行版 PDF
            </Button>
          </Space>
          <StyleSampleActions sceneType={`${meta.short_label || '周期'}展望`} currentContent={outreach?.vip_dm || report.wechat_copy || ''} />
        </div>

        {/* 微信破冰短文（高净值 1v1 私发 / 群发破冰）+ 折叠推理内核 */}
        <PeriodicWechatOutreachBox
          metaLabel={meta.label || '周期研报'}
          outreach={outreach}
          fullWechatCopy={report.wechat_copy || ''}
          reasoningBrief={report.reasoning_brief}
          editing={editing}
          onOutreachChange={(field, val) => patchSection('wechat_outreach', field, val)}
        />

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
            message={`去AI腔提示：检测到模板化句式（${styleAuditHits.join('、')}），建议用更自然的大白话表述。`}
          />
        )}

        {/* 可导出手机轻简报卡片（680px 呼吸感布局，30 秒读完） */}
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
          {/* 报头 */}
          <div
            style={{
              background: palette.cardBg,
              color: palette.cardText,
              padding: '22px 24px 18px',
              borderTop: isEditorial ? '3px double #1C1917' : `4px solid ${heroAccent}`,
              borderBottom: `1px solid ${palette.hairline}`,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 10, paddingBottom: 8, borderBottom: isEditorial ? '1px solid #E7E2D8' : `1px solid ${palette.hairline}` }}>
              <span style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: 1.5, color: heroAccent, fontFamily: isEditorial ? palette.serifFont : palette.sansFont }}>
                {meta.horizon_tag || '见微 · 周期观察'}
              </span>
              <span style={{ fontSize: 11.5, fontWeight: 600, color: palette.mutedText }}>
                {bounds.review_label || `${data?.period_start} ~ ${data?.period_end}`}
              </span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
              <div style={{ fontSize: 22, fontWeight: 900, letterSpacing: 0.4, color: palette.cardText, fontFamily: isEditorial ? palette.serifFont : palette.sansFont }}>
                {formatPeriodicTitle(cfg.card_title, meta.label || '投资周刊')}
              </div>
              {data?.macro?.regime_label && (
                <span style={{ fontSize: 11.5, fontWeight: 700, color: heroAccent }}>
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
                  fontSize: 14.5,
                  lineHeight: 1.78,
                  color: palette.cardText,
                  background: isEditorial ? 'transparent' : palette.accentSoftBg,
                  padding: isEditorial ? '2px 0 2px 14px' : '11px 14px',
                  borderRadius: isEditorial ? 0 : 6,
                  borderLeft: `3px solid ${heroAccent}`,
                  fontWeight: 500,
                }}
              >
                {view.executive_summary ? <HighlightedText text={view.executive_summary} dark={isDark} /> : '暂无总定调'}
              </div>
            )}
          </div>

          {/* 精简指标条 + 情绪温度计（仅手机轻简报模式展示） */}
          {isBrief && (
            <>
              <IndexKpiStrip indices={data?.indices || []} turnover={data?.turnover || {}} palette={palette} />
              <SentimentGaugeSvg turnover={data?.turnover} styleDiag={data?.style_diagnostics} palette={palette} />
            </>
          )}

          <div style={{ padding: '18px 22px', display: 'flex', flexDirection: 'column', gap: 16 }}>
            {/* 01 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '15px 18px' }}>
              {renderSectionHeader('review', rev.headline)}

              {priorVerif.has_prior && (
                <div style={{ background: palette.verifBg, border: palette.verifBorder, borderRadius: 6, padding: '8px 11px', marginBottom: 10, fontSize: 12.2, lineHeight: 1.6 }}>
                  <div style={{ fontWeight: 700, color: palette.verifTitle, marginBottom: 2 }}>上期观点验真（{priorVerif.prior_date}）</div>
                  <div style={{ color: palette.subText }}>前瞻：<HighlightedText text={priorVerif.prior_thesis} dark={isDark} /></div>
                  <div style={{ color: palette.cardText, fontWeight: 600 }}><HighlightedText text={priorVerif.actual_outcome} dark={isDark} /></div>
                </div>
              )}

              {isBrief && <NormalizedCurveSvg indexChart={data?.index_chart} palette={palette} />}
              {isBrief && <AttributionWaterfallBar attribution={data?.attribution} palette={palette} />}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={rev.headline || ''} onChange={(e) => patchSection('review', 'headline', e.target.value)} placeholder="板块观点主标题" />
                  <TextArea rows={3} value={rev.recap || ''} onChange={(e) => patchSection('review', 'recap', e.target.value)} />
                </Space>
              ) : (
                <div style={{ fontSize: 13.8, lineHeight: 1.78, color: palette.subText }}>
                  <HighlightedText text={rev.recap} dark={isDark} />
                </div>
              )}
            </div>

            {/* 02 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '15px 18px' }}>
              {renderSectionHeader('macro', mac.headline)}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={mac.headline || ''} onChange={(e) => patchSection('macro_transmission', 'headline', e.target.value)} placeholder="板块观点主标题" />
                  <TextArea rows={3} value={mac.analysis || ''} onChange={(e) => patchSection('macro_transmission', 'analysis', e.target.value)} />
                </Space>
              ) : (
                <>
                  <div style={{ fontSize: 13.8, lineHeight: 1.78, color: palette.subText }}>
                    <HighlightedText text={mac.analysis} dark={isDark} />
                  </div>
                  {(mac.transmission_points || []).length > 0 && (
                    <div style={{ marginTop: 9, background: palette.subtleBg, borderRadius: 6, padding: '9px 12px', display: 'flex', flexDirection: 'column', gap: 5 }}>
                      {(mac.transmission_points || []).slice(0, isBrief ? 2 : 4).map((tp: string, i: number) => (
                        <div key={i} style={{ fontSize: 12.8, lineHeight: 1.62, color: palette.cardText }}>
                          <span style={{ color: sectionAccent, fontWeight: 700, marginRight: 6 }}>▸</span>
                          <HighlightedText text={tp} dark={isDark} />
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>

            {/* 03 */}
            <div style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 8, padding: '15px 18px' }}>
              {renderSectionHeader('outlook', out.headline)}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Input size="small" value={out.headline || ''} onChange={(e) => patchSection('outlook', 'headline', e.target.value)} placeholder="板块观点主标题" />
                  <TextArea rows={2} value={out.base_case || ''} onChange={(e) => patchSection('outlook', 'base_case', e.target.value)} placeholder="核心情景判断" />
                  <TextArea rows={2} value={out.upside_catalyst || ''} onChange={(e) => patchSection('outlook', 'upside_catalyst', e.target.value)} placeholder="走强确认信号" />
                  <TextArea rows={2} value={out.pressure_scenario || ''} onChange={(e) => patchSection('outlook', 'pressure_scenario', e.target.value)} placeholder="风险底线" />
                </Space>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 9 }}>
                  <div style={{ background: palette.varBg, borderLeft: palette.varBorder, borderRadius: 5, padding: '10px 12px', fontSize: 13.5, lineHeight: 1.72, color: palette.subText }}>
                    <b style={{ color: palette.varLabel }}>核心判断：</b>
                    <HighlightedText text={out.base_case} dark={isDark} />
                  </div>
                  {(out.upside_catalyst || out.pressure_scenario) && (
                    <div style={{ display: 'grid', gridTemplateColumns: out.upside_catalyst && out.pressure_scenario ? '1fr 1fr' : '1fr', gap: 9 }}>
                      {out.upside_catalyst && (
                        <div style={{ background: palette.watchBg, borderLeft: palette.watchBorder, borderRadius: 5, padding: '9px 11px', fontSize: 12.6, lineHeight: 1.65, color: palette.subText }}>
                          <b style={{ color: palette.watchLabel }}>走强锚点：</b>
                          <HighlightedText text={out.upside_catalyst} dark={isDark} />
                        </div>
                      )}
                      {out.pressure_scenario && (
                        <div style={{ background: palette.subtleBg, borderLeft: '3px solid #DC2626', borderRadius: 5, padding: '9px 11px', fontSize: 12.6, lineHeight: 1.65, color: palette.subText }}>
                          <b style={{ color: '#DC2626' }}>风险底线：</b>
                          <HighlightedText text={out.pressure_scenario} dark={isDark} />
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* 04 */}
            <div style={{ background: palette.highlightBoxBg, border: palette.highlightBoxBorder, borderRadius: 8, padding: '15px 18px' }}>
              {renderSectionHeader('advice', adv.stance_headline)}

              {editing ? (
                <Space direction="vertical" size={6} style={{ width: '100%', marginBottom: 8 }}>
                  <Input size="small" value={adv.stance_headline || ''} onChange={(e) => patchSection('advice', 'stance_headline', e.target.value)} placeholder="核心应对定调" />
                  <TextArea rows={3} value={adv.primary_playbook || ''} onChange={(e) => patchSection('advice', 'primary_playbook', e.target.value)} placeholder="具体配置与应对策略" />
                  <TextArea rows={2} value={adv.trap_to_avoid || ''} onChange={(e) => patchSection('advice', 'trap_to_avoid', e.target.value)} placeholder="需要避开的坑" />
                  <TextArea rows={2} value={adv.wrong_if || ''} onChange={(e) => patchSection('advice', 'wrong_if', e.target.value)} placeholder="证伪与修正线" />
                </Space>
              ) : (
                <>
                  {adv.primary_playbook && (
                    <div style={{ fontSize: 13.8, lineHeight: 1.78, color: palette.cardText, background: palette.panelBg, border: palette.panelBorder, borderRadius: 6, padding: '11px 14px', marginBottom: 10 }}>
                      <HighlightedText text={adv.primary_playbook} dark={isDark} />
                    </div>
                  )}
                </>
              )}

              {(adv.focus_directions || []).length > 0 && (
                <div style={{ display: 'grid', gridTemplateColumns: (adv.focus_directions || []).length >= 2 ? '1fr 1fr' : '1fr', gap: 9 }}>
                  {(adv.focus_directions || []).map((d: any, i: number) => (
                    <div key={i} style={{ background: palette.panelBg, border: palette.panelBorder, borderRadius: 6, padding: '10px 12px' }}>
                      <div style={{ fontSize: 13.2, fontWeight: 700, color: palette.cardText, marginBottom: 4 }}>
                        <span style={{ color: palette.highlightTitle, marginRight: 5 }}>0{i + 1}</span>
                        {d.direction}
                      </div>
                      <div style={{ fontSize: 12.4, color: palette.subText, lineHeight: 1.62 }}>
                        <HighlightedText text={d.why} dark={isDark} />
                      </div>
                      {d.anchor && (
                        <div style={{ fontSize: 11.2, color: palette.mutedText, marginTop: 5, paddingTop: 5, borderTop: `1px dashed ${palette.hairline}` }}>
                          观察锚：{d.anchor}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {!editing && (adv.trap_to_avoid || adv.wrong_if) && (
                <div style={{ display: 'grid', gridTemplateColumns: adv.trap_to_avoid && adv.wrong_if ? '1fr 1fr' : '1fr', gap: 9, marginTop: 10 }}>
                  {adv.trap_to_avoid && (
                    <div style={{ background: palette.panelBg, borderLeft: '3px solid #D97706', borderRadius: 5, padding: '8px 11px', fontSize: 12.2, color: palette.subText, lineHeight: 1.62 }}>
                      <b style={{ color: '#D97706' }}>避坑提醒：</b>
                      <HighlightedText text={adv.trap_to_avoid} dark={isDark} />
                    </div>
                  )}
                  {adv.wrong_if && (
                    <div style={{ background: palette.panelBg, borderLeft: '3px solid #DC2626', borderRadius: 5, padding: '8px 11px', fontSize: 12.2, color: palette.subText, lineHeight: 1.62 }}>
                      <b style={{ color: '#DC2626' }}>证伪修正线：</b>
                      <HighlightedText text={adv.wrong_if} dark={isDark} />
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* 克制的 1v1 互动尾注 */}
            {isBrief && (
              <div
                style={{
                  background: palette.subtleBg,
                  borderLeft: `3px solid ${heroAccent}`,
                  borderRadius: 6,
                  padding: '9px 13px',
                  fontSize: 12,
                  color: palette.subText,
                  lineHeight: 1.6,
                }}
              >
                <b style={{ color: palette.cardText }}>延伸阅读与持仓对照：</b>
                完整版私行 PDF（含数据附录、行业拥挤度与宏观台账）已备好。如需结合您当前持仓结构做针对性检视，欢迎直接私信沟通。
              </div>
            )}
          </div>

          {/* 合规页脚 */}
          <div
            style={{
              padding: '11px 22px 15px',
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

      {/* 私行杂志版 A4 PDF 预览与双轨导出弹窗 */}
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
              <span>私行杂志版 A4 深度研报 PDF 预览（正文观点 + 独立数据附录{vipHoldings.length > 0 ? ' + VIP 专页' : ''}）</span>
            </Space>
            <Space size={8}>
              <Button size="small" icon={<PrinterOutlined />} onClick={handleBrowserNativePdf}>
                浏览器原生导出 PDF
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<DownloadOutlined />}
                loading={pdfDownloading}
                onClick={handleSilentDownloadPdf}
              >
                一键静默下载 .pdf
              </Button>
            </Space>
          </div>
        }
      >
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
            <Text strong style={{ fontSize: 12 }}>VIP 专属定制（敬呈封面 + 持仓体检专页）：</Text>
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
            生成 VIP 专页
          </Button>
          {vipHoldings.length > 0 && (
            <Button size="small" onClick={() => setVipHoldings([])}>
              移除专页 ({vipHoldings.length})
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
