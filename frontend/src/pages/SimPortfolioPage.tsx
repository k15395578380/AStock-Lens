import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  Checkbox,
  Col,
  Empty,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Row,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CameraOutlined,
  CopyOutlined,
  EditOutlined,
  PlusCircleOutlined,
  ReloadOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import { apiFetch, fmtPct } from '../api';
import { useAccessMode } from '../utils/accessMode';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../utils/cardExport';

const { Text } = Typography;
const { TextArea } = Input;

const fmtMoney = (v: number | null | undefined) => {
  if (v == null || Number.isNaN(Number(v))) return '--';
  return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

const pctColor = (v: number | null | undefined) => {
  if (v == null || Number.isNaN(Number(v))) return '#64748B';
  return Number(v) >= 0 ? '#DC2626' : '#059669';
};

/** 纯矢量 SVG 净值对比曲线（模拟盘 vs 沪深300），支持高清长图导出 */
const NavCurveSvg: React.FC<{ curve: any[] }> = ({ curve }) => {
  if (!curve || curve.length === 0) return null;
  const pts = curve.length === 1 ? [curve[0], curve[0]] : curve;
  const allVals = [0];
  pts.forEach((p) => {
    allVals.push(Number(p.cum_pct || 0), Number(p.benchmark_pct || 0));
  });
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const pad = Math.max(0.8, (maxV - minV) * 0.16);
  const yMin = minV - pad;
  const yMax = maxV + pad;
  const ySpan = Math.max(0.1, yMax - yMin);

  const W = 700;
  const H = 180;
  const padL = 44;
  const padR = 54;
  const padT = 14;
  const padB = 22;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xOf = (i: number) => padL + (i / Math.max(1, pts.length - 1)) * plotW;
  const yOf = (v: number) => padT + ((yMax - v) / ySpan) * plotH;

  const simPath = pts
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(Number(p.cum_pct || 0)).toFixed(1)}`)
    .join(' ');
  const benchPath = pts
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(Number(p.benchmark_pct || 0)).toFixed(1)}`)
    .join(' ');

  const last = pts[pts.length - 1];
  const simLast = Number(last.cum_pct || 0);
  const benchLast = Number(last.benchmark_pct || 0);

  return (
    <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 8, padding: '10px 12px', marginBottom: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, flexWrap: 'wrap', gap: 6 }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: '#0F172A' }}>模拟盘累计收益 vs 沪深300（知行合一实盘曲线）</span>
        <Space size={12} style={{ fontSize: 11.5 }}>
          <span>
            <span style={{ display: 'inline-block', width: 10, height: 2.5, background: '#DC2626', marginRight: 4, verticalAlign: 'middle' }} />
            模拟盘 <b className="financial-num" style={{ color: pctColor(simLast) }}>{fmtPct(simLast)}</b>
          </span>
          <span>
            <span style={{ display: 'inline-block', width: 10, height: 2.5, background: '#64748B', marginRight: 4, verticalAlign: 'middle' }} />
            沪深300 <b className="financial-num" style={{ color: pctColor(benchLast) }}>{fmtPct(benchLast)}</b>
          </span>
        </Space>
      </div>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ display: 'block' }}>
        {[yMax, 0, yMin].map((tv, idx) => {
          const y = yOf(tv);
          const isZero = Math.abs(tv) < 0.001;
          return (
            <g key={idx}>
              <line
                x1={padL}
                x2={W - padR}
                y1={y}
                y2={y}
                stroke={isZero ? '#94A3B8' : '#E2E8F0'}
                strokeWidth={isZero ? 1 : 0.8}
                strokeDasharray={isZero ? '4 3' : '2 3'}
              />
              <text x={padL - 6} y={y + 3.5} textAnchor="end" fontSize={9.5} fill="#64748B">
                {tv >= 0 ? `+${tv.toFixed(1)}%` : `${tv.toFixed(1)}%`}
              </text>
            </g>
          );
        })}
        <path d={benchPath} fill="none" stroke="#64748B" strokeWidth={1.6} strokeDasharray="4 3" />
        <path d={simPath} fill="none" stroke="#DC2626" strokeWidth={2.2} strokeLinecap="round" />
        <circle cx={xOf(pts.length - 1)} cy={yOf(simLast)} r={3.2} fill="#DC2626" />
        <text x={W - padR + 6} y={Math.max(padT + 8, Math.min(H - padB, yOf(simLast) + 3))} fontSize={10} fontWeight="700" fill="#DC2626">
          {simLast >= 0 ? `+${simLast.toFixed(2)}%` : `${simLast.toFixed(2)}%`}
        </text>
        <text x={padL} y={H - 5} fontSize={9.5} fill="#64748B">{pts[0].date}</text>
        <text x={W - padR} y={H - 5} textAnchor="end" fontSize={9.5} fill="#64748B">{last.date}</text>
      </svg>
    </div>
  );
};

export const SimPortfolioPage: React.FC = () => {
  const { isClientView } = useAccessMode();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [exporting, setExporting] = useState(false);

  // 下单表单状态
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [code, setCode] = useState('');
  const [quoteName, setQuoteName] = useState('');
  const [price, setPrice] = useState<number | null>(null);
  const [shares, setShares] = useState<number>(1000);
  const [reason, setReason] = useState('');
  const [syncThesis, setSyncThesis] = useState<boolean>(true);
  const [falsifyPrice, setFalsifyPrice] = useState<number | null>(null);
  const [targetPrice, setTargetPrice] = useState<number | null>(null);
  const [falsifyTriggers, setFalsifyTriggers] = useState<string>('');

  // 策略宣言编辑弹窗
  const [editOpen, setEditOpen] = useState(false);
  const [accName, setAccName] = useState('');
  const [accPhilosophy, setAccPhilosophy] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch('/api/sim-portfolio');
      setData(res);
      setAccName(res?.account?.name || '');
      setAccPhilosophy(res?.account?.philosophy || '');
    } catch (e: any) {
      message.error(e.message || '加载模拟盘失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleFetchQuote = async () => {
    const c = code.trim();
    if (!c) return;
    try {
      const res = await apiFetch(`/api/sim-portfolio/quote?code=${encodeURIComponent(c)}`);
      const q = res?.quote;
      if (q) {
        setCode(q.code);
        setQuoteName(q.name || '');
        if (q.price != null) setPrice(Number(q.price));
      }
    } catch (e: any) {
      message.warning(e.message || '查询现价失败');
    }
  };

  const handleSubmitTrade = async () => {
    if (!code.trim()) {
      message.warning('请输入 6 位股票或 ETF 代码');
      return;
    }
    if (!shares || shares <= 0 || shares % 100 !== 0) {
      message.warning('股数必须为 100 的正整数倍');
      return;
    }
    if (!reason.trim()) {
      message.warning('请填写调仓理由（知行合一要求每笔操作有据可查）');
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiFetch('/api/sim-portfolio/trade', {
        method: 'POST',
        body: JSON.stringify({
          side,
          code: code.trim(),
          name: quoteName.trim(),
          price,
          shares,
          reason: reason.trim(),
          ...(side === 'BUY'
            ? {
                sync_thesis: syncThesis,
                falsify_price: falsifyPrice,
                target_price: targetPrice,
                falsify_triggers: falsifyTriggers.trim(),
              }
            : {}),
        }),
      });
      setData(res);
      setReason('');
      if (side === 'BUY') {
        setFalsifyPrice(null);
        setTargetPrice(null);
        setFalsifyTriggers('');
      }
      message.success(
        side === 'BUY' && syncThesis
          ? '买入已入账，并已同步写入逻辑证伪账本（盘中自动盯价告警）'
          : `${side === 'BUY' ? '买入' : '卖出'}成交记录已入账`,
      );
    } catch (e: any) {
      message.error(e.message || '下单失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickFill = (pos: any, targetSide: 'BUY' | 'SELL') => {
    setSide(targetSide);
    setCode(pos.code);
    setQuoteName(pos.name);
    setPrice(pos.price);
    setShares(targetSide === 'SELL' ? Math.max(100, pos.available_shares || pos.shares) : 1000);
  };

  const handleSaveAccount = async () => {
    try {
      const res = await apiFetch('/api/sim-portfolio/account', {
        method: 'PUT',
        body: JSON.stringify({ name: accName, philosophy: accPhilosophy }),
      });
      setData(res);
      setEditOpen(false);
      message.success('账户名称与策略宣言已更新');
    } catch (e: any) {
      message.error(e.message || '保存失败');
    }
  };

  const handleResetAccount = async () => {
    try {
      const res = await apiFetch('/api/sim-portfolio/reset', {
        method: 'POST',
        body: JSON.stringify({ initial_cash: 1000000 }),
      });
      setData(res);
      message.success('模拟盘已重置为 100 万初始资金');
    } catch (e: any) {
      message.error(e.message || '重置失败');
    }
  };

  const handleExportPng = async () => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        elementId: 'sim-portfolio-client-card',
        filename: `模拟盘实盘跟踪_${data?.updated_at?.slice(0, 10) || 'latest'}.png`,
        copyToClipboard: true,
        cardLabel: '知行合一公开模拟盘跟踪卡',
        fixedWidth: 760,
        scale: 2,
      });
    } finally {
      setExporting(false);
    }
  };

  const acc = data?.account || {};
  const positions: any[] = data?.positions || [];
  const trades: any[] = data?.trades || [];
  const navCurve: any[] = data?.nav_curve || [];

  const quickCalcBuyShares = (fraction: number) => {
    const px = Number(price || 0);
    const cash = Number(acc.cash || 0);
    if (px <= 0 || cash <= 0) return;
    const raw = Math.floor((cash * fraction) / (px * 1.0005) / 100) * 100;
    if (raw >= 100) setShares(raw);
  };

  if (loading && !data) {
    return (
      <div style={{ textAlign: 'center', padding: '90px 0' }}>
        <Spin size="large" tip="加载知行合一模拟盘..." />
      </div>
    );
  }

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {/* 顶部操作栏 */}
      <Card size="small">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div>
            <Space size={8} align="center">
              <Text strong style={{ fontSize: 16 }}>{acc.name || '知行合一 · 公开模拟盘'}</Text>
              <Tag color="blue" style={{ margin: 0 }}>基准：沪深300</Tag>
              {!isClientView && (
                <Button size="small" icon={<EditOutlined />} onClick={() => setEditOpen(true)}>修改宣言</Button>
              )}
            </Space>
            <div style={{ fontSize: 12.5, color: '#64748B', marginTop: 4 }}>
              策略思路：{acc.philosophy || '--'}
            </div>
          </div>
          <Space size={8} wrap>
            <Button icon={<ReloadOutlined />} onClick={loadData} loading={loading}>刷新现价</Button>
            {!isClientView && (
              <>
                <Button
                  icon={<CopyOutlined />}
                  onClick={() => copyTextWithComplianceCheck(data?.wechat_report || '', '模拟盘实盘汇报')}
                >
                  复制对客汇报
                </Button>
                <Button type="primary" icon={<CameraOutlined />} loading={exporting} onClick={handleExportPng}>
                  导出实盘跟踪长卡
                </Button>
                <Popconfirm
                  title="确定清空持仓与交割记录，重置为 100 万初始资金吗？"
                  onConfirm={handleResetAccount}
                  okText="确认重置"
                  cancelText="取消"
                >
                  <Button danger size="small">重置账户</Button>
                </Popconfirm>
              </>
            )}
          </Space>
        </div>
      </Card>

      {/* 4 张核心 KPI 卡 */}
      <Row gutter={12}>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <div style={{ fontSize: 12, color: '#64748B' }}>总资产 / 单位净值</div>
            <div className="financial-num" style={{ fontSize: 20, fontWeight: 800, color: '#0F172A', marginTop: 4 }}>
              ¥{fmtMoney(acc.total_assets)}
            </div>
            <div style={{ fontSize: 12, color: '#475569', marginTop: 3 }}>
              净值 <b className="financial-num">{Number(acc.nav || 1).toFixed(4)}</b> · 当日浮盈{' '}
              <b className="financial-num" style={{ color: pctColor(acc.today_float_pnl) }}>
                {acc.today_float_pnl >= 0 ? '+' : ''}{fmtMoney(acc.today_float_pnl)}
              </b>
            </div>
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <div style={{ fontSize: 12, color: '#64748B' }}>累计收益 vs 沪深300</div>
            <div className="financial-num" style={{ fontSize: 20, fontWeight: 800, color: pctColor(acc.cum_pct), marginTop: 4 }}>
              {fmtPct(acc.cum_pct)}
            </div>
            <div style={{ fontSize: 12, color: '#475569', marginTop: 3 }}>
              沪深300 <b className="financial-num">{fmtPct(acc.benchmark_pct)}</b> · 超额{' '}
              <b className="financial-num" style={{ color: pctColor(acc.alpha_pct) }}>{fmtPct(acc.alpha_pct)}</b>
            </div>
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <div style={{ fontSize: 12, color: '#64748B' }}>当前仓位 / 可用现金</div>
            <div className="financial-num" style={{ fontSize: 20, fontWeight: 800, color: '#1D4ED8', marginTop: 4 }}>
              {acc.position_pct ?? 0}%
            </div>
            <div style={{ fontSize: 12, color: '#475569', marginTop: 3 }}>
              可用现金 <b className="financial-num">¥{fmtMoney(acc.cash)}</b>
            </div>
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <div style={{ fontSize: 12, color: '#64748B' }}>已平仓胜率 / 最大回撤</div>
            <div className="financial-num" style={{ fontSize: 20, fontWeight: 800, color: '#0F172A', marginTop: 4 }}>
              {acc.win_rate_pct != null ? `${acc.win_rate_pct}%` : '暂无平仓'}
            </div>
            <div style={{ fontSize: 12, color: '#475569', marginTop: 3 }}>
              最大回撤 <b className="financial-num" style={{ color: '#059669' }}>{acc.max_drawdown_pct ?? 0}%</b> · 累计佣金 ¥{fmtMoney(acc.total_fees)}
            </div>
          </Card>
        </Col>
      </Row>

      {/* 知行合一调仓下单面板（仅主理人可见）+ 净值曲线长卡 */}
      <Row gutter={14}>
        {!isClientView && (
        <Col xs={24} lg={9}>
          <Card size="small" title={<Space><SwapOutlined /><span>模拟下单 / 调仓记账（A股 T+1 规则）</span></Space>}>
            <Space direction="vertical" size={10} style={{ width: '100%' }}>
              <Radio.Group value={side} onChange={(e) => setSide(e.target.value)} buttonStyle="solid" style={{ width: '100%' }}>
                <Radio.Button value="BUY" style={{ width: '50%', textAlign: 'center' }}>买入开仓 / 加仓</Radio.Button>
                <Radio.Button value="SELL" style={{ width: '50%', textAlign: 'center' }}>卖出减仓 / 清仓</Radio.Button>
              </Radio.Group>

              <Space.Compact style={{ width: '100%' }}>
                <Input
                  placeholder="6位股票或ETF代码（如 600900 / 510300）"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  onPressEnter={handleFetchQuote}
                />
                <Button onClick={handleFetchQuote}>查现价</Button>
              </Space.Compact>

              {quoteName && (
                <div style={{ fontSize: 12, color: '#1D4ED8', fontWeight: 600 }}>
                  已识别标的：{quoteName}（{code}）
                </div>
              )}

              <Row gutter={8}>
                <Col span={12}>
                  <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>委托价格（元，留空取现价）</div>
                  <InputNumber
                    style={{ width: '100%' }}
                    min={0.01}
                    step={0.01}
                    value={price}
                    onChange={(v) => setPrice(v)}
                    placeholder="自动取最新价"
                  />
                </Col>
                <Col span={12}>
                  <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>委托数量（100股整数倍）</div>
                  <InputNumber
                    style={{ width: '100%' }}
                    min={100}
                    step={100}
                    value={shares}
                    onChange={(v) => setShares(Number(v || 100))}
                  />
                </Col>
              </Row>

              {side === 'BUY' && (
                <Space size={6} wrap>
                  <span style={{ fontSize: 11.5, color: '#64748B' }}>快捷仓位：</span>
                  <Button size="small" onClick={() => quickCalcBuyShares(0.1)}>1/10仓</Button>
                  <Button size="small" onClick={() => quickCalcBuyShares(0.2)}>1/5仓</Button>
                  <Button size="small" onClick={() => quickCalcBuyShares(0.25)}>1/4仓</Button>
                  <Button size="small" onClick={() => quickCalcBuyShares(0.5)}>半仓</Button>
                </Space>
              )}

              <div>
                <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>
                  调仓理由（必填，知行合一核心记录）
                </div>
                <TextArea
                  rows={2}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="例：对照周报高股息打底思路，回调缩量低吸，跌破10日线或基本面证伪止损"
                />
              </div>

              {side === 'BUY' && (
                <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 8, padding: '8px 10px' }}>
                  <Checkbox checked={syncThesis} onChange={(e) => setSyncThesis(e.target.checked)} style={{ fontSize: 12, fontWeight: 600 }}>
                    同步写入「逻辑证伪账本」（盘中自动 P1 盯价预警）
                  </Checkbox>
                  {syncThesis && (
                    <Space direction="vertical" size={6} style={{ width: '100%', marginTop: 8 }}>
                      <Row gutter={8}>
                        <Col span={12}>
                          <InputNumber
                            size="small"
                            style={{ width: '100%' }}
                            min={0.01}
                            step={0.1}
                            value={falsifyPrice}
                            onChange={(v) => setFalsifyPrice(v)}
                            placeholder="证伪观察价（选填）"
                          />
                        </Col>
                        <Col span={12}>
                          <InputNumber
                            size="small"
                            style={{ width: '100%' }}
                            min={0.01}
                            step={0.1}
                            value={targetPrice}
                            onChange={(v) => setTargetPrice(v)}
                            placeholder="目标观察价（选填）"
                          />
                        </Col>
                      </Row>
                      <Input
                        size="small"
                        value={falsifyTriggers}
                        onChange={(e) => setFalsifyTriggers(e.target.value)}
                        placeholder="硬性基本面证伪条件（选填，如：季报增速跌破10%）"
                      />
                    </Space>
                  )}
                </div>
              )}

              <Button
                type="primary"
                danger={side === 'BUY'}
                block
                icon={<PlusCircleOutlined />}
                loading={submitting}
                onClick={handleSubmitTrade}
              >
                确认{side === 'BUY' ? '模拟买入' : '模拟卖出'}
              </Button>
            </Space>
          </Card>
        </Col>
        )}

        <Col xs={24} lg={isClientView ? 24 : 15}>
          {/* 可导出对客实盘长卡容器 */}
          <div
            id="sim-portfolio-client-card"
            style={{
              background: '#FFFFFF',
              border: '1px solid #DCE3EE',
              borderRadius: 12,
              padding: 16,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <div>
                <div style={{ fontSize: 16, fontWeight: 800, color: '#0F172A' }}>{acc.name || '知行合一 · 公开模拟盘'}</div>
                <div style={{ fontSize: 11.5, color: '#64748B' }}>实盘公开透明跟踪 · 知行合一验证</div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div className="financial-num" style={{ fontSize: 18, fontWeight: 800, color: pctColor(acc.cum_pct) }}>
                  累计 {fmtPct(acc.cum_pct)}
                </div>
                <div style={{ fontSize: 11, color: '#64748B' }}>
                  较沪深300超额 <b style={{ color: pctColor(acc.alpha_pct) }}>{fmtPct(acc.alpha_pct)}</b>
                </div>
              </div>
            </div>

            <NavCurveSvg curve={navCurve} />

            <div style={{ fontSize: 13, fontWeight: 700, color: '#0F172A', marginBottom: 6 }}>
              当前持仓明细（仓位 {acc.position_pct ?? 0}%）
            </div>
            {positions.length === 0 ? (
              <Empty description="当前空仓观望，可在左侧录入首笔建仓" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Table
                size="small"
                pagination={false}
                rowKey="id"
                dataSource={positions}
                scroll={{ x: 640 }}
                columns={[
                  {
                    title: '标的',
                    render: (_: any, r: any) => (
                      <div>
                        <Space size={4} wrap>
                          <b>{r.name}</b>
                          <span style={{ color: '#64748B', fontSize: 11 }}>{r.code}</span>
                          {r.thesis_status === 'falsify_triggered' && (
                            <Tag color="error" bordered={false} style={{ fontSize: 10.5, marginInlineEnd: 0 }}>⚠️ 触发证伪</Tag>
                          )}
                          {r.thesis_status === 'target_reached' && (
                            <Tag color="success" bordered={false} style={{ fontSize: 10.5, marginInlineEnd: 0 }}>🎯 触及目标</Tag>
                          )}
                          {r.thesis_status === 'tracking' && (r.falsify_price || r.target_price) && (
                            <Tag color="blue" bordered={false} style={{ fontSize: 10.5, marginInlineEnd: 0 }}>
                              盯价 {r.falsify_price ?? '--'}/{r.target_price ?? '--'}
                            </Tag>
                          )}
                        </Space>
                        {r.thesis && <div style={{ fontSize: 11, color: '#64748B' }}>{r.thesis}</div>}
                      </div>
                    ),
                  },
                  {
                    title: '持仓/可卖',
                    align: 'right',
                    render: (_: any, r: any) => (
                      <span className="financial-num">{r.shares} / {r.available_shares}</span>
                    ),
                  },
                  {
                    title: '现价 / 成本',
                    align: 'right',
                    render: (_: any, r: any) => (
                      <span className="financial-num">
                        {r.price} / <span style={{ color: '#64748B' }}>{r.avg_cost}</span>
                      </span>
                    ),
                  },
                  {
                    title: '仓位',
                    align: 'right',
                    render: (_: any, r: any) => <span className="financial-num">{r.weight_pct}%</span>,
                  },
                  {
                    title: '浮动盈亏',
                    align: 'right',
                    render: (_: any, r: any) => (
                      <span className="financial-num" style={{ color: pctColor(r.pnl), fontWeight: 700 }}>
                        {r.pnl >= 0 ? '+' : ''}{fmtMoney(r.pnl)} ({fmtPct(r.pnl_pct)})
                      </span>
                    ),
                  },
                  ...(!isClientView
                    ? [
                        {
                          title: '快捷',
                          render: (_: any, r: any) => (
                            <Space size={4}>
                              <Button size="small" onClick={() => handleQuickFill(r, 'BUY')}>加</Button>
                              <Button size="small" danger disabled={r.available_shares <= 0} onClick={() => handleQuickFill(r, 'SELL')}>卖</Button>
                            </Space>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
            )}
          </div>
        </Col>
      </Row>

      {/* 历史交割记录（带调仓理由） */}
      <Card size="small" title={`知行合一调仓交割记录（共 ${trades.length} 笔）`}>
        <Table
          size="small"
          rowKey="id"
          dataSource={trades}
          pagination={{ pageSize: 10 }}
          scroll={{ x: 760 }}
          columns={[
            { title: '时间', dataIndex: 'executed_at', width: 135 },
            {
              title: '方向',
              dataIndex: 'side',
              width: 72,
              render: (v: string) => <Tag color={v === 'BUY' ? 'red' : 'green'}>{v === 'BUY' ? '买入' : '卖出'}</Tag>,
            },
            {
              title: '标的',
              width: 140,
              render: (_: any, r: any) => <span><b>{r.name}</b> ({r.code})</span>,
            },
            { title: '成交价', dataIndex: 'price', align: 'right', width: 85 },
            { title: '数量', dataIndex: 'shares', align: 'right', width: 80 },
            {
              title: '成交额 / 手续费',
              align: 'right',
              width: 145,
              render: (_: any, r: any) => <span className="financial-num">¥{fmtMoney(r.amount)} / ¥{r.fee}</span>,
            },
            {
              title: '已实现盈亏',
              align: 'right',
              width: 110,
              render: (_: any, r: any) =>
                r.realized_pnl == null ? (
                  <span style={{ color: '#94A3B8' }}>--</span>
                ) : (
                  <span className="financial-num" style={{ color: pctColor(r.realized_pnl), fontWeight: 700 }}>
                    {r.realized_pnl >= 0 ? '+' : ''}{fmtMoney(r.realized_pnl)}
                  </span>
                ),
            },
            { title: '调仓理由（知行合一）', dataIndex: 'reason' },
          ]}
        />
      </Card>

      <Modal
        title="修改模拟盘名称与策略宣言"
        open={editOpen}
        onOk={handleSaveAccount}
        onCancel={() => setEditOpen(false)}
        okText="保存"
        cancelText="取消"
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div>
            <div style={{ fontSize: 12, color: '#64748B', marginBottom: 4 }}>模拟盘名称</div>
            <Input value={accName} onChange={(e) => setAccName(e.target.value)} />
          </div>
          <div>
            <div style={{ fontSize: 12, color: '#64748B', marginBottom: 4 }}>核心策略宣言（会同步展示在对客汇报中）</div>
            <TextArea rows={3} value={accPhilosophy} onChange={(e) => setAccPhilosophy(e.target.value)} />
          </div>
        </Space>
      </Modal>
    </Space>
  );
};
