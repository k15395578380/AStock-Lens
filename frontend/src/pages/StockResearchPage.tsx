import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Drawer,
  Empty,
  Input,
  InputNumber,
  Popover,
  Row,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CameraOutlined,
  CopyOutlined,
  DeleteOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  HistoryOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  SaveOutlined,
  SearchOutlined,
  SlidersOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, fmtPct } from '../api';
import { useAccessMode } from '../utils/accessMode';
import { copyTextWithComplianceCheck } from '../utils/cardExport';
import { recordOpsAction } from '../utils/dailyOpsStore';
import { StockMatrixClientCard } from './stock/StockMatrixClientCard';
import { SingleStockTearSheetCard } from './stock/SingleStockTearSheetCard';
import { MasterScorecardPanel } from './stock/MasterScorecardPanel';
import { PeerComparisonClientCard } from './stock/PeerComparisonClientCard';

const { Text, Paragraph } = Typography;

const SAMPLE_CLIENT_TEXT =
  '老铺黄金，交通银行，浪潮信息，携程集团，腾讯控股，立讯精密，招商银行，贵州茅台，小米集团，中国平安，农夫山泉，美团，理想汽车，山西汾酒，安踏体育，华泰证券，宁波银行';

export const StockResearchPage: React.FC = () => {
  const { isClientView } = useAccessMode();
  const [rawText, setRawText] = useState<string>(SAMPLE_CLIENT_TEXT);
  const [loading, setLoading] = useState<boolean>(false);
  const [data, setData] = useState<any>(null);
  const [paradigms, setParadigms] = useState<any[]>([]);
  const [watchlists, setWatchlists] = useState<any[]>([]);
  const [wlName, setWlName] = useState<string>('');
  const [savingWl, setSavingWl] = useState<boolean>(false);
  const [followupOpen, setFollowupOpen] = useState<boolean>(false);
  const [followupLoading, setFollowupLoading] = useState<boolean>(false);
  const [snapshottingWl, setSnapshottingWl] = useState<boolean>(false);
  const [followupData, setFollowupData] = useState<any>(null);
  const [activeFollowupWlId, setActiveFollowupWlId] = useState<string>('');
  const [followupCopyDraft, setFollowupCopyDraft] = useState<string>('');
  const [selectedCanonical, setSelectedCanonical] = useState<string>('');
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [aiFocus, setAiFocus] = useState<string>('');
  const [aiResult, setAiResult] = useState<any>(null);
  const [replyDraft, setReplyDraft] = useState<string>('');

  // 自用假设沙盘编辑态
  const [asmGrowth, setAsmGrowth] = useState<number | null>(null);
  const [asmMultiple, setAsmMultiple] = useState<number | null>(null);
  const [asmDivYield, setAsmDivYield] = useState<number | null>(null);
  const [asmVerdict, setAsmVerdict] = useState<string>('');
  const [asmCatalyst, setAsmCatalyst] = useState<string>('');
  const [savingAsm, setSavingAsm] = useState<boolean>(false);

  const loadMeta = async () => {
    try {
      const pRes = await apiFetch<any>('/api/stock-research/paradigms');
      setParadigms(pRes?.paradigms || []);
      if (!isClientView) {
        const wRes = await apiFetch<any>('/api/stock-research/watchlists');
        setWatchlists(wRes?.items || []);
      } else {
        setWatchlists([]);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadMeta();
  }, [isClientView]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const q = new URLSearchParams(window.location.search).get('q')?.trim();
    if (q) {
      setRawText(q);
      runAnalyze(false, q);
    }
  }, []);

  const items: any[] = data?.items || [];
  const groups: any[] = data?.groups || [];
  const aiStocks = aiResult?.stocks || {};

  const selectedItem = useMemo(() => {
    if (!items.length) return null;
    return items.find((x: any) => x.canonical === selectedCanonical) || items[0];
  }, [items, selectedCanonical]);

  const selectedGroup = useMemo(() => {
    if (!selectedItem) return null;
    return groups.find((g: any) => g.paradigm_id === selectedItem.paradigm_id) || null;
  }, [groups, selectedItem]);

  useEffect(() => {
    if (!selectedItem) return;
    const ua = selectedItem.user_assumption || {};
    setAsmGrowth(ua.expected_growth_pct ?? null);
    setAsmMultiple(ua.target_multiple ?? null);
    setAsmDivYield(ua.target_div_yield_pct ?? null);
    setAsmVerdict(ua.custom_verdict || '');
    setAsmCatalyst(ua.custom_catalyst || '');
  }, [selectedItem]);

  const runAnalyze = async (force = false, textOverride?: string) => {
    const targetText = (textOverride ?? rawText).trim();
    if (!targetText) {
      message.warning('请先粘贴需要研究的公司名称或代码');
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetch<any>('/api/stock-research/analyze', {
        method: 'POST',
        body: JSON.stringify({ raw_text: targetText, force }),
      });
      setData(res);
      if (res?.items?.length) {
        recordOpsAction({ milestone: 'stock', label: `体检 ${res.items.length} 只个股` });
      }
      if (res?.items?.length && (!selectedCanonical || !res.items.some((x: any) => x.canonical === selectedCanonical))) {
        setSelectedCanonical(res.items[0].canonical);
      }
      if ((res?.unresolved || []).length > 0) {
        message.info(`部分词条未自动匹配：${res.unresolved.join('、')}`);
      }
    } catch (e: any) {
      message.error(e?.message || '跨市场个股基本面解析失败');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveWatchlist = async () => {
    if (!wlName.trim() || !rawText.trim()) {
      message.warning('请输入档案名称并确保上方股票清单不为空');
      return;
    }
    setSavingWl(true);
    try {
      const res = await apiFetch<any>('/api/stock-research/watchlists', {
        method: 'POST',
        body: JSON.stringify({ name: wlName.trim(), raw_text: rawText.trim(), note: aiFocus.trim() }),
      });
      setWatchlists(res?.items || []);
      setWlName('');
      message.success('已保存客户研究清单档案，下次可一键调取');
    } catch (e: any) {
      message.error(e?.message || '保存清单档案失败');
    } finally {
      setSavingWl(false);
    }
  };

  const handleDeleteWatchlist = async (id: string) => {
    try {
      const res = await apiFetch<any>(`/api/stock-research/watchlists/${encodeURIComponent(id)}`, {
        method: 'DELETE',
      });
      setWatchlists(res?.items || []);
      message.success('已删除该档案');
    } catch (e: any) {
      message.error(e?.message || '删除失败');
    }
  };

  const openWatchlistFollowup = async (wlId: string) => {
    setActiveFollowupWlId(wlId);
    setFollowupOpen(true);
    setFollowupLoading(true);
    try {
      const res = await apiFetch<any>(`/api/stock-research/watchlists/${encodeURIComponent(wlId)}/followup`);
      setFollowupData(res);
      setFollowupCopyDraft(res?.followup_copy || '');
    } catch (e: any) {
      message.error(e?.message || '拉取老客持仓回访对比失败');
    } finally {
      setFollowupLoading(false);
    }
  };

  const handleRecordWatchlistSnapshot = async (wlId: string, useCurrentItems = false) => {
    if (!wlId) return;
    setSnapshottingWl(true);
    try {
      const payload = useCurrentItems && items.length > 0 ? { items } : {};
      await apiFetch<any>(`/api/stock-research/watchlists/${encodeURIComponent(wlId)}/snapshot`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      message.success('已保存本次体检快照，下次可一键对比涨跌与逻辑证伪');
      await loadMeta();
      if (followupOpen && activeFollowupWlId === wlId) {
        await openWatchlistFollowup(wlId);
      }
    } catch (e: any) {
      message.error(e?.message || '保存体检快照失败');
    } finally {
      setSnapshottingWl(false);
    }
  };

  const runAiDigest = async () => {
    if (!data?.items?.length) {
      message.warning('请先点击“解析并深度体检”获取真实财务与估值数据');
      return;
    }
    setAiLoading(true);
    try {
      const res = await apiFetch<any>('/api/stock-research/ai-digest', {
        method: 'POST',
        body: JSON.stringify({ items: data.items, custom_focus: aiFocus }),
      });
      setAiResult(res);
      setReplyDraft(res?.client_reply_draft || '');
      message.success('已完成私行顾问三段式微信回复底稿与个股护城河提炼');
    } catch (e: any) {
      message.error(e?.message || 'AI 提炼失败');
    } finally {
      setAiLoading(false);
    }
  };

  const handleOverrideParadigm = async (canonical: string, paradigmId: string) => {
    try {
      await apiFetch('/api/stock-research/override-paradigm', {
        method: 'PUT',
        body: JSON.stringify({ canonical, paradigm_id: paradigmId }),
      });
      message.success(`已将 ${canonical} 切换估值范式，正在重新测算`);
      await runAnalyze(false);
    } catch (e: any) {
      message.error(e?.message || '切换估值范式失败');
    }
  };

  const handleSaveAssumption = async () => {
    if (!selectedItem) return;
    setSavingAsm(true);
    try {
      await apiFetch('/api/stock-research/assumptions', {
        method: 'PUT',
        body: JSON.stringify({
          canonical: selectedItem.canonical,
          expected_growth_pct: asmGrowth,
          target_multiple: asmMultiple,
          target_div_yield_pct: asmDivYield,
          custom_verdict: asmVerdict,
          custom_catalyst: asmCatalyst,
        }),
      });
      message.success(`已保存「${selectedItem.name}」自用假设并实时重算 3×3 矩阵`);
      await runAnalyze(false);
    } catch (e: any) {
      message.error(e?.message || '保存假设失败');
    } finally {
      setSavingAsm(false);
    }
  };

  const handleResetAssumption = async () => {
    if (!selectedItem) return;
    setSavingAsm(true);
    try {
      await apiFetch(`/api/stock-research/assumptions/${encodeURIComponent(selectedItem.canonical)}`, {
        method: 'DELETE',
      });
      message.success(`已恢复「${selectedItem.name}」系统自动假设`);
      await runAnalyze(false);
    } catch (e: any) {
      message.error(e?.message || '恢复默认失败');
    } finally {
      setSavingAsm(false);
    }
  };

  const handleResetParadigms = async () => {
    try {
      const res = await apiFetch<any>('/api/stock-research/paradigms/reset', { method: 'POST' });
      setParadigms(res?.paradigms || []);
      message.success('已恢复默认 10 套分行业估值范式');
    } catch (e: any) {
      message.error(e?.message || '重置失败');
    }
  };

  return (
    <Space direction="vertical" size={14} style={{ width: '100%', paddingBottom: 24 }}>
      <Card
        size="small"
        title="🔎 跨市场（A股 + 港股）白盒基本面研究驾驶舱 & 分层对客交付"
        extra={
          <Space wrap size={6}>
            {!isClientView && (
              <Popover
                trigger="click"
                placement="bottomRight"
                title="保存当前清单为客户研究档案"
                content={
                  <Space direction="vertical" size={8} style={{ width: 260 }}>
                    <Input
                      size="small"
                      value={wlName}
                      onChange={(e) => setWlName(e.target.value)}
                      placeholder="档案名（如：张总-17只核心持仓）"
                    />
                    <Button
                      size="small"
                      type="primary"
                      block
                      icon={<SaveOutlined />}
                      loading={savingWl}
                      onClick={handleSaveWatchlist}
                    >
                      保存到本地档案库
                    </Button>
                  </Space>
                }
              >
                <Button size="small" icon={<FolderOpenOutlined />}>
                  存为客户档案
                </Button>
              </Popover>
            )}
            <Button size="small" onClick={() => setRawText(SAMPLE_CLIENT_TEXT)}>
              填入示例（17家）
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<SearchOutlined />}
              loading={loading}
              onClick={() => runAnalyze(false)}
            >
              解析并深度体检
            </Button>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={loading}
              onClick={() => runAnalyze(true)}
            >
              强制刷新
            </Button>
          </Space>
        }
      >
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          {watchlists.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Text type="secondary" style={{ fontSize: 12 }}>已存客户档案：</Text>
              {watchlists.map((w: any) => (
                <Space key={w.id} size={2} style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 6, padding: '1px 4px' }}>
                  <Tag
                    bordered={false}
                    closable
                    onClose={(e) => {
                      e.preventDefault();
                      handleDeleteWatchlist(w.id);
                    }}
                    style={{ cursor: 'pointer', marginInlineEnd: 0, background: 'transparent' }}
                    onClick={() => {
                      setRawText(w.raw_text || '');
                      if (w.note) setAiFocus(w.note);
                      runAnalyze(false, w.raw_text || '');
                    }}
                  >
                    {w.name}
                    {(w.snapshots || []).length > 0 && (
                      <span style={{ marginLeft: 4, fontSize: 10.5, color: '#64748b' }}>
                        ({(w.snapshots || []).length}期)
                      </span>
                    )}
                  </Tag>
                  <Button
                    type="link"
                    size="small"
                    icon={<HistoryOutlined />}
                    style={{ padding: '0 4px', fontSize: 11.5, height: 20 }}
                    onClick={() => openWatchlistFollowup(w.id)}
                  >
                    回访
                  </Button>
                </Space>
              ))}
            </div>
          )}

          <Input.TextArea
            rows={2}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            placeholder="直接粘贴客户发来的微信文本或代码列表（支持 A股 6位 / 港股 5位 / 纯中文简称混合，如：老铺黄金，交通银行，腾讯控股，贵州茅台...）"
          />
          {!isClientView && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Input
                size="small"
                style={{ flex: 1, minWidth: 260 }}
                value={aiFocus}
                onChange={(e) => setAiFocus(e.target.value)}
                placeholder="可选：补充客户画像或关注重点（如：客户偏稳健收息，重点看银行/消费现金流与下行安全垫）"
              />
              <Button
                size="small"
                type="primary"
                ghost
                icon={<RobotOutlined />}
                loading={aiLoading}
                disabled={!items.length}
                onClick={runAiDigest}
              >
                AI 提炼护城河 + 生成 L3 私行微信底稿
              </Button>
            </div>
          )}
          {data && (
            <Space wrap size={6}>
              <Tag color="blue">已解析 {data.count} 家（A股 {data.a_count} / 港股 {data.hk_count}）</Tag>
              <Tag color="green">历史偏低 {data.summary_counts?.low ?? 0} 家</Tag>
              <Tag color="gold">历史中枢 {data.summary_counts?.mid ?? 0} 家</Tag>
              <Tag color="red">历史偏高 {data.summary_counts?.high ?? 0} 家</Tag>
              {(data.summary_counts?.new_sample ?? 0) > 0 && (
                <Tag color="purple">次新样本不足 {data.summary_counts.new_sample} 家</Tag>
              )}
              {(data.summary_counts?.paradigm_shift ?? 0) > 0 && (
                <Tag color="geekblue">范式切换 {data.summary_counts.paradigm_shift} 家</Tag>
              )}
              {(data.summary_counts?.hk_px_only ?? 0) > 0 && (
                <Tag color="cyan">港股同业锚 {data.summary_counts.hk_px_only} 家</Tag>
              )}
              {(data.summary_counts?.data_gap ?? 0) > 0 && (
                <Tag color="orange">历史样本暂缺 {data.summary_counts.data_gap} 家</Tag>
              )}
              {(data.unresolved || []).length > 0 && (
                <Tag color="default">未识别：{data.unresolved.join('、')}</Tag>
              )}
            </Space>
          )}
        </Space>
      </Card>

      {loading ? (
        <Card>
          <div style={{ textAlign: 'center', padding: '72px 0' }}>
            <Spin size="large" tip="正在并发拉取 A+H 实时行情、3年财报趋势、盈利质量与白盒 3×3 敏感性矩阵..." />
          </div>
        </Card>
      ) : !data || !items.length ? (
        <Card>
          <Empty description="点击上方「解析并深度体检」，即可生成 L1 四象限总览地图、L2 单票白盒沙盘与 L2.5 横向 PK 专报" />
        </Card>
      ) : (
        <Card bodyStyle={{ padding: '8px 18px 18px' }}>
          <Tabs
            defaultActiveKey="matrix"
            items={[
              {
                key: 'matrix',
                label: '① L1 总览地图（四象限 / 赛道PK）',
                children: <StockMatrixClientCard data={data} aiStocks={aiStocks} />,
              },
              {
                key: 'deep_workbench',
                label: `② L2 单票白盒沙盘 & 一页纸卡（${items.length} 家）`,
                children: selectedItem ? (
                  <Space direction="vertical" size={14} style={{ width: '100%' }}>
                    <div
                      style={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        gap: 6,
                        padding: '10px 12px',
                        background: '#f8fafc',
                        border: '1px solid #e2e8f0',
                        borderRadius: 10,
                      }}
                    >
                      {items.map((it: any) => {
                        const active = it.canonical === selectedItem.canonical;
                        const hasCustom = Object.keys(it.user_assumption || {}).length > 0;
                        const up = (it.pct ?? 0) >= 0;
                        return (
                          <Button
                            key={it.canonical}
                            size="small"
                            type={active ? 'primary' : 'default'}
                            onClick={() => setSelectedCanonical(it.canonical)}
                            style={{ borderRadius: 6 }}
                          >
                            <span>{it.name}</span>
                            <span
                              style={{
                                marginLeft: 5,
                                fontSize: 11,
                                color: active ? '#e2e8f0' : up ? A_UP_COLOR : A_DOWN_COLOR,
                              }}
                            >
                              {fmtPct(it.pct)}
                            </span>
                            {hasCustom && (
                              <span style={{ marginLeft: 4, fontSize: 10, opacity: 0.85 }}>●</span>
                            )}
                          </Button>
                        );
                      })}
                    </div>

                    {selectedGroup?.pk_summary?.has_pk && (
                      <Alert
                        type="info"
                        showIcon
                        icon={<SwapOutlined />}
                        message={
                          <span>
                            <b>同赛道横向 PK（{selectedGroup.paradigm_name} · {selectedGroup.items.length} 家）：</b>
                            {(selectedGroup.pk_summary.insights || []).join(' ')}
                          </span>
                        }
                        description={
                          <Space wrap size={6} style={{ marginTop: 4 }}>
                            <Text type="secondary" style={{ fontSize: 12 }}>同组快切：</Text>
                            {selectedGroup.items.map((peer: any) => (
                              <Tag
                                key={peer.canonical}
                                color={peer.canonical === selectedItem.canonical ? 'blue' : 'default'}
                                style={{ cursor: 'pointer' }}
                                onClick={() => setSelectedCanonical(peer.canonical)}
                              >
                                {peer.name} ({peer.valuation_anchors?.quick_anchor || '--'})
                              </Tag>
                            ))}
                          </Space>
                        }
                      />
                    )}

                    <Row gutter={[16, 16]} align="top">
                      <Col xs={24} xl={9}>
                        <Space direction="vertical" size={12} style={{ width: '100%' }}>
                          <Card
                            size="small"
                            title={
                              <Space size={6}>
                                <SlidersOutlined />
                                <span>自用白盒假设沙盘（{selectedItem.name}）</span>
                              </Space>
                            }
                            extra={
                              <Select
                                size="small"
                                style={{ width: 175 }}
                                value={selectedItem.paradigm_id}
                                onChange={(val) => handleOverrideParadigm(selectedItem.canonical, val)}
                                options={paradigms.map((p: any) => ({ label: p.short_tag, value: p.id }))}
                              />
                            }
                          >
                            <Space direction="vertical" size={10} style={{ width: '100%' }}>
                              <Row gutter={[8, 8]}>
                                <Col span={8}>
                                  <div style={{ fontSize: 11.5, color: '#475569', marginBottom: 4 }}>预期盈利增速(%)</div>
                                  <InputNumber
                                    size="small"
                                    style={{ width: '100%' }}
                                    value={asmGrowth}
                                    onChange={(v) => setAsmGrowth(v === null ? null : Number(v))}
                                    placeholder={`自动 ${selectedItem.valuation_anchors?.sensitivity_matrix?.base_growth_pct ?? '--'}%`}
                                  />
                                </Col>
                                <Col span={8}>
                                  <div style={{ fontSize: 11.5, color: '#475569', marginBottom: 4 }}>
                                    手调中枢{selectedItem.primary_anchor === 'pb' ? 'PB' : 'PE'}
                                  </div>
                                  <InputNumber
                                    size="small"
                                    style={{ width: '100%' }}
                                    step={selectedItem.primary_anchor === 'pb' ? 0.1 : 1}
                                    value={asmMultiple}
                                    onChange={(v) => setAsmMultiple(v === null ? null : Number(v))}
                                    placeholder="默认自动"
                                  />
                                </Col>
                                <Col span={8}>
                                  <div style={{ fontSize: 11.5, color: '#475569', marginBottom: 4 }}>目标股息率(%)</div>
                                  <InputNumber
                                    size="small"
                                    style={{ width: '100%' }}
                                    step={0.5}
                                    value={asmDivYield}
                                    onChange={(v) => setAsmDivYield(v === null ? null : Number(v))}
                                    placeholder="如 5.0"
                                  />
                                </Col>
                              </Row>

                              <div>
                                <div style={{ fontSize: 11.5, color: '#475569', marginBottom: 4 }}>
                                  投顾一句话定调（同步到 L1/L2 对客长图）
                                </div>
                                <Input
                                  size="small"
                                  value={asmVerdict}
                                  onChange={(e) => setAsmVerdict(e.target.value)}
                                  placeholder="例：高息防线清晰，等季报息差企稳右侧加配"
                                />
                              </div>

                              <div>
                                <div style={{ fontSize: 11.5, color: '#475569', marginBottom: 4 }}>
                                  下季调研/高频必盯催化（同步到 L2 单票卡）
                                </div>
                                <Input.TextArea
                                  rows={2}
                                  value={asmCatalyst}
                                  onChange={(e) => setAsmCatalyst(e.target.value)}
                                  placeholder="例：重点盯紧金价回撤下的单店坪效韧性与开店节奏"
                                />
                              </div>

                              <Space>
                                <Button
                                  size="small"
                                  type="primary"
                                  icon={<SaveOutlined />}
                                  loading={savingAsm}
                                  onClick={handleSaveAssumption}
                                >
                                  保存假设并重算矩阵
                                </Button>
                                <Button
                                  size="small"
                                  icon={<DeleteOutlined />}
                                  loading={savingAsm}
                                  onClick={handleResetAssumption}
                                >
                                  恢复自动
                                </Button>
                              </Space>
                            </Space>
                          </Card>

                          {selectedItem.data_audit && (
                            <Card
                              size="small"
                              title={
                                <Space size={6}>
                                  <SafetyCertificateOutlined style={{ color: '#059669' }} />
                                  <span>数据血缘与客观防错审计</span>
                                </Space>
                              }
                              extra={
                                <Tag
                                  color={
                                    selectedItem.data_audit.confidence === 'high'
                                      ? 'green'
                                      : selectedItem.data_audit.confidence === 'medium'
                                        ? 'gold'
                                        : 'red'
                                  }
                                >
                                  {selectedItem.data_audit.confidence_label || '待核验'}
                                </Tag>
                              }
                              style={{ background: '#f8fafc', borderColor: '#cbd5e1' }}
                            >
                              <Space direction="vertical" size={6} style={{ width: '100%', fontSize: 12 }}>
                                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                                  {selectedItem.data_audit.provenance?.quote && (
                                    <Tag style={{ marginInlineEnd: 0 }}>行情: {selectedItem.data_audit.provenance.quote}</Tag>
                                  )}
                                  {selectedItem.data_audit.provenance?.report_period && (
                                    <Tag style={{ marginInlineEnd: 0 }}>财报: {selectedItem.data_audit.provenance.report_period}</Tag>
                                  )}
                                  {selectedItem.data_audit.provenance?.roe && (
                                    <Tag color="blue" style={{ marginInlineEnd: 0 }}>ROE: {selectedItem.data_audit.provenance.roe}</Tag>
                                  )}
                                  {selectedItem.data_audit.provenance?.valuation && (
                                    <Tag color="purple" style={{ marginInlineEnd: 0 }}>估值: {selectedItem.data_audit.provenance.valuation}</Tag>
                                  )}
                                </div>
                                {(selectedItem.data_audit.warnings || []).length > 0 ? (
                                  <Space direction="vertical" size={4} style={{ width: '100%' }}>
                                    {selectedItem.data_audit.warnings.map((w: string, wIdx: number) => (
                                      <div
                                        key={wIdx}
                                        style={{
                                          fontSize: 11.5,
                                          color: '#92400e',
                                          background: '#fef3c7',
                                          border: '1px solid #fde68a',
                                          borderRadius: 6,
                                          padding: '4px 8px',
                                          lineHeight: 1.5,
                                        }}
                                      >
                                        ⚠ {w}
                                      </div>
                                    ))}
                                  </Space>
                                ) : (
                                  <Text type="secondary" style={{ fontSize: 11.5 }}>
                                    ✓ 物理边界、会计口径与多源交叉校验均正常，无异常熔断项。
                                  </Text>
                                )}
                              </Space>
                            </Card>
                          )}

                          {!isClientView && (
                            <Card
                              size="small"
                              title={
                                <Space size={6}>
                                  <QuestionCircleOutlined style={{ color: '#d97706' }} />
                                  <span>仅自用可见：客户尖锐追问弹药库</span>
                                </Space>
                              }
                              style={{ background: '#fffbeb', borderColor: '#fde68a' }}
                            >
                              <Space direction="vertical" size={10} style={{ width: '100%' }}>
                                {(selectedItem.advisor_qa || []).map((qa: any, idx: number) => (
                                  <div
                                    key={idx}
                                    style={{
                                      background: '#ffffff',
                                      border: '1px solid #fde68a',
                                      borderRadius: 8,
                                      padding: '8px 10px',
                                      fontSize: 12.2,
                                      lineHeight: 1.6,
                                    }}
                                  >
                                    <div style={{ fontWeight: 700, color: '#92400e', marginBottom: 3 }}>
                                      Q{idx + 1}：{qa.q}
                                    </div>
                                    <div style={{ color: '#334155' }}>
                                      <b>客观应答：</b>
                                      {qa.a}
                                    </div>
                                  </div>
                                ))}
                                <Text type="secondary" style={{ fontSize: 11 }}>
                                  注：此模块仅在自用工作台展示，协助你应对客户追问，不会导出到右侧对客长图中。
                                </Text>
                              </Space>
                            </Card>
                          )}
                        </Space>
                      </Col>

                      <Col xs={24} xl={15}>
                        <SingleStockTearSheetCard
                          item={selectedItem}
                          aiStock={aiStocks[selectedItem.canonical]}
                          updatedAt={data.updated_at}
                          complianceFooter={data.compliance_footer}
                        />
                        <MasterScorecardPanel
                          data={selectedItem.master_frameworks}
                          stockName={selectedItem.name}
                        />
                      </Col>
                    </Row>
                  </Space>
                ) : null,
              },
              {
                key: 'peer_pk',
                label: '③ L2.5 多标的横向 PK 专报（2~4只对客卡）',
                children: (
                  <PeerComparisonClientCard
                    allItems={items}
                    groups={groups}
                    aiStocks={aiStocks}
                    updatedAt={data.updated_at}
                    complianceFooter={data.compliance_footer}
                  />
                ),
              },
              {
                key: 'wechat_reply',
                label: (
                  <span>
                    <FileTextOutlined /> ④ L3 私行微信回复底稿
                  </span>
                ),
                children: (
                  <Space direction="vertical" size={10} style={{ width: '100%' }}>
                    <Alert
                      type="info"
                      showIcon
                      message="私行顾问三段式节奏：拒绝 17 只股票流水账——先 3 句话定调组合格局，再挑 3~4 只反差最大的标的拆透逻辑，末尾抛钩子引导客户指定 2~3 只索要「L2 单票一页纸体检卡」或「L2.5 横向 PK 专报」。"
                      action={
                        <Space>
                          <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={aiLoading} onClick={runAiDigest}>
                            {replyDraft ? '重新生成底稿' : '一键生成底稿'}
                          </Button>
                          <Button
                            size="small"
                            type="primary"
                            icon={<CopyOutlined />}
                            disabled={!replyDraft}
                            onClick={() => {
                              recordOpsAction({ milestone: 'stock', incrementOutreach: true, label: '复制个股L3微信底稿' });
                              copyTextWithComplianceCheck(replyDraft, 'L3私行顾问微信回复');
                            }}
                          >
                            复制发微信
                          </Button>
                        </Space>
                      }
                    />
                    {aiResult?.number_audit && (
                      <Alert
                        type={aiResult.number_audit.passed ? 'success' : 'warning'}
                        showIcon
                        message={
                          aiResult.number_audit.passed
                            ? `客观数字回扫通过：已核验底稿中 ${aiResult.number_audit.checked_count} 处财务/估值数值，均可在底座真实数据中溯源。`
                            : `客观数字回扫提示：发现 ${(aiResult.number_audit.unverified || []).length} 处未在底座数据中精确匹配的数值，发给客户前请复核：${(aiResult.number_audit.unverified || []).join('、')}`
                        }
                      />
                    )}
                    <Input.TextArea
                      rows={16}
                      value={replyDraft}
                      onChange={(e) => setReplyDraft(e.target.value)}
                      placeholder="点击右上角「一键生成底稿」，系统将基于 3 年财务趋势、盈利质量与白盒隐含预期生成私行顾问风格的微信回复底稿..."
                      style={{ fontSize: 13.5, lineHeight: 1.7 }}
                    />
                  </Space>
                ),
              },
              {
                key: 'paradigms',
                label: (
                  <span>
                    <ExperimentOutlined /> ⑤ 估值范式注册表
                  </span>
                ),
                children: (
                  <Space direction="vertical" size={10} style={{ width: '100%' }}>
                    <Alert
                      type="success"
                      showIcon
                      message="声明式估值范式架构：全市场已收敛为 10 套可复用元模型。单只股票可在「L2 单票白盒沙盘」右上角下拉框一键改挂范式。"
                      action={
                        <Button size="small" onClick={handleResetParadigms}>
                          恢复默认 10 套范式
                        </Button>
                      }
                    />
                    <Row gutter={[10, 10]}>
                      {paradigms.map((p: any) => (
                        <Col xs={24} md={12} key={p.id}>
                          <Card
                            size="small"
                            title={
                              <Space>
                                <Text strong>{p.name}</Text>
                                <Tag>{p.id}</Tag>
                              </Space>
                            }
                            extra={<Tag color="blue">主锚: {p.primary_anchor.toUpperCase()}</Tag>}
                          >
                            <Paragraph style={{ fontSize: 12, marginBottom: 6 }}>
                              <b>指标槽位：</b>
                              {(p.metrics_slots || []).map((s: any) => s.label).join('、')}
                            </Paragraph>
                            <Paragraph style={{ fontSize: 12, marginBottom: 6 }}>
                              <b>匹配行业：</b>
                              {(p.match_ths_industries || []).join('、') || '通用/自定义'}
                            </Paragraph>
                            <Paragraph style={{ fontSize: 12, marginBottom: 0, color: '#475569' }}>
                              <b>AI 拆解重点：</b>
                              {p.ai_focus}
                            </Paragraph>
                          </Card>
                        </Col>
                      ))}
                    </Row>
                  </Space>
                ),
              },
            ]}
          />
        </Card>
      )}

      <Drawer
        title={
          <Space size={8}>
            <HistoryOutlined style={{ color: '#2563eb' }} />
            <span>老客持仓体检回访对比{followupData?.watchlist_name ? ` · ${followupData.watchlist_name}` : ''}</span>
          </Space>
        }
        width={720}
        open={followupOpen}
        onClose={() => setFollowupOpen(false)}
        extra={
          <Space size={6}>
            <Button
              size="small"
              icon={<CameraOutlined />}
              loading={snapshottingWl}
              onClick={() => handleRecordWatchlistSnapshot(activeFollowupWlId, items.length > 0)}
            >
              存今日体检快照
            </Button>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={followupLoading}
              onClick={() => openWatchlistFollowup(activeFollowupWlId)}
            >
              刷新对比
            </Button>
          </Space>
        }
      >
        {followupLoading ? (
          <div style={{ textAlign: 'center', padding: '48px 0' }}>
            <Spin tip="正在拉取最新实时行情与逻辑证伪账本进行回访对比..." />
          </div>
        ) : !followupData ? (
          <Empty description="暂无回访数据" />
        ) : (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Alert
              type={followupData.snapshot_date ? 'info' : 'warning'}
              showIcon
              message={
                followupData.snapshot_date
                  ? `对比基准：上次体检快照 ${followupData.snapshot_date}（累计已存档 ${followupData.snapshot_count} 期）`
                  : '该档案尚未保存历史体检快照，点击右上角「存今日体检快照」即可建立基准线，下次一键算涨跌幅'
              }
            />

            <Table
              size="small"
              rowKey={(r: any) => `${r.canonical}_${r.code}`}
              pagination={false}
              dataSource={followupData.items || []}
              columns={[
                {
                  title: '标的',
                  dataIndex: 'name',
                  render: (_: any, r: any) => (
                    <div>
                      <Text strong>{r.name}</Text>
                      <div style={{ fontSize: 11, color: '#64748b' }}>{r.code || r.canonical}</div>
                    </div>
                  ),
                },
                {
                  title: '快照价',
                  dataIndex: 'snapshot_price',
                  align: 'right' as const,
                  render: (v: any) => (v != null ? v : '--'),
                },
                {
                  title: '最新价',
                  dataIndex: 'live_price',
                  align: 'right' as const,
                  render: (v: any) => (v != null ? v : '--'),
                },
                {
                  title: '上次至今',
                  dataIndex: 'since_snapshot_pct',
                  align: 'right' as const,
                  render: (v: any) =>
                    v != null ? (
                      <span style={{ color: v >= 0 ? A_UP_COLOR : A_DOWN_COLOR, fontWeight: 600 }}>
                        {fmtPct(v)}
                      </span>
                    ) : (
                      '--'
                    ),
                },
                {
                  title: '异动 / 逻辑状态',
                  dataIndex: 'flag',
                  render: (flag: string, r: any) => {
                    const color =
                      r.thesis_status === 'falsify_triggered'
                        ? 'red'
                        : r.thesis_status === 'target_reached'
                          ? 'green'
                          : flag.includes('涨幅')
                            ? 'volcano'
                            : flag.includes('回撤')
                              ? 'cyan'
                              : 'default';
                    return <Tag color={color}>{flag}</Tag>;
                  },
                },
              ]}
            />

            <Card
              size="small"
              title="1对1 老客自然破冰回访话术（已过合规校验）"
              extra={
                <Button
                  size="small"
                  type="primary"
                  icon={<CopyOutlined />}
                  disabled={!followupCopyDraft}
                  onClick={() => {
                    recordOpsAction({ milestone: 'stock', incrementOutreach: true, label: '复制老客回访话术' });
                    copyTextWithComplianceCheck(followupCopyDraft, '老客持仓回访话术');
                  }}
                >
                  一键复制发微信
                </Button>
              }
            >
              <Input.TextArea
                rows={4}
                value={followupCopyDraft}
                onChange={(e) => setFollowupCopyDraft(e.target.value)}
                style={{ fontSize: 13.5, lineHeight: 1.65 }}
              />
            </Card>
          </Space>
        )}
      </Drawer>
    </Space>
  );
};
