import React, { useEffect, useMemo, useState } from 'react';
import { message } from 'antd';
import { apiFetch } from '../../api';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../../utils/cardExport';
import { buildPeriodicPdfHtml } from './periodicPdfBuilder';
import { buildFrozenFacts, fmtPct, fmtTurnover } from './JianweiV3DraftRoom';

type DeliveryMode = 'wechat' | 'longcard' | 'pdf';
type PersonaKey = 'steady' | 'active' | 'cash';

interface Props {
  data: any;
  granularity: 'weekly' | 'monthly' | 'annual';
  advisorThesis: string;
  onReportUpdated: (nextReport: any) => void;
}

const BRAND_BY_G: Record<string, string> = {
  weekly: '见微周报',
  monthly: '见微月报',
  annual: '见微年报',
};

function buildPersonaDm(
  persona: PersonaKey,
  granularity: string,
  data: any,
): string {
  const report = data?.report || {};
  const rev = report.review || {};
  const adv = report.advice || {};
  const outreach = report.wechat_outreach || {};
  const shortLbl = granularity === 'monthly' ? '月报' : granularity === 'annual' ? '年报' : '周报';
  const summary = String(report.executive_summary || rev.headline || '').trim();
  const stance = String(adv.stance_headline || '').trim();

  if (persona === 'steady' && outreach.vip_dm) {
    return String(outreach.vip_dm);
  }
  if (persona === 'active') {
    return (
      `您好，把这期${shortLbl}浓缩成了一张小图发您。\n\n` +
      `${summary || '盘面结构分化明显，资金节奏有切换。'}` +
      `${stance ? `\n接下来重点看：${stance}。` : ''}\n\n` +
      `您手头进攻仓位这期有做高低切换吗？需要完整版 PDF 我直接发您。`
    );
  }
  if (persona === 'cash') {
    return (
      `您好，这期${shortLbl}帮您提炼了几个硬数字做成了卡片。\n\n` +
      `${summary || '目前市场仍在换挡消化期，反而是观望资金挑舒服位置的窗口。'}\n\n` +
      `您最近有重点关注哪块方向吗？后面如果有回踩确认信号我提前提醒您。`
    );
  }
  return (
    `您好，把这期${shortLbl}核心结论压缩成了一张小图。\n\n` +
    `${summary || '大盘与成长风格分化，年底资金更看重确定性。'}` +
    `${stance ? `\n下阶段我重点盯的是：${stance}。` : ''}\n\n` +
    `您这边近期仓位打算偏稳健拿底仓，还是留一点机动资金等机会？`
  );
}

export const JianweiV3DeliveryDesk: React.FC<Props> = ({
  data,
  granularity,
  advisorThesis,
  onReportUpdated,
}) => {
  const [mode, setMode] = useState<DeliveryMode>('wechat');
  const [persona, setPersona] = useState<PersonaKey>('steady');
  const [dmText, setDmText] = useState('');
  const [rewritingDm, setRewritingDm] = useState(false);
  const [exportingPng, setExportingPng] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);

  const report = data?.report || {};
  const rev = report.review || {};
  const mac = report.macro_transmission || {};
  const out = report.outlook || {};
  const adv = report.advice || {};
  const bounds = data?.bounds || {};
  const brand = BRAND_BY_G[granularity] || '见微周报';
  const periodLabel = bounds.review_label || `${data?.period_start || ''} – ${data?.period_end || ''}`;
  const periodKey = String(data?.period_key_date || data?.period_end || 'latest');

  const facts = useMemo(() => buildFrozenFacts(data), [data]);

  useEffect(() => {
    setDmText(buildPersonaDm(persona, granularity, data));
  }, [persona, granularity, data?.period_key_date, report.wechat_outreach?.vip_dm, report.executive_summary]);

  // 2x2 竖版分享卡 4 项硬指标
  const cardTiles = useMemo(() => {
    const indices: any[] = Array.isArray(data?.indices) ? data.indices : [];
    const hs300 = indices.find((x) => x.symbol === 'sh000300') || indices[0];
    const growth =
      indices.find((x) => x.symbol === 'sh000688') ||
      indices.find((x) => x.symbol === 'sz399006') ||
      indices[1];
    const tv = data?.turnover || {};
    const ind = data?.industries || {};
    const topInd = ind.can_rank !== false && Array.isArray(ind.top) ? ind.top[0] : null;

    const tiles: Array<{ name: string; val: string; sub: string; cls: 'up' | 'down' | 'gold' }> = [];
    if (hs300) {
      tiles.push({
        name: String(hs300.name || '沪深300'),
        val: fmtPct(hs300.period_pct),
        sub: hs300.end_close != null ? `收 ${hs300.end_close}` : '核心宽基',
        cls: Number(hs300.period_pct) >= 0 ? 'up' : 'down',
      });
    }
    if (growth) {
      tiles.push({
        name: String(growth.name || '科创/创业'),
        val: fmtPct(growth.period_pct),
        sub: growth.end_close != null ? `收 ${growth.end_close}` : '成长风格',
        cls: Number(growth.period_pct) >= 0 ? 'up' : 'down',
      });
    }
    tiles.push({
      name: '日均成交',
      val: fmtTurnover(tv.avg_turnover_yi),
      sub:
        tv.diff_pct != null
          ? `环比 ${Number(tv.diff_pct) >= 0 ? '+' : ''}${Number(tv.diff_pct).toFixed(1)}%`
          : '两市量能',
      cls: 'gold',
    });
    tiles.push({
      name: topInd ? '领涨主线' : '宏观坐标',
      val: topInd
        ? String(topInd.name)
        : String(data?.macro?.regime_label || '观察期').split(/[·｜|]/)[0]?.trim() || '观察期',
      sub: topInd ? fmtPct(topInd.period_pct) : data?.macro?.erp?.erp_pct != null ? `ERP ${data.macro.erp.erp_pct}%` : '结构轮动',
      cls: 'up',
    });
    return tiles.slice(0, 4);
  }, [data]);

  const cardHeadline = rev.headline || report.executive_summary || '本期核心定价判断';
  const cardWatch =
    adv.stance_headline ||
    (Array.isArray(adv.focus_directions) && adv.focus_directions[0]?.anchor) ||
    out.base_case ||
    '盯紧量能与核心主线持续性，控制回撤节奏。';

  const handleRewriteWechat = async () => {
    setRewritingDm(true);
    try {
      const res = await apiFetch('/api/periodic-reports/rewrite-section', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          end_date: periodKey,
          section: 'wechat',
          persona,
          instruction: '写得更像熟人私聊，90~130字，带1个硬数字和1个低门槛反问句，专门促成高净值客户回复',
          advisor_thesis: advisorThesis,
          current_report: report,
        }),
      });
      if (res?.report) {
        onReportUpdated(res.report);
        const nextDm = res.report?.wechat_outreach?.vip_dm;
        if (nextDm) setDmText(String(nextDm));
        message.success('已按当前客群重写 1v1 微信破冰话术');
      }
    } catch (e: any) {
      message.error(e.message || '重写话术失败');
    } finally {
      setRewritingDm(false);
    }
  };

  const handleExportPng = async (
    elementId: string,
    fixedWidth: number,
    label: string,
    copyToClipboard: boolean,
  ) => {
    setExportingPng(true);
    try {
      await exportCardElementToPng({
        elementId,
        filename: `${brand}_${periodKey}.png`,
        copyToClipboard,
        cardLabel: label,
        fixedWidth,
        scale: 2,
      });
    } finally {
      setExportingPng(false);
    }
  };

  const openPrintPreview = (html: string) => {
    const win = window.open('', '_blank', 'width=860,height=1020');
    if (!win) {
      message.warning('浏览器拦截了打印窗口，请允许弹窗后重试');
      return;
    }
    win.document.write(html);
    win.document.close();
    window.setTimeout(() => win.print(), 300);
  };

  const handleDownloadPdf = async () => {
    setExportingPdf(true);
    const html = buildPeriodicPdfHtml(data, report, 'classic');
    const filename = `${brand}_${periodKey}.pdf`;
    try {
      const resp = await fetch('/api/periodic-reports/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ html, filename, template_ver: 'jianwei-v3' }),
      });
      if (!resp.ok) {
        if (resp.status === 503) {
          message.info('本地静默 PDF 引擎未启用，已自动切换为浏览器打印另存 PDF');
          openPrintPreview(html);
          return;
        }
        throw new Error(`导出失败 (${resp.status})`);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      message.success(`已导出正式版 PDF：${filename}`);
    } catch (e: any) {
      message.warning(`${e.message || 'PDF 静默导出失败'}，已打开浏览器打印窗口`);
      openPrintPreview(html);
    } finally {
      setExportingPdf(false);
    }
  };

  const triggerSummaryList: Array<{ k: string; v: string }> = useMemo(() => {
    const dirs: any[] = Array.isArray(adv.focus_directions) ? adv.focus_directions : [];
    if (dirs.length > 0) {
      return dirs.slice(0, 3).map((d) => ({
        k: String(d.direction || '关注锚'),
        v: String(d.anchor || d.why || ''),
      }));
    }
    return [];
  }, [adv.focus_directions]);

  return (
    <div>
      {/* 3 交付形态单聚焦切换器 */}
      <div className="jw3-delivery-tabs">
        <button
          type="button"
          className={`jw3-d-tab ${mode === 'wechat' ? 'active' : ''}`}
          onClick={() => setMode('wechat')}
        >
          <strong>① 1v1 微信破冰包</strong>
          <span>竖版数据卡 PNG + 真人私聊话术</span>
        </button>
        <button
          type="button"
          className={`jw3-d-tab ${mode === 'longcard' ? 'active' : ''}`}
          onClick={() => setMode('longcard')}
        >
          <strong>② 朋友圈 / 群精华长图</strong>
          <span>30 秒滑完 · 克制专业感</span>
        </button>
        <button
          type="button"
          className={`jw3-d-tab ${mode === 'pdf' ? 'active' : ''}`}
          onClick={() => setMode('pdf')}
        >
          <strong>③ 正式版 PDF 简报</strong>
          <span>月/年报及客户追问详版专用</span>
        </button>
      </div>

      {/* 模式 ①：1v1 微信破冰包 */}
      {mode === 'wechat' && (
        <div className="jw3-wechat-layout">
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
            <div className="jw3-share-card" id="jw3-share-card-export">
              <div className="jw3-sc-top">
                <div className="jw3-sc-brand">{brand}</div>
                <div className="jw3-sc-date">{periodLabel}</div>
              </div>
              <div className="jw3-sc-headline">{cardHeadline}</div>
              <div className="jw3-sc-metrics">
                {cardTiles.map((m, i) => (
                  <div className="jw3-sc-tile" key={i}>
                    <div className="jw3-sc-tile-name">{m.name}</div>
                    <div className={`jw3-sc-tile-val ${m.cls}`}>{m.val}</div>
                    <div className="jw3-sc-tile-sub">{m.sub}</div>
                  </div>
                ))}
              </div>
              <div className="jw3-sc-watch">
                <div className="jw3-sc-watch-label">下期只盯一件事</div>
                <div className="jw3-sc-watch-text">{cardWatch}</div>
              </div>
              <div className="jw3-sc-footer">
                <span>数据来源：交易所公开行情</span>
                <span>仅作交流 · 不构成建议</span>
              </div>
            </div>
          </div>

          <div className="jw3-outreach-panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <strong style={{ fontSize: 15 }}>配图私发话术（专门促成回复）</strong>
              <span style={{ fontSize: 12, color: 'var(--jw-ink-3)' }}>约 100 字 · 像熟人聊天</span>
            </div>

            <div className="jw3-persona-pills">
              {[
                { key: 'steady' as PersonaKey, label: '稳健配置型客户' },
                { key: 'active' as PersonaKey, label: '偏交易活跃型' },
                { key: 'cash' as PersonaKey, label: '空仓观望型' },
              ].map((p) => (
                <button
                  key={p.key}
                  type="button"
                  className={`jw3-persona-pill ${persona === p.key ? 'active' : ''}`}
                  onClick={() => setPersona(p.key)}
                >
                  {p.label}
                </button>
              ))}
            </div>

            <div className="jw3-wechat-bubble-wrap">
              <textarea
                className="jw3-wechat-bubble"
                value={dmText}
                onChange={(e) => setDmText(e.target.value)}
              />
              <div className="jw3-wechat-tip">发送建议：先发左侧 1 张卡片，隔 3 秒发上面这段话</div>
            </div>

            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="jw3-btn-primary"
                onClick={() => copyTextWithComplianceCheck(dmText, '1v1 微信破冰话术')}
              >
                一键复制私聊话术
              </button>
              <button
                type="button"
                className="jw3-btn-gold"
                disabled={exportingPng}
                onClick={() => handleExportPng('jw3-share-card-export', 375, '竖版分享卡', true)}
              >
                {exportingPng ? '导出中...' : '复制卡片到微信 (Cmd+V)'}
              </button>
              <button
                type="button"
                className="jw3-btn-ghost"
                disabled={exportingPng}
                onClick={() => handleExportPng('jw3-share-card-export', 375, '竖版分享卡', false)}
              >
                下载 PNG
              </button>
              {data?.ai_available && (
                <button
                  type="button"
                  className="jw3-btn-ghost"
                  disabled={rewritingDm}
                  onClick={handleRewriteWechat}
                >
                  {rewritingDm ? 'AI 重写中...' : 'AI 按客群换一版'}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 模式 ②：朋友圈 / 群精华长图 */}
      {mode === 'longcard' && (
        <div className="jw3-longcard-wrap">
          <div className="jw3-longcard" id="jw3-longcard-export">
            <div className="jw3-lc-header">
              <div className="jw3-lc-kicker">
                {brand} · {periodLabel}
              </div>
              <div className="jw3-lc-title">{cardHeadline}</div>
            </div>
            {facts.length >= 3 && (
              <div className="jw3-lc-metrics">
                {facts.slice(0, 3).map((f) => (
                  <div className="jw3-lc-metric-pill" key={f.id}>
                    <div className="jw3-lc-metric-name">{f.name}</div>
                    <div
                      className="jw3-lc-metric-val"
                      style={{
                        color:
                          f.dir === 'up'
                            ? 'var(--jw-up)'
                            : f.dir === 'down'
                              ? 'var(--jw-down)'
                              : 'var(--jw-ink)',
                      }}
                    >
                      {f.val}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <div className="jw3-lc-body">
              <div className="jw3-lc-block">
                <h4>01 · 核心定调</h4>
                <p>{report.executive_summary || rev.recap || '--'}</p>
              </div>
              <div className="jw3-lc-block">
                <h4>02 · 多空分歧</h4>
                <p>
                  {out.upside_catalyst ? `多头：${out.upside_catalyst}` : mac.analysis || '--'}
                  {out.pressure_scenario ? `\n底线：${out.pressure_scenario}` : ''}
                </p>
              </div>
              <div className="jw3-lc-block">
                <h4>03 · 下期只盯</h4>
                <p>
                  {triggerSummaryList.length > 0
                    ? triggerSummaryList.map((t) => `· ${t.k}：${t.v}`).join('\n')
                    : cardWatch}
                </p>
              </div>
            </div>
            <div className="jw3-lc-foot">
              <span>{data?.config?.author_tag || '见微投研笔记'}</span>
              <span>仅作市场复盘交流，不构成投资建议</span>
            </div>
          </div>

          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="jw3-btn-primary"
              disabled={exportingPng}
              onClick={() => handleExportPng('jw3-longcard-export', 400, '朋友圈精华长图', true)}
            >
              {exportingPng ? '导出中...' : '复制长图到剪贴板'}
            </button>
            <button
              type="button"
              className="jw3-btn-ghost"
              disabled={exportingPng}
              onClick={() => handleExportPng('jw3-longcard-export', 400, '朋友圈精华长图', false)}
            >
              下载 2x 高清长图 PNG
            </button>
          </div>
        </div>
      )}

      {/* 模式 ③：正式版 PDF 简报 */}
      {mode === 'pdf' && (
        <div>
          <div className="jw3-pdf-page">
            <div className="jw3-pdf-mast">
              <div>
                <div
                  style={{
                    fontSize: 11,
                    letterSpacing: 2,
                    color: 'var(--jw-gold)',
                    fontWeight: 700,
                  }}
                >
                  JIANWEI PERIODIC BRIEF
                </div>
                <h2>{brand} · 市场深度简报</h2>
              </div>
              <div className="jw3-pdf-meta">
                {periodLabel}
                <br />
                数据已通过程序核对
              </div>
            </div>

            <div className="jw3-pdf-verdict">
              <strong>核心结论：</strong>
              {report.executive_summary || cardHeadline}
            </div>

            <table className="jw3-pdf-table">
              <thead>
                <tr>
                  <th>核心标的 / 指标</th>
                  <th>最新读数</th>
                  <th>周期涨跌 / 变化</th>
                  <th>核对来源</th>
                </tr>
              </thead>
              <tbody>
                {facts.slice(0, 6).map((f) => (
                  <tr key={f.id}>
                    <td>{f.name}</td>
                    <td>{f.sub || '--'}</td>
                    <td
                      style={{
                        color:
                          f.dir === 'up'
                            ? 'var(--jw-up)'
                            : f.dir === 'down'
                              ? 'var(--jw-down)'
                              : 'var(--jw-ink)',
                        fontWeight: 600,
                      }}
                    >
                      {f.val}
                    </td>
                    <td style={{ fontFamily: 'var(--jw-mono)', fontSize: 11, color: 'var(--jw-ink-3)' }}>
                      [{f.id}] 已核对
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="jw3-pdf-sec">
              <h3>一、主线判断：{rev.headline || ''}</h3>
              <p>{rev.recap || '--'}</p>
            </div>
            <div className="jw3-pdf-sec">
              <h3>二、核心分歧与风险边界：{mac.headline || ''}</h3>
              <p>
                {mac.analysis || ''} {out.upside_catalyst ? `走强确认：${out.upside_catalyst}` : ''}{' '}
                {out.pressure_scenario ? `防守底线：${out.pressure_scenario}` : ''}
              </p>
            </div>
            <div className="jw3-pdf-sec">
              <h3>三、下阶段验证锚点：{adv.stance_headline || ''}</h3>
              <p>{adv.primary_playbook || out.base_case || cardWatch}</p>
            </div>

            <div className="jw3-pdf-foot">
              <span>
                {data?.config?.compliance_footer ||
                  '免责声明：本简报基于公开行情整理，仅作投研交流，不构成具体投资建议。'}
              </span>
              <span>{data?.config?.author_tag || '投研服务专席'}</span>
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'center', gap: 12, marginTop: 20 }}>
            <button
              type="button"
              className="jw3-btn-primary"
              disabled={exportingPdf}
              onClick={handleDownloadPdf}
            >
              {exportingPdf ? '正在生成 PDF...' : '下载正式版 PDF（私行杂志排版）'}
            </button>
            <button
              type="button"
              className="jw3-btn-ghost"
              onClick={() => openPrintPreview(buildPeriodicPdfHtml(data, report, 'classic'))}
            >
              浏览器打印 / 另存 PDF
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
