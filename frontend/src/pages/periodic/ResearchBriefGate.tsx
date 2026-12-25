import React, { useEffect, useState } from 'react';
import { message } from 'antd';
import { apiFetch } from '../../api';

export interface ResearchHypothesis {
  id: string;
  title: string;
  thesis: string;
  verify_signal: string;
  falsify_line: string;
  enabled: boolean;
}

export interface ResearchBriefDraft {
  core_contradiction: string;
  non_consensus_insight: string;
  client_interaction_angle: string;
  hypotheses: ResearchHypothesis[];
  confirmed?: boolean;
}

interface Props {
  granularity: 'weekly' | 'monthly' | 'annual';
  periodKey: string;
  advisorThesis: string;
  aiAvailable: boolean;
  aiLoading: boolean;
  schemaTitle?: string;
  initialBrief?: any;
  onGenerateWithBrief: (brief: ResearchBriefDraft) => void;
}

export const ResearchBriefGate: React.FC<Props> = ({
  granularity,
  periodKey,
  advisorThesis,
  aiAvailable,
  aiLoading,
  schemaTitle = '',
  initialBrief,
  onGenerateWithBrief,
}) => {
  const [open, setOpen] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [brief, setBrief] = useState<ResearchBriefDraft | null>(null);
  const [groundingOk, setGroundingOk] = useState<boolean | null>(null);
  const [briefModel, setBriefModel] = useState('');

  useEffect(() => {
    setBrief(null);
    setOpen(false);
    setGroundingOk(null);
    setBriefModel('');
  }, [granularity, periodKey]);

  const handlePropose = async () => {
    setProposing(true);
    setOpen(true);
    try {
      const res = await apiFetch('/api/periodic-reports/propose-brief', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          end_date: periodKey,
          advisor_thesis: advisorThesis,
        }),
      });
      const b = res?.brief || {};
      const hyps: ResearchHypothesis[] = Array.isArray(b.hypotheses)
        ? b.hypotheses.map((h: any, idx: number) => ({
            id: String(h.id || `H${idx + 1}`),
            title: String(h.title || ''),
            thesis: String(h.thesis || ''),
            verify_signal: String(h.verify_signal || ''),
            falsify_line: String(h.falsify_line || ''),
            enabled: h.enabled !== false,
          }))
        : [];
      setBrief({
        core_contradiction: String(b.core_contradiction || ''),
        non_consensus_insight: String(b.non_consensus_insight || ''),
        client_interaction_angle: String(b.client_interaction_angle || ''),
        hypotheses: hyps,
        confirmed: false,
      });
      setGroundingOk(res?.grounding?.passed !== false);
      setBriefModel(String(res?.model || ''));
      message.success(`已拟定本期核心矛盾与 ${hyps.length} 条可证伪假说，确认后即可展开全文`);
    } catch (e: any) {
      message.error(e.message || '拟定研究假说失败');
    } finally {
      setProposing(false);
    }
  };

  const handleOpenManual = () => {
    if (!brief) {
      const seed = initialBrief && typeof initialBrief === 'object' ? initialBrief : {};
      setBrief({
        core_contradiction: String(seed.core_contradiction || ''),
        non_consensus_insight: String(seed.non_consensus_insight || ''),
        client_interaction_angle: String(seed.client_interaction_angle || ''),
        hypotheses: Array.isArray(seed.hypotheses) && seed.hypotheses.length > 0
          ? seed.hypotheses
          : [
              {
                id: 'H1',
                title: '',
                thesis: '',
                verify_signal: '',
                falsify_line: '',
                enabled: true,
              },
            ],
      });
    }
    setOpen((v) => !v);
  };

  const updateHyp = (idx: number, patch: Partial<ResearchHypothesis>) => {
    setBrief((prev) => {
      if (!prev) return prev;
      const next = prev.hypotheses.map((h, i) => (i === idx ? { ...h, ...patch } : h));
      return { ...prev, hypotheses: next };
    });
  };

  const addHyp = () => {
    setBrief((prev) => {
      if (!prev) return prev;
      const nextId = `H${prev.hypotheses.length + 1}`;
      return {
        ...prev,
        hypotheses: [
          ...prev.hypotheses,
          { id: nextId, title: '', thesis: '', verify_signal: '', falsify_line: '', enabled: true },
        ],
      };
    });
  };

  const handleConfirmAndGenerate = () => {
    if (!brief) return;
    const enabledCount = brief.hypotheses.filter((h) => h.enabled && (h.title.trim() || h.thesis.trim())).length;
    if (!brief.core_contradiction.trim() && enabledCount === 0) {
      message.warning('请至少填写核心矛盾或勾选 1 条有效假说后再展开全文');
      return;
    }
    onGenerateWithBrief({ ...brief, confirmed: true });
    setOpen(false);
  };

  return (
    <div className="jw3-gate-card">
      <div className="jw3-gate-head">
        <div>
          <div className="jw3-gate-kicker">
            先审假说 · 再写全文{schemaTitle ? `（${schemaTitle}）` : ''}
          </div>
          <div className="jw3-gate-sub">
            让 AI 先基于冻结证据账本提出核心矛盾与可证伪假说，你勾选修改后再锁定展开深度正文
          </div>
        </div>
        <div className="jw3-gate-actions">
          <button
            type="button"
            className="jw3-btn-ghost"
            style={{ padding: '5px 11px', fontSize: 12 }}
            onClick={handleOpenManual}
          >
            {open ? '收起确认门' : '手动编辑假说'}
          </button>
          <button
            type="button"
            className="jw3-btn-gold"
            style={{ padding: '5px 12px', fontSize: 12.5 }}
            disabled={!aiAvailable || proposing || aiLoading}
            onClick={handlePropose}
          >
            {proposing ? 'AI 提炼假说中...' : brief ? '重新提炼假说' : 'AI 先拟核心矛盾与假说'}
          </button>
        </div>
      </div>

      {open && brief && (
        <div className="jw3-gate-body">
          <div className="jw3-gate-meta-row">
            {groundingOk === true && <span className="jw3-badge-ok">✓ 假说引述数字已通过句级核验</span>}
            {groundingOk === false && <span className="jw3-badge-warn">⚠ 部分假说数字待复核，建议微调</span>}
            {briefModel && <span className="jw3-badge-meta">提炼模型：{briefModel}</span>}
          </div>

          <div className="jw3-gate-grid">
            <div>
              <div className="jw3-field-label">核心定价矛盾（锁定主轴）</div>
              <textarea
                className="jw3-textarea"
                style={{ minHeight: 62 }}
                value={brief.core_contradiction}
                onChange={(e) => setBrief({ ...brief, core_contradiction: e.target.value })}
                placeholder="输入本期唯一核心矛盾（建议保留 [E01] 证据编号）"
              />
            </div>
            <div>
              <div className="jw3-field-label">预期差 / 反方证据</div>
              <textarea
                className="jw3-textarea"
                style={{ minHeight: 62 }}
                value={brief.non_consensus_insight}
                onChange={(e) => setBrief({ ...brief, non_consensus_insight: e.target.value })}
                placeholder="市场可能忽视的另一面或反方数据锚"
              />
            </div>
          </div>

          <div className="jw3-gate-hyp-head">
            <span className="jw3-field-label" style={{ marginBottom: 0 }}>
              待展开的可证伪研究假说（勾选即纳入全文骨架）
            </span>
            {brief.hypotheses.length < 5 && (
              <button type="button" className="jw3-btn-rewrite" onClick={addHyp}>
                + 新增假说
              </button>
            )}
          </div>

          <div className="jw3-gate-hyp-list">
            {brief.hypotheses.map((h, idx) => (
              <div key={h.id} className={`jw3-gate-hyp-item ${h.enabled ? '' : 'disabled'}`}>
                <div className="jw3-gate-hyp-top">
                  <label className="jw3-gate-check">
                    <input
                      type="checkbox"
                      checked={h.enabled}
                      onChange={(e) => updateHyp(idx, { enabled: e.target.checked })}
                    />
                    <span className="jw3-fact-id">{h.id}</span>
                  </label>
                  <input
                    className="jw3-rewrite-input"
                    value={h.title}
                    onChange={(e) => updateHyp(idx, { title: e.target.value })}
                    placeholder="观点式假说标题（10~20字）"
                  />
                </div>
                <textarea
                  className="jw3-textarea"
                  style={{ minHeight: 54, marginTop: 6 }}
                  value={h.thesis}
                  onChange={(e) => updateHyp(idx, { thesis: e.target.value })}
                  placeholder="核心逻辑与证据锚（如 [E01]）"
                />
                <div className="jw3-gate-hyp-foot">
                  <input
                    className="jw3-rewrite-input"
                    value={h.verify_signal}
                    onChange={(e) => updateHyp(idx, { verify_signal: e.target.value })}
                    placeholder="下期验证信号（可量化）"
                  />
                  <input
                    className="jw3-rewrite-input"
                    value={h.falsify_line}
                    onChange={(e) => updateHyp(idx, { falsify_line: e.target.value })}
                    placeholder="证伪底线（什么情况推翻）"
                  />
                </div>
              </div>
            ))}
          </div>

          <div className="jw3-gate-footer">
            <button type="button" className="jw3-btn-ghost" onClick={() => setOpen(false)}>
              暂不生成
            </button>
            <button
              type="button"
              className="jw3-btn-primary"
              disabled={!aiAvailable || aiLoading}
              onClick={handleConfirmAndGenerate}
            >
              确认以上骨架，展开分周期深度全文 →
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
