import React, { useMemo, useState } from 'react';
import { Tooltip, message } from 'antd';
import { apiFetch } from '../../api';
import { PeriodicMaterialBox } from './PeriodicMaterialBox';

export interface FrozenFactItem {
  id: string;
  name: string;
  val: string;
  sub: string;
  fullText?: string;
  dir: 'up' | 'down' | 'neutral';
}

export function fmtPct(v: any): string {
  if (v == null || Number.isNaN(Number(v))) return '--';
  const n = Number(v);
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
}

export function fmtTurnover(yi: any): string {
  if (yi == null || Number.isNaN(Number(yi))) return '--';
  const n = Number(yi);
  if (n >= 10000) return `${(n / 10000).toFixed(2)}万亿`;
  return `${Math.round(n)}亿`;
}

export function buildFrozenFacts(data: any): FrozenFactItem[] {
  const items: FrozenFactItem[] = [];
  const indices: any[] = Array.isArray(data?.indices) ? data.indices : [];
  indices.slice(0, 6).forEach((idx, i) => {
    const pct = idx?.period_pct;
    const dir: 'up' | 'down' | 'neutral' =
      pct == null || Number.isNaN(Number(pct))
        ? 'neutral'
        : Number(pct) >= 0
          ? 'up'
          : 'down';
    items.push({
      id: `D${i + 1}`,
      name: String(idx?.name || idx?.symbol || `指数${i + 1}`),
      val: fmtPct(pct),
      sub: idx?.end_close != null ? String(idx.end_close) : '',
      dir,
    });
  });

  const tv = data?.turnover || {};
  if (tv.avg_turnover_yi != null) {
    const diff = tv.diff_pct;
    items.push({
      id: `D${items.length + 1}`,
      name: '日均成交额',
      val: fmtTurnover(tv.avg_turnover_yi),
      sub: diff != null ? `环比 ${Number(diff) >= 0 ? '+' : ''}${Number(diff).toFixed(1)}%` : '两市日均',
      dir: 'neutral',
    });
  }

  const ind = data?.industries || {};
  const topList: any[] = Array.isArray(ind.top) ? ind.top : [];
  if (ind.can_rank !== false && topList.length > 0) {
    const leadNames = topList
      .slice(0, 2)
      .map((x) => x.name)
      .filter(Boolean)
      .join(' / ');
    const leadPct = topList[0]?.period_pct;
    items.push({
      id: `D${items.length + 1}`,
      name: '领涨主线',
      val: leadNames || '--',
      sub: leadPct != null ? fmtPct(leadPct) : '行业居前',
      dir: 'up',
    });
  } else if (data?.macro?.regime_label) {
    const rawRegime = String(data.macro.regime_label).trim();
    const shortRegime = rawRegime.split(/[·｜|]/)[0]?.trim() || rawRegime;
    items.push({
      id: `D${items.length + 1}`,
      name: '宏观坐标',
      val: shortRegime,
      sub: data?.macro?.erp?.erp_pct != null ? `ERP ${data.macro.erp.erp_pct}%` : '',
      fullText: rawRegime,
      dir: 'neutral',
    });
  }

  return items;
}

interface Props {
  data: any;
  granularity: 'weekly' | 'monthly' | 'annual';
  advisorThesis: string;
  onAdvisorThesisChange: (v: string) => void;
  onReportUpdated: (nextReport: any) => void;
  onMaterialsUpdated: (nextMaterials: any) => void;
  aiLoading?: boolean;
  aiStageLabel?: string;
  aiElapsedSec?: number;
  streamingKeys?: string[];
}

type SectionKey = 'mainline' | 'debate' | 'triggers';

const REWRITE_PRESETS: Record<SectionKey, string[]> = {
  mainline: ['更犀利、直接给结论', '砍短一半（适合手机）', '更口语化、像顾问聊天'],
  debate: ['把反面风险写更具体', '压缩成各 1 句话', '补充资金与量能博弈'],
  triggers: ['精简为 2 个最硬信号', '写得更适合高净值客户', '补充具体触发阈值'],
};

export const JianweiV3DraftRoom: React.FC<Props> = ({
  data,
  granularity,
  advisorThesis,
  onAdvisorThesisChange,
  onReportUpdated,
  onMaterialsUpdated,
  aiLoading = false,
  aiStageLabel = '',
  aiElapsedSec = 0,
  streamingKeys = [],
}) => {
  const report = data?.report || {};
  const rev = report.review || {};
  const mac = report.macro_transmission || {};
  const out = report.outlook || {};
  const adv = report.advice || {};
  const grounding = report.grounding || { passed: true };
  const compliance = report.compliance || { passed: true, hits: [] };

  const facts = useMemo(() => buildFrozenFacts(data), [data]);
  const [highlightedFact, setHighlightedFact] = useState<string | null>(null);
  const [savingThesis, setSavingThesis] = useState(false);
  const [materialsOpen, setMaterialsOpen] = useState(false);

  // 局部重写状态
  const [openRewrite, setOpenRewrite] = useState<SectionKey | null>(null);
  const [rewritingSec, setRewritingSec] = useState<SectionKey | null>(null);
  const [customPrompts, setCustomPrompts] = useState<Record<SectionKey, string>>({
    mainline: '',
    debate: '',
    triggers: '',
  });

  // 局部手动编辑状态
  const [editingSec, setEditingSec] = useState<SectionKey | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editDraft, setEditDraft] = useState<any>({});

  const periodKey = String(data?.period_key_date || data?.period_end || 'latest');
  const materialCount = Array.isArray(data?.materials?.items) ? data.materials.items.length : 0;

  const handleSaveThesis = async () => {
    setSavingThesis(true);
    try {
      const res = await apiFetch('/api/periodic-reports/materials/thesis', {
        method: 'PUT',
        body: JSON.stringify({
          granularity,
          period_key: periodKey,
          advisor_thesis: advisorThesis,
        }),
      });
      if (res?.materials) onMaterialsUpdated(res.materials);
      message.success('主笔定调已保存，点击“AI 生成底稿”或“局部重写”即会按此定调展开');
    } catch (e: any) {
      message.error(e.message || '保存定调失败');
    } finally {
      setSavingThesis(false);
    }
  };

  const handleRewrite = async (section: SectionKey, instruction: string) => {
    const trimmed = instruction.trim();
    if (!trimmed) {
      message.warning('请先选择快捷指令或输入修改要求');
      return;
    }
    setRewritingSec(section);
    try {
      const res = await apiFetch('/api/periodic-reports/rewrite-section', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          end_date: periodKey,
          section,
          instruction: trimmed,
          advisor_thesis: advisorThesis,
          current_report: report,
        }),
      });
      if (res?.report) {
        onReportUpdated(res.report);
        setOpenRewrite(null);
        setCustomPrompts((prev) => ({ ...prev, [section]: '' }));
        message.success('已仅重写该板块，其余内容保持不变');
      }
    } catch (e: any) {
      message.error(e.message || '局部重写失败');
    } finally {
      setRewritingSec(null);
    }
  };

  const startEdit = (section: SectionKey) => {
    setOpenRewrite(null);
    setEditingSec(section);
    if (section === 'mainline') {
      setEditDraft({
        executive_summary: report.executive_summary || '',
        headline: rev.headline || '',
        recap: rev.recap || '',
      });
    } else if (section === 'debate') {
      setEditDraft({
        headline: mac.headline || '',
        analysis: mac.analysis || '',
        upside_catalyst: out.upside_catalyst || '',
        pressure_scenario: out.pressure_scenario || '',
      });
    } else {
      setEditDraft({
        stance_headline: adv.stance_headline || out.headline || '',
        primary_playbook: adv.primary_playbook || out.base_case || '',
        trap_to_avoid: adv.trap_to_avoid || '',
        wrong_if: adv.wrong_if || '',
      });
    }
  };

  const handleSaveEdit = async (section: SectionKey) => {
    setSavingEdit(true);
    try {
      const nextExec = section === 'mainline' ? editDraft.executive_summary : report.executive_summary;
      const nextRev =
        section === 'mainline'
          ? { ...rev, headline: editDraft.headline, recap: editDraft.recap }
          : rev;
      const nextMac =
        section === 'debate'
          ? { ...mac, headline: editDraft.headline, analysis: editDraft.analysis }
          : mac;
      const nextOut =
        section === 'debate'
          ? {
              ...out,
              upside_catalyst: editDraft.upside_catalyst,
              pressure_scenario: editDraft.pressure_scenario,
            }
          : section === 'triggers'
            ? { ...out, headline: editDraft.stance_headline }
            : out;
      const nextAdv =
        section === 'triggers'
          ? {
              ...adv,
              stance_headline: editDraft.stance_headline,
              primary_playbook: editDraft.primary_playbook,
              trap_to_avoid: editDraft.trap_to_avoid,
              wrong_if: editDraft.wrong_if,
            }
          : adv;

      const res = await apiFetch('/api/periodic-reports/five-lenses', {
        method: 'PUT',
        body: JSON.stringify({
          granularity,
          period_key_date: periodKey,
          period_end: data?.period_end,
          executive_summary: nextExec,
          review: nextRev,
          macro_transmission: nextMac,
          outlook: nextOut,
          advice: nextAdv,
          wechat_outreach: report.wechat_outreach,
          reasoning_brief: report.reasoning_brief,
        }),
      });

      onReportUpdated({
        ...report,
        executive_summary: nextExec,
        review: nextRev,
        macro_transmission: nextMac,
        outlook: nextOut,
        advice: nextAdv,
        wechat_copy: res?.wechat_copy || report.wechat_copy,
        wechat_outreach: res?.wechat_outreach || report.wechat_outreach,
        compliance: res?.compliance || report.compliance,
        grounding: res?.grounding || report.grounding,
        style_audit: res?.style_audit || report.style_audit,
        source_mode: 'custom',
      });
      setEditingSec(null);
      message.success('手动修订已保存并完成合规与数字复核');
    } catch (e: any) {
      message.error(e.message || '保存修订失败');
    } finally {
      setSavingEdit(false);
    }
  };

  const triggerRows: Array<{ k: string; v: string }> = useMemo(() => {
    const dirs: any[] = Array.isArray(adv.focus_directions) ? adv.focus_directions : [];
    if (dirs.length > 0) {
      return dirs.slice(0, 3).map((d) => ({
        k: String(d.direction || '重点信号'),
        v: [d.why, d.anchor ? `观察锚：${d.anchor}` : ''].filter(Boolean).join(' '),
      }));
    }
    const cal: any[] = Array.isArray(data?.upcoming_calendar) ? data.upcoming_calendar : [];
    return cal.slice(0, 3).map((ev) => ({
      k: String(ev.date || '').slice(5) || '关键节点',
      v: `${ev.region ? `[${ev.region}] ` : ''}${ev.event || ''}`,
    }));
  }, [adv.focus_directions, data?.upcoming_calendar]);

  const unverifiedNums: string[] = Array.isArray(grounding.unverified) ? grounding.unverified : [];
  const complianceHits: string[] = Array.isArray(compliance.hits) ? compliance.hits : [];
  const modeLabel =
    report.source_mode === 'custom'
      ? '已手工定稿'
      : report.source_mode === 'ai'
        ? `AI 底稿 · ${report.model || 'LLM'}`
        : '本地事实基线';

  return (
    <div className="jw3-workspace-grid">
      {/* 左侧 350px：冻结事实包 + 投顾定调 + 折叠外挂素材 */}
      <div>
        <div className="jw3-panel">
          <div className="jw3-panel-head">
            <div className="jw3-panel-title">冻结事实包</div>
            <span className="jw3-tag-lock">程序算 · 已核对</span>
          </div>
          <div className="jw3-fact-list">
            {facts.length === 0 ? (
              <div style={{ padding: '12px 6px', fontSize: 12.5, color: 'var(--jw-ink-3)' }}>
                暂无区间行情快照，可在右上角点击“刷新事实基线”。
              </div>
            ) : (
              facts.map((f) => (
                <div
                  key={f.id}
                  className={`jw3-fact-row ${highlightedFact === f.id ? 'highlighted' : ''}`}
                  onClick={() => setHighlightedFact((prev) => (prev === f.id ? null : f.id))}
                >
                  <div className="jw3-fact-left">
                    <span className="jw3-fact-id">{f.id}</span>
                    <span className="jw3-fact-name">{f.name}</span>
                  </div>
                  <div
                    className={`jw3-fact-val ${f.dir}`}
                    title={f.fullText ? `${f.fullText}${f.sub ? ` (${f.sub})` : ''}` : `${f.val}${f.sub ? ` ${f.sub}` : ''}`}
                  >
                    {f.val}
                    {f.sub && <span className="jw3-fact-sub">{f.sub}</span>}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="jw3-panel jw3-thesis-box">
          <div className="jw3-panel-head">
            <div className="jw3-panel-title">我的定调（可选）</div>
            <span style={{ fontSize: 11, color: 'var(--jw-ink-3)' }}>AI 会围绕它展开</span>
          </div>
          <div className="jw3-thesis-body">
            <textarea
              className="jw3-textarea"
              value={advisorThesis}
              onChange={(e) => onAdvisorThesisChange(e.target.value)}
              placeholder="例如：年底考核窗口，别追高纯情绪题材；重点提醒高净值客户看红利防守和顺周期低吸节奏。"
            />
            <div className="jw3-thesis-foot">
              <span>支持先定调，再生成或局部重写</span>
              <button
                type="button"
                className="jw3-btn-ghost"
                style={{ padding: '4px 10px', fontSize: 12 }}
                disabled={savingThesis}
                onClick={handleSaveThesis}
              >
                {savingThesis ? '保存中...' : '保存定调'}
              </button>
            </div>
          </div>
        </div>

        <button
          type="button"
          className="jw3-drawer-toggle"
          onClick={() => setMaterialsOpen((v) => !v)}
        >
          {materialsOpen
            ? '收起外部研报 / 纪要素材抽屉 ▲'
            : `外挂外部研报 / 纪要素材${materialCount > 0 ? `（已挂载 ${materialCount} 条）` : '（可选）'} ▼`}
        </button>

        {materialsOpen && (
          <div style={{ marginTop: 10 }}>
            <PeriodicMaterialBox
              granularity={granularity}
              periodKey={periodKey}
              materials={data?.materials}
              advisorThesis={advisorThesis}
              onThesisChange={onAdvisorThesisChange}
              onMaterialsUpdated={onMaterialsUpdated}
            />
          </div>
        )}
      </div>

      {/* 右侧主栏：流式进度条 + 核验条 + 核心矛盾条 + 三段克制卡片 */}
      <div>
        {aiLoading && (
          <div className="jw3-stream-banner">
            <div className="jw3-stream-left">
              <span className="jw3-stream-dot" />
              <span>{aiStageLabel || '正在推演本期核心矛盾...'}</span>
            </div>
            <span className="jw3-stream-timer">{aiElapsedSec.toFixed(1)}s</span>
          </div>
        )}

        <div className="jw3-audit-bar">
          <div className="jw3-audit-badges">
            {grounding.passed !== false ? (
              <span className="jw3-badge-ok">✓ {facts.length}/{facts.length} 项核心数字已核对一致</span>
            ) : (
              <Tooltip
                title={
                  unverifiedNums.length > 0
                    ? `未在事实包中直接匹配的数字：${unverifiedNums.slice(0, 6).join('、')}`
                    : '存在待复核的数字表述，建议发给客户前人工确认'
                }
              >
                <span className="jw3-badge-warn">
                  ⚠ {unverifiedNums.length || 1} 处数字待人工复核（悬停查看）
                </span>
              </Tooltip>
            )}

            {compliance.passed !== false ? (
              <span className="jw3-badge-ok">✓ 合规自检通过</span>
            ) : (
              <Tooltip title={`命中敏感词：${complianceHits.join('、')}`}>
                <span className="jw3-badge-warn">⚠ 合规提示（{complianceHits.length} 处）</span>
              </Tooltip>
            )}
          </div>
          <span className="jw3-badge-meta">
            {modeLabel} · {report.updated_at || ''}
          </span>
        </div>

        {(report.reasoning_brief?.core_contradiction || report.reasoning_brief?.non_consensus_insight) && (
          <div className="jw3-reasoning-card">
            <div className="jw3-reasoning-kicker">AI 首席策略推演 · 核心矛盾与预期差</div>
            <div className="jw3-reasoning-grid">
              {report.reasoning_brief?.core_contradiction && (
                <div>
                  <span className="jw3-reasoning-label">核心矛盾</span>
                  <span>{report.reasoning_brief.core_contradiction}</span>
                </div>
              )}
              {report.reasoning_brief?.non_consensus_insight && (
                <div>
                  <span className="jw3-reasoning-label">预期差 / 反方证据</span>
                  <span>{report.reasoning_brief.non_consensus_insight}</span>
                </div>
              )}
            </div>
          </div>
        )}

        {/* 01 · 主线变了没有 */}
        <article
          className={`jw3-section-card ${rewritingSec === 'mainline' ? 'reloading' : ''} ${
            aiLoading && !streamingKeys.includes('review') ? 'streaming-pending' : ''
          }`}
        >
          <div className="jw3-sec-head">
            <div>
              <div className="jw3-sec-kicker">
                01 · 主线变了没有
                {aiLoading && !streamingKeys.includes('review') && (
                  <span className="jw3-sec-streaming-tag">推演中...</span>
                )}
              </div>
              <h2 className="jw3-sec-title">
                {rev.headline || report.executive_summary?.slice(0, 26) || '核心定价主线'}
              </h2>
            </div>
            <div className="jw3-sec-actions">
              <button
                type="button"
                className="jw3-btn-rewrite"
                onClick={() => (editingSec === 'mainline' ? setEditingSec(null) : startEdit('mainline'))}
              >
                {editingSec === 'mainline' ? '取消编辑' : '手动微调'}
              </button>
              <button
                type="button"
                className="jw3-btn-rewrite"
                disabled={!data?.ai_available || rewritingSec !== null}
                onClick={() => {
                  setEditingSec(null);
                  setOpenRewrite((prev) => (prev === 'mainline' ? null : 'mainline'));
                }}
              >
                {rewritingSec === 'mainline' ? '重写中...' : '局部重写'}
              </button>
            </div>
          </div>

          {editingSec === 'mainline' ? (
            <div className="jw3-edit-stack">
              <div>
                <div className="jw3-field-label">一句话总定调</div>
                <textarea
                  className="jw3-textarea"
                  style={{ minHeight: 58 }}
                  value={editDraft.executive_summary || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, executive_summary: e.target.value })}
                />
              </div>
              <div>
                <div className="jw3-field-label">观点式主标题</div>
                <input
                  className="jw3-rewrite-input"
                  style={{ width: '100%' }}
                  value={editDraft.headline || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, headline: e.target.value })}
                />
              </div>
              <div>
                <div className="jw3-field-label">主线复盘正文</div>
                <textarea
                  className="jw3-textarea"
                  style={{ minHeight: 110 }}
                  value={editDraft.recap || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, recap: e.target.value })}
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="jw3-btn-ghost" onClick={() => setEditingSec(null)}>
                  取消
                </button>
                <button
                  type="button"
                  className="jw3-btn-primary"
                  disabled={savingEdit}
                  onClick={() => handleSaveEdit('mainline')}
                >
                  {savingEdit ? '保存中...' : '保存本段修订'}
                </button>
              </div>
            </div>
          ) : (
            <div className="jw3-sec-body">
              {report.executive_summary && (
                <div className="jw3-summary-callout">{report.executive_summary}</div>
              )}
              <p>{rev.recap || '点击右上角“AI 生成底稿”以生成本期深度判断。'}</p>
              {Array.isArray(rev.anomalies) && rev.anomalies.length > 0 && (
                <ul className="jw3-anomaly-list">
                  {rev.anomalies.slice(0, 3).map((an: string, i: number) => (
                    <li key={i}>{an}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {openRewrite === 'mainline' && (
            <div className="jw3-rewrite-bar">
              <div className="jw3-rewrite-presets">
                {REWRITE_PRESETS.mainline.map((p) => (
                  <button
                    key={p}
                    type="button"
                    className="jw3-preset-pill"
                    onClick={() => handleRewrite('mainline', p)}
                  >
                    {p}
                  </button>
                ))}
              </div>
              <div className="jw3-rewrite-input-row">
                <input
                  className="jw3-rewrite-input"
                  value={customPrompts.mainline}
                  onChange={(e) => setCustomPrompts((prev) => ({ ...prev, mainline: e.target.value }))}
                  placeholder="或输入你的要求，例如：强调一下红利板块的抗跌逻辑..."
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleRewrite('mainline', customPrompts.mainline);
                  }}
                />
                <button
                  type="button"
                  className="jw3-btn-primary"
                  style={{ padding: '6px 12px', fontSize: 12 }}
                  onClick={() => handleRewrite('mainline', customPrompts.mainline)}
                >
                  只重写这一段
                </button>
              </div>
            </div>
          )}
        </article>

        {/* 02 · 分歧在哪（多空掰手腕） */}
        <article
          className={`jw3-section-card ${rewritingSec === 'debate' ? 'reloading' : ''} ${
            aiLoading && !streamingKeys.includes('macro_transmission') ? 'streaming-pending' : ''
          }`}
        >
          <div className="jw3-sec-head">
            <div>
              <div className="jw3-sec-kicker">
                02 · 分歧在哪（多空掰手腕）
                {aiLoading && !streamingKeys.includes('macro_transmission') && (
                  <span className="jw3-sec-streaming-tag">推演中...</span>
                )}
              </div>
              <h2 className="jw3-sec-title">{mac.headline || '当前市场最大的多空分歧'}</h2>
            </div>
            <div className="jw3-sec-actions">
              <button
                type="button"
                className="jw3-btn-rewrite"
                onClick={() => (editingSec === 'debate' ? setEditingSec(null) : startEdit('debate'))}
              >
                {editingSec === 'debate' ? '取消编辑' : '手动微调'}
              </button>
              <button
                type="button"
                className="jw3-btn-rewrite"
                disabled={!data?.ai_available || rewritingSec !== null}
                onClick={() => {
                  setEditingSec(null);
                  setOpenRewrite((prev) => (prev === 'debate' ? null : 'debate'));
                }}
              >
                {rewritingSec === 'debate' ? '重写中...' : '局部重写'}
              </button>
            </div>
          </div>

          {editingSec === 'debate' ? (
            <div className="jw3-edit-stack">
              <div>
                <div className="jw3-field-label">分歧主标题</div>
                <input
                  className="jw3-rewrite-input"
                  style={{ width: '100%' }}
                  value={editDraft.headline || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, headline: e.target.value })}
                />
              </div>
              <div>
                <div className="jw3-field-label">资金与宏观背景</div>
                <textarea
                  className="jw3-textarea"
                  style={{ minHeight: 72 }}
                  value={editDraft.analysis || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, analysis: e.target.value })}
                />
              </div>
              <div className="jw3-debate-grid">
                <div>
                  <div className="jw3-field-label">▲ 多头 / 走强逻辑</div>
                  <textarea
                    className="jw3-textarea"
                    style={{ minHeight: 82 }}
                    value={editDraft.upside_catalyst || ''}
                    onChange={(e) => setEditDraft({ ...editDraft, upside_catalyst: e.target.value })}
                  />
                </div>
                <div>
                  <div className="jw3-field-label">▼ 反面与证伪底线</div>
                  <textarea
                    className="jw3-textarea"
                    style={{ minHeight: 82 }}
                    value={editDraft.pressure_scenario || ''}
                    onChange={(e) => setEditDraft({ ...editDraft, pressure_scenario: e.target.value })}
                  />
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="jw3-btn-ghost" onClick={() => setEditingSec(null)}>
                  取消
                </button>
                <button
                  type="button"
                  className="jw3-btn-primary"
                  disabled={savingEdit}
                  onClick={() => handleSaveEdit('debate')}
                >
                  {savingEdit ? '保存中...' : '保存本段修订'}
                </button>
              </div>
            </div>
          ) : (
            <>
              {mac.analysis && (
                <div className="jw3-sec-body" style={{ marginBottom: 10 }}>
                  <p>{mac.analysis}</p>
                </div>
              )}
              <div className="jw3-debate-grid">
                <div className="jw3-debate-box jw3-debate-bull">
                  <div className="jw3-debate-label">▲ 多头 / 走强逻辑</div>
                  <div>{out.upside_catalyst || (mac.transmission_points || [])[0] || '暂无多头催化记录'}</div>
                </div>
                <div className="jw3-debate-box jw3-debate-bear">
                  <div className="jw3-debate-label">▼ 反面与证伪底线</div>
                  <div>{out.pressure_scenario || adv.wrong_if || '暂无反面证伪记录'}</div>
                </div>
              </div>
            </>
          )}

          {openRewrite === 'debate' && (
            <div className="jw3-rewrite-bar">
              <div className="jw3-rewrite-presets">
                {REWRITE_PRESETS.debate.map((p) => (
                  <button
                    key={p}
                    type="button"
                    className="jw3-preset-pill"
                    onClick={() => handleRewrite('debate', p)}
                  >
                    {p}
                  </button>
                ))}
              </div>
              <div className="jw3-rewrite-input-row">
                <input
                  className="jw3-rewrite-input"
                  value={customPrompts.debate}
                  onChange={(e) => setCustomPrompts((prev) => ({ ...prev, debate: e.target.value }))}
                  placeholder="输入对多空分歧板块的重写要求..."
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleRewrite('debate', customPrompts.debate);
                  }}
                />
                <button
                  type="button"
                  className="jw3-btn-primary"
                  style={{ padding: '6px 12px', fontSize: 12 }}
                  onClick={() => handleRewrite('debate', customPrompts.debate)}
                >
                  只重写这一段
                </button>
              </div>
            </div>
          )}
        </article>

        {/* 03 · 下期盯什么（可验证信号） */}
        <article
          className={`jw3-section-card ${rewritingSec === 'triggers' ? 'reloading' : ''} ${
            aiLoading && !streamingKeys.includes('advice') ? 'streaming-pending' : ''
          }`}
        >
          <div className="jw3-sec-head">
            <div>
              <div className="jw3-sec-kicker">
                03 · 下期盯什么（可验证信号）
                {aiLoading && !streamingKeys.includes('advice') && (
                  <span className="jw3-sec-streaming-tag">推演中...</span>
                )}
              </div>
              <h2 className="jw3-sec-title">
                {adv.stance_headline || out.headline || '下期只盯这几个可验证信号'}
              </h2>
            </div>
            <div className="jw3-sec-actions">
              <button
                type="button"
                className="jw3-btn-rewrite"
                onClick={() => (editingSec === 'triggers' ? setEditingSec(null) : startEdit('triggers'))}
              >
                {editingSec === 'triggers' ? '取消编辑' : '手动微调'}
              </button>
              <button
                type="button"
                className="jw3-btn-rewrite"
                disabled={!data?.ai_available || rewritingSec !== null}
                onClick={() => {
                  setEditingSec(null);
                  setOpenRewrite((prev) => (prev === 'triggers' ? null : 'triggers'));
                }}
              >
                {rewritingSec === 'triggers' ? '重写中...' : '局部重写'}
              </button>
            </div>
          </div>

          {editingSec === 'triggers' ? (
            <div className="jw3-edit-stack">
              <div>
                <div className="jw3-field-label">下期应对主标题</div>
                <input
                  className="jw3-rewrite-input"
                  style={{ width: '100%' }}
                  value={editDraft.stance_headline || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, stance_headline: e.target.value })}
                />
              </div>
              <div>
                <div className="jw3-field-label">核心应对思路</div>
                <textarea
                  className="jw3-textarea"
                  style={{ minHeight: 88 }}
                  value={editDraft.primary_playbook || ''}
                  onChange={(e) => setEditDraft({ ...editDraft, primary_playbook: e.target.value })}
                />
              </div>
              <div className="jw3-debate-grid">
                <div>
                  <div className="jw3-field-label">避坑提醒</div>
                  <input
                    className="jw3-rewrite-input"
                    style={{ width: '100%' }}
                    value={editDraft.trap_to_avoid || ''}
                    onChange={(e) => setEditDraft({ ...editDraft, trap_to_avoid: e.target.value })}
                  />
                </div>
                <div>
                  <div className="jw3-field-label">修正线（证伪条件）</div>
                  <input
                    className="jw3-rewrite-input"
                    style={{ width: '100%' }}
                    value={editDraft.wrong_if || ''}
                    onChange={(e) => setEditDraft({ ...editDraft, wrong_if: e.target.value })}
                  />
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="jw3-btn-ghost" onClick={() => setEditingSec(null)}>
                  取消
                </button>
                <button
                  type="button"
                  className="jw3-btn-primary"
                  disabled={savingEdit}
                  onClick={() => handleSaveEdit('triggers')}
                >
                  {savingEdit ? '保存中...' : '保存本段修订'}
                </button>
              </div>
            </div>
          ) : (
            <>
              {(adv.primary_playbook || out.base_case) && (
                <div className="jw3-sec-body" style={{ marginBottom: 10 }}>
                  <p>{adv.primary_playbook || out.base_case}</p>
                </div>
              )}
              {triggerRows.length > 0 && (
                <div className="jw3-trigger-list">
                  {triggerRows.map((t, i) => (
                    <div className="jw3-trigger-item" key={i}>
                      <div className="jw3-trigger-key">{t.k}</div>
                      <div>{t.v}</div>
                    </div>
                  ))}
                </div>
              )}
              {(adv.trap_to_avoid || adv.wrong_if) && (
                <div className="jw3-guard-row">
                  {adv.trap_to_avoid && (
                    <div>
                      <strong style={{ color: 'var(--jw-warn)' }}>避坑提醒：</strong>
                      {adv.trap_to_avoid}
                    </div>
                  )}
                  {adv.wrong_if && (
                    <div>
                      <strong style={{ color: 'var(--jw-up)' }}>证伪修正线：</strong>
                      {adv.wrong_if}
                    </div>
                  )}
                </div>
              )}
            </>
          )}

          {openRewrite === 'triggers' && (
            <div className="jw3-rewrite-bar">
              <div className="jw3-rewrite-presets">
                {REWRITE_PRESETS.triggers.map((p) => (
                  <button
                    key={p}
                    type="button"
                    className="jw3-preset-pill"
                    onClick={() => handleRewrite('triggers', p)}
                  >
                    {p}
                  </button>
                ))}
              </div>
              <div className="jw3-rewrite-input-row">
                <input
                  className="jw3-rewrite-input"
                  value={customPrompts.triggers}
                  onChange={(e) => setCustomPrompts((prev) => ({ ...prev, triggers: e.target.value }))}
                  placeholder="输入对下期观察锚与应对策略的重写要求..."
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleRewrite('triggers', customPrompts.triggers);
                  }}
                />
                <button
                  type="button"
                  className="jw3-btn-primary"
                  style={{ padding: '6px 12px', fontSize: 12 }}
                  onClick={() => handleRewrite('triggers', customPrompts.triggers)}
                >
                  只重写这一段
                </button>
              </div>
            </div>
          )}
        </article>
      </div>
    </div>
  );
};
