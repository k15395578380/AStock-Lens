import React, { useMemo } from 'react';
import { Alert, Card, Col, Empty, Row, Space, Table, Tabs, Tag, Tooltip, Typography } from 'antd';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, fmtPct, pctColor } from '../../api';

const { Text } = Typography;

interface PeriodicMetricsPanelProps {
  data: any;
}

const CHART_COLORS = ['#1D4ED8', '#DC2626', '#D97706', '#059669', '#7C3AED'];

export const PeriodicMetricsPanel: React.FC<PeriodicMetricsPanelProps> = ({ data }) => {
  const granularity: string = data?.granularity || 'weekly';
  const bounds = data?.bounds || {};
  const indices: any[] = data?.indices || [];
  const crossAssets: any[] = data?.cross_assets || [];
  const indexChart = data?.index_chart || {};
  const attribution = data?.attribution || {};
  const macro = data?.macro || {};
  const erp = macro.erp || {};
  const liq = macro.liquidity || {};
  const cyc = macro.cycle || {};
  const transmission: any[] = macro.transmission_matrix || [];
  const turnover = data?.turnover || {};
  const industries = data?.industries || {};
  const upcomingCal: any[] = data?.upcoming_calendar || [];
  const weeklyRhythm: any[] = data?.weekly_rhythm || [];
  const ipoDigest = data?.ipo_digest || {};
  const annualQuarters: any[] = data?.annual_quarters || [];
  const annualMatrix = data?.annual_matrix || {};
  const annualRoadmap: any[] = data?.annual_roadmap || [];
  const thesesBrief: any[] = data?.theses_brief || [];

  const chartOption = useMemo(() => {
    const dates: string[] = indexChart.dates || [];
    const seriesList: any[] = indexChart.series || [];
    return {
      tooltip: {
        trigger: 'axis',
        valueFormatter: (val: any) => (val == null ? '--' : `${Number(val) >= 0 ? '+' : ''}${Number(val).toFixed(2)}%`),
      },
      legend: {
        top: 0,
        textStyle: { fontSize: 11.5, color: '#475569' },
      },
      grid: { left: 46, right: 16, top: 32, bottom: 26 },
      xAxis: {
        type: 'category',
        data: dates.map((d) => (d.length >= 10 ? d.slice(5) : d)),
        axisLabel: { fontSize: 11, color: '#64748B' },
        axisLine: { lineStyle: { color: '#E2E8F0' } },
      },
      yAxis: {
        type: 'value',
        axisLabel: { fontSize: 11, color: '#64748B', formatter: '{value}%' },
        splitLine: { lineStyle: { color: '#F1F5F9', type: 'dashed' } },
      },
      series: seriesList.map((s, idx) => ({
        name: s.name,
        type: 'line',
        showSymbol: false,
        smooth: true,
        lineStyle: { width: idx === 0 ? 2.4 : 1.6 },
        itemStyle: { color: CHART_COLORS[idx % CHART_COLORS.length] },
        data: s.data || [],
      })),
    };
  }, [indexChart]);

  const indColumns = [
    {
      title: '同花顺行业',
      dataIndex: 'name',
      key: 'name',
      render: (v: string, r: any) => (
        <Space size={4}>
          <Text strong style={{ fontSize: 12.5 }}>{v}</Text>
          {r.l1_name && <Tag style={{ fontSize: 10.5, margin: 0 }}>{r.l1_name}</Tag>}
        </Space>
      ),
    },
    {
      title: '区间复利',
      dataIndex: 'period_pct',
      key: 'period_pct',
      align: 'right' as const,
      render: (v: number) => (
        <Text className="financial-num" strong style={{ color: pctColor(v) }}>
          {fmtPct(v)}
        </Text>
      ),
    },
    {
      title: '日均拥挤度',
      dataIndex: 'avg_crowding_pct',
      key: 'avg_crowding_pct',
      align: 'right' as const,
      render: (v: number | null) => <Text className="financial-num">{v != null ? `${v.toFixed(2)}%` : '--'}</Text>,
    },
    {
      title: '主力净流(亿)',
      dataIndex: 'sum_net_inflow_yi',
      key: 'sum_net_inflow_yi',
      align: 'right' as const,
      render: (v: number | null) =>
        v != null ? (
          <Text className="financial-num" style={{ color: v >= 0 ? A_UP_COLOR : A_DOWN_COLOR }}>
            {v >= 0 ? '+' : ''}
            {v.toFixed(1)}
          </Text>
        ) : (
          '--'
        ),
    },
  ];

  const macroCards = [
    {
      label: '沪深300 ERP 赔率',
      value: erp.erp_pct != null ? `${erp.erp_pct}%` : '--',
      sub: erp.erp_percentile_5y != null ? `近5年 ${erp.erp_percentile_5y}% 分位 · PE ${erp.hs300_pe ?? '--'}x` : '待同步',
      highlight: erp.erp_percentile_5y != null && erp.erp_percentile_5y >= 65 ? A_UP_COLOR : '#0F172A',
      tip: '股权风险溢价 = 100/沪深300滚动PE - 10Y中债收益率，分位越高权益赔率越优',
    },
    {
      label: '中债曲线与汇率',
      value: erp.cn10y_yield != null ? `10Y ${erp.cn10y_yield}%` : '--',
      sub: `10Y-2Y ${erp.cn_10y_2y_spread_bp ?? '--'}bp · USD/CNY ${erp.usd_cny ?? '--'}`,
      highlight: '#0F172A',
      tip: '中债 10Y-2Y 期限利差走陡反映复苏预期，汇率反映外部流动性约束',
    },
    {
      label: '美债 10Y & 中美利差',
      value: erp.us10y_yield != null ? `${erp.us10y_yield}%` : '--',
      sub: `中美利差 ${erp.cn_us_spread_bp ?? '--'}bp${erp.us10y_5d_bp != null ? ` · 5日${erp.us10y_5d_bp >= 0 ? '+' : ''}${erp.us10y_5d_bp}bp` : ''}`,
      highlight: erp.us10y_yield != null && erp.us10y_yield >= 4.5 ? A_DOWN_COLOR : '#0F172A',
      tip: '10Y美债是全球成长股估值锚，关注周度BP变动',
    },
    {
      label: '制造业 PMI（3月斜率）',
      value: cyc.mfg_pmi != null ? `${cyc.mfg_pmi}` : '--',
      sub: `3月斜率 ${cyc.pmi_3m_slope != null ? `${cyc.pmi_3m_slope >= 0 ? '+' : ''}${cyc.pmi_3m_slope}` : '--'} · 出口 ${cyc.exports_yoy ?? '--'}%${cyc.exports_surprise != null ? `(预期差${cyc.exports_surprise >= 0 ? '+' : ''}${cyc.exports_surprise})` : ''}`,
      highlight: cyc.pmi_3m_slope != null ? (cyc.pmi_3m_slope >= 0 ? A_UP_COLOR : A_DOWN_COLOR) : '#0F172A',
      tip: '二阶导斜率与出口实际-预期差决定周期景气方向',
    },
    {
      label: 'M1-M2 剪刀差（信用活化）',
      value: liq.m1_m2_scissors != null ? `${liq.m1_m2_scissors > 0 ? '+' : ''}${liq.m1_m2_scissors}%` : '--',
      sub: `3月变化 ${liq.m1_m2_3m_slope != null ? `${liq.m1_m2_3m_slope >= 0 ? '+' : ''}${liq.m1_m2_3m_slope}pct` : '--'} · M1 ${liq.m1_yoy ?? '--'}%`,
      highlight: liq.m1_m2_3m_slope != null && liq.m1_m2_3m_slope > 0 ? '#1D4ED8' : '#475569',
      tip: 'M1-M2 剪刀差收窄往往领先 A 股盈利周期 1~2 个季度',
    },
    {
      label: 'PPI-CPI 与两市融资',
      value: cyc.ppi_cpi_scissors != null ? `${cyc.ppi_cpi_scissors > 0 ? '+' : ''}${cyc.ppi_cpi_scissors}%` : '--',
      sub: `融资 ${liq.margin_balance_yi ?? '--'}亿${liq.margin_5d_diff_yi != null ? `(5日${liq.margin_5d_diff_yi >= 0 ? '+' : ''}${liq.margin_5d_diff_yi})` : ''}`,
      highlight: '#0F172A',
      tip: 'PPI-CPI 剪刀差衡量上下游利润分配；两市融资余额衡量场内杠杆风险偏好',
    },
  ];

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {/* 1. 核心宽基区间表现 + 全球大类资产 + EPS/PE 归因 + 归一化走势 */}
      <Card
        size="small"
        title={
          <Space size={8} wrap>
            <span>核心宽基回顾与驱动归因</span>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {bounds.review_label || `${data?.period_start} ~ ${data?.period_end}`}
            </Text>
          </Space>
        }
        extra={
          turnover.avg_turnover_yi ? (
            <Tag color="blue" style={{ margin: 0 }}>
              日均成交 {turnover.avg_turnover_yi} 亿
              {turnover.diff_pct != null ? ` (${turnover.diff_pct >= 0 ? '+' : ''}${turnover.diff_pct}%)` : ''}
            </Tag>
          ) : null
        }
      >
        <Row gutter={[8, 8]} style={{ marginBottom: 10 }}>
          {indices.map((idx) => (
            <Col key={idx.symbol} xs={12} sm={8} style={{ flex: '1 1 18%' }}>
              <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 8, padding: '8px 10px' }}>
                <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 2 }}>{idx.name}</div>
                <div className="financial-num" style={{ fontSize: 15.5, fontWeight: 700, color: pctColor(idx.period_pct) }}>
                  {fmtPct(idx.period_pct)}
                </div>
                <div style={{ fontSize: 11, color: '#94A3B8', marginTop: 2 }}>
                  收 {idx.end_close} · 回撤 {idx.max_drawdown_pct}%
                </div>
              </div>
            </Col>
          ))}
        </Row>

        {crossAssets.length > 0 && (
          <div
            style={{
              marginBottom: 10,
              padding: '7px 10px',
              background: '#F8FAFC',
              border: '1px solid #E2E8F0',
              borderRadius: 6,
            }}
          >
            <div style={{ fontSize: 11.5, fontWeight: 600, color: '#475569', marginBottom: 6 }}>
              全球大类资产同期坐标（CNY 场内 ETF 口径）
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {crossAssets.map((a) => (
                <div
                  key={a.symbol}
                  style={{
                    flex: '1 1 18%',
                    minWidth: 92,
                    background: '#FFFFFF',
                    border: '1px solid #E2E8F0',
                    borderRadius: 6,
                    padding: '5px 8px',
                  }}
                >
                  <div style={{ fontSize: 11, color: '#64748B' }}>{a.name}</div>
                  <div className="financial-num" style={{ fontSize: 13.5, fontWeight: 700, color: pctColor(a.period_pct) }}>
                    {fmtPct(a.period_pct)}
                  </div>
                  <div style={{ fontSize: 10.5, color: '#94A3B8' }}>回撤 {a.max_drawdown_pct}%</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {attribution.available && (
          <div
            style={{
              marginBottom: 10,
              padding: '7px 10px',
              background: '#EFF6FF',
              border: '1px solid #BFDBFE',
              borderRadius: 6,
              fontSize: 12,
              color: '#1E3A8A',
            }}
          >
            <b>沪深300 涨跌归因拆解：</b>
            区间 {fmtPct(attribution.total_pct)} = <b>估值 PE 贡献 {fmtPct(attribution.pe_contribution_pct)}</b>（{attribution.start_pe}x→{attribution.end_pe}x） +{' '}
            <b>盈利 EPS 贡献 {fmtPct(attribution.eps_contribution_pct)}</b>（{attribution.driver_label}）
          </div>
        )}

        {(indexChart.dates || []).length >= 2 ? (
          <ReactEChart option={chartOption} style={{ height: 210 }} notMerge />
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="区间行情曲线积累中" />
        )}

        {data?.etf_note && (
          <div style={{ marginTop: 8, fontSize: 12, color: '#475569', background: '#F8FAFC', padding: '6px 10px', borderRadius: 6 }}>
            <Text strong style={{ fontSize: 12 }}>宽基 ETF 资金：</Text>
            {data.etf_note}
          </div>
        )}
      </Card>

      {/* 2. 6 维宏观二阶导 + 风格传导映射表 */}
      <Card
        size="small"
        title={
          <Space size={8} wrap>
            <span>6 维宏观二阶导与风格传导引擎</span>
            {macro.regime_label && (
              <Tag color="geekblue" style={{ margin: 0, fontWeight: 600 }}>
                {macro.regime_label}
              </Tag>
            )}
            {(macro.data_quality?.stale_count || 0) > 0 && (
              <Tag color="orange" style={{ margin: 0 }}>
                {macro.data_quality.stale_count} 项滞后
              </Tag>
            )}
          </Space>
        }
      >
        {(macro.data_quality?.stale_count || 0) > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 10, fontSize: 12, padding: '6px 10px' }}
            message={`部分宏观指标滞后于截止日：${(macro.data_quality.stale_indicators || []).map((s: any) => `${s.label}(${s.latest_period || s.latest_date || '缺失'})`).join('、')}，建议点击上方「同步宏观与 ERP」更新。`}
          />
        )}
        <Row gutter={[8, 8]} style={{ marginBottom: 12 }}>
          {macroCards.map((c) => (
            <Col key={c.label} xs={12} sm={8}>
              <Tooltip title={c.tip}>
                <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 8, padding: '8px 10px', height: '100%' }}>
                  <div style={{ fontSize: 11.5, color: '#64748B' }}>{c.label}</div>
                  <div className="financial-num" style={{ fontSize: 15, fontWeight: 700, color: c.highlight, marginTop: 3 }}>
                    {c.value}
                  </div>
                  <div style={{ fontSize: 11, color: '#64748B', marginTop: 2 }}>{c.sub}</div>
                </div>
              </Tooltip>
            </Col>
          ))}
        </Row>

        {transmission.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <Text strong style={{ fontSize: 12, color: '#334155' }}>宏观象限 → 资产与风格确定性传导表</Text>
            {transmission.map((t) => {
              const isFav = String(t.stance || '').includes('占优') || String(t.stance || '').includes('转暖');
              const isWeak = String(t.stance || '').includes('承压') || String(t.stance || '').includes('偏弱');
              return (
                <div
                  key={t.bucket}
                  style={{
                    background: '#F8FAFC',
                    border: '1px solid #E2E8F0',
                    borderRadius: 6,
                    padding: '7px 10px',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
                    <Text strong style={{ fontSize: 12.5 }}>{t.bucket}</Text>
                    <Tag color={isFav ? 'red' : isWeak ? 'green' : 'default'} style={{ margin: 0 }}>
                      {t.stance}
                    </Tag>
                  </div>
                  <div style={{ color: '#475569', lineHeight: 1.5 }}>{t.macro_driver}</div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {/* 3. 同花顺 90 行业区间复利排名与拥挤度 */}
      <Card
        size="small"
        title={
          <Space size={8} wrap>
            <span>同花顺 90 行业区间复利与拥挤度（本地台账）</span>
            {industries.coverage_ratio != null && (
              <Tag color={industries.coverage_tier === 'full' ? 'green' : industries.coverage_tier === 'high' ? 'blue' : 'orange'} style={{ margin: 0 }}>
                覆盖率 {Math.round(Number(industries.coverage_ratio) * 100)}%
              </Tag>
            )}
          </Space>
        }
      >
        {industries.source_note && (
          <Alert
            type={industries.coverage_tier === 'full' ? 'info' : 'warning'}
            showIcon
            message={industries.source_note}
            style={{ marginBottom: industries.can_rank === false ? 0 : 10, fontSize: 12, padding: '6px 10px' }}
          />
        )}
        {industries.can_rank === false ? null : (
          <Tabs
            size="small"
            items={[
              {
                key: 'top',
                label: `领涨前排 (${(industries.top || []).length})`,
                children: (
                  <Table size="small" pagination={false} rowKey="name" columns={indColumns} dataSource={industries.top || []} />
                ),
              },
              {
                key: 'bottom',
                label: `回调靠前 (${(industries.bottom || []).length})`,
                children: (
                  <Table size="small" pagination={false} rowKey="name" columns={indColumns} dataSource={industries.bottom || []} />
                ),
              },
              {
                key: 'crowding',
                label: `成交拥挤度 (${(industries.crowding_top || []).length})`,
                children: (
                  <Table size="small" pagination={false} rowKey="name" columns={indColumns} dataSource={industries.crowding_top || []} />
                ),
              },
            ]}
          />
        )}
      </Card>

      {/* 4A. 周报专属：上周逐日节奏表 + 下周打新雷达 */}
      {granularity === 'weekly' && (weeklyRhythm.length > 0 || ipoDigest.available) && (
        <Card size="small" title="上周逐日节奏与下周打新雷达">
          {weeklyRhythm.length > 0 && (
            <Table
              size="small"
              pagination={false}
              rowKey="date"
              style={{ marginBottom: ipoDigest.available ? 10 : 0 }}
              dataSource={weeklyRhythm}
              columns={[
                {
                  title: '交易日',
                  dataIndex: 'weekday',
                  key: 'weekday',
                  render: (v: string, r: any) => (
                    <Text style={{ fontSize: 12 }}>
                      {v} <Text type="secondary" style={{ fontSize: 11 }}>({String(r.date || '').slice(5)})</Text>
                    </Text>
                  ),
                },
                {
                  title: '上证',
                  dataIndex: 'sh_pct',
                  key: 'sh_pct',
                  align: 'right' as const,
                  render: (v: number | null) =>
                    v != null ? <Text className="financial-num" style={{ color: pctColor(v) }}>{fmtPct(v)}</Text> : '--',
                },
                {
                  title: '创业板',
                  dataIndex: 'cy_pct',
                  key: 'cy_pct',
                  align: 'right' as const,
                  render: (v: number | null) =>
                    v != null ? <Text className="financial-num" style={{ color: pctColor(v) }}>{fmtPct(v)}</Text> : '--',
                },
                {
                  title: '成交(亿)',
                  dataIndex: 'turnover_yi',
                  key: 'turnover_yi',
                  align: 'right' as const,
                  render: (v: number | null) => <Text className="financial-num">{v != null ? Math.round(v) : '--'}</Text>,
                },
                {
                  title: '温度',
                  dataIndex: 'sentiment_temp',
                  key: 'sentiment_temp',
                  align: 'right' as const,
                  render: (v: number | null) => <Text className="financial-num">{v != null ? `${Math.round(v)}°` : '--'}</Text>,
                },
              ]}
            />
          )}
          {ipoDigest.available && (
            <div style={{ background: '#FFFBEB', border: '1px solid #FDE68A', borderRadius: 6, padding: '8px 10px', fontSize: 12 }}>
              <div style={{ fontWeight: 700, color: '#92400E', marginBottom: 3 }}>
                下周新股/转债打新雷达：{ipoDigest.summary}
              </div>
              {(ipoDigest.highlights || []).slice(0, 4).map((h: string, i: number) => (
                <div key={i} style={{ color: '#78350F', lineHeight: 1.5 }}>• {h}</div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* 4B. 月报专属：逻辑库核心主线联动 */}
      {granularity === 'monthly' && thesesBrief.length > 0 && (
        <Card size="small" title={`投研逻辑库跟踪主线 (${thesesBrief.length})`}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {thesesBrief.slice(0, 5).map((t: any, i: number) => (
              <div key={t.code || i} style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 6, padding: '7px 10px', fontSize: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 2 }}>
                  <Space size={6}>
                    <Text strong style={{ fontSize: 12.5 }}>{t.name || t.title || t.code}</Text>
                    {t.code && <Text type="secondary" style={{ fontSize: 11 }}>{t.code}</Text>}
                  </Space>
                  <Tag color={t.trigger_status === 'falsified' ? 'red' : 'geekblue'} style={{ margin: 0 }}>
                    {t.stance || t.status || '跟踪中'}
                  </Tag>
                </div>
                {(t.core_thesis || t.summary || t.core_logic) && (
                  <div style={{ color: '#475569', lineHeight: 1.5 }}>{t.core_thesis || t.summary || t.core_logic}</div>
                )}
                {t.verify_signposts && (
                  <div style={{ color: '#64748B', fontSize: 11.5, marginTop: 2 }}>验证路标：{t.verify_signposts}</div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* 4C. 年报专属：去年四季节奏 + 下年 3x3 赔率矩阵 + 四季路线图 */}
      {granularity === 'annual' && (
        <>
          {annualQuarters.length > 0 && (
            <Card size="small" title="去年 Q1~Q4 季度节奏拆解">
              <Row gutter={[8, 8]}>
                {annualQuarters.map((q: any) => (
                  <Col key={q.quarter} xs={12} sm={6}>
                    <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 8, padding: '8px 10px', height: '100%' }}>
                      <div style={{ fontWeight: 700, fontSize: 12.5, color: '#0F172A', marginBottom: 4 }}>{q.quarter}</div>
                      <div style={{ fontSize: 12 }}>
                        沪深300：<Text className="financial-num" strong style={{ color: pctColor(q.hs300_pct) }}>{fmtPct(q.hs300_pct)}</Text>
                      </div>
                      <div style={{ fontSize: 12 }}>
                        创业板：<Text className="financial-num" strong style={{ color: pctColor(q.cy_pct) }}>{fmtPct(q.cy_pct)}</Text>
                      </div>
                      <div style={{ fontSize: 11, color: '#64748B', marginTop: 3 }}>最大回撤 {q.hs300_max_dd}%</div>
                      {q.style_note && <div style={{ fontSize: 11, color: '#475569', marginTop: 2 }}>{q.style_note}</div>}
                    </div>
                  </Col>
                ))}
              </Row>
            </Card>
          )}

          {annualMatrix.available && (annualMatrix.rows || []).length > 0 && (
            <Card
              size="small"
              title={
                <Space size={8} wrap>
                  <span>下年沪深300 赔率测算矩阵（PE × EPS）</span>
                  <Tag color="blue" style={{ margin: 0 }}>当前基准 PE {annualMatrix.current_pe}x</Tag>
                </Space>
              }
            >
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ background: '#F8FAFC', color: '#475569' }}>
                      <th style={{ textAlign: 'left', padding: '6px 8px', border: '1px solid #E2E8F0' }}>估值假设 \ 盈利增速</th>
                      {(annualMatrix.col_headers || []).map((h: string) => (
                        <th key={h} style={{ textAlign: 'right', padding: '6px 8px', border: '1px solid #E2E8F0' }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(annualMatrix.rows || []).map((row: any) => (
                      <tr key={row.row_label}>
                        <td style={{ padding: '6px 8px', border: '1px solid #E2E8F0', fontWeight: 600, color: '#334155' }}>
                          {row.row_label}（{row.target_pe}x）
                        </td>
                        {(row.cells || []).map((cell: any) => (
                          <td
                            key={cell.eps_label}
                            className="financial-num"
                            style={{
                              textAlign: 'right',
                              padding: '6px 8px',
                              border: '1px solid #E2E8F0',
                              fontWeight: 700,
                              color: cell.return_pct >= 0 ? A_UP_COLOR : A_DOWN_COLOR,
                              background: cell.return_pct >= 12 ? '#FEF2F2' : cell.return_pct <= -8 ? '#ECFDF5' : '#FFFFFF',
                            }}
                          >
                            {cell.return_pct >= 0 ? '+' : ''}{cell.return_pct}%
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {annualRoadmap.length > 0 && (
            <Card size="small" title={`下年四季政策与财报路线图（${bounds.forecast_label || '下年'}）`}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {annualRoadmap.map((r: any) => (
                  <div key={r.quarter} style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: 6, padding: '7px 10px', fontSize: 12 }}>
                    <div style={{ fontWeight: 700, color: '#1E3A8A', marginBottom: 2 }}>{r.quarter} · {r.theme}</div>
                    <div style={{ color: '#475569', lineHeight: 1.55 }}>
                      {Array.isArray(r.milestones) ? r.milestones.join('；') : r.milestones}
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </>
      )}

      {/* 5. 展望期重要宏观与事件日历 */}
      <Card size="small" title={`展望期重要宏观催化日历（${bounds.forecast_label || '近期'} · ${upcomingCal.length}）`}>
        {upcomingCal.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="展望期内暂无高星级宏观事件" />
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {upcomingCal.slice(0, 10).map((ev, i) => (
              <div
                key={`${ev.date}-${ev.event}-${i}`}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '6px 10px',
                  background: '#F8FAFC',
                  borderRadius: 6,
                  fontSize: 12.5,
                }}
              >
                <Space size={6}>
                  <Tag color={ev.region === '中国' ? 'red' : 'blue'} style={{ margin: 0 }}>{ev.region}</Tag>
                  <Text strong style={{ fontSize: 12.5 }}>{ev.event}</Text>
                </Space>
                <Text type="secondary" className="financial-num" style={{ fontSize: 11.5 }}>
                  {ev.date} {ev.time || ''}
                </Text>
              </div>
            ))}
          </div>
        )}
      </Card>
    </Space>
  );
};
