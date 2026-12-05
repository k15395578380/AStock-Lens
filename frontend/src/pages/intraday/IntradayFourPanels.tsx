import React from 'react';
import { Card, Col, Progress, Row, Statistic, Tag } from 'antd';
import { A_DOWN_COLOR, A_UP_COLOR, fmtPct, pctColor } from '../../api';

interface IntradayFourPanelsProps {
  fiveGauges: any;
  cockpitPanels: any;
}

export const IntradayFourPanels: React.FC<IntradayFourPanelsProps> = ({
  fiveGauges,
  cockpitPanels,
}) => {
  const fg = fiveGauges || {};
  const ea = fg.external_anchor || {};
  const hk = ea.hk_linkage || {};
  const panels = cockpitPanels || {};
  const sPanel = panels.sentiment || fg.money_effect || {};
  const lPanel = panels.limit_board || {};
  const cPanel = panels.capital || fg.volume_pulse || {};
  const iPanel = panels.industry || {};

  const sentLabel = lPanel.short_sentiment_label || '短线震荡分化';
  const sentTagColor =
    sentLabel.includes('高潮') || sentLabel.includes('偏暖')
      ? 'red'
      : sentLabel.includes('退潮')
        ? 'green'
        : 'orange';

  return (
    <Row gutter={[12, 12]}>
      {/* ② 大盘晴雨表（原情绪看板） */}
      <Col xs={24} sm={12} lg={6}>
        <Card size="small" title="② 大盘晴雨表" style={{ height: '100%' }}>
          <div style={{ fontSize: 20, fontWeight: 800, color: sPanel.color || '#0f172a' }}>
            上涨 {sPanel.up_ratio_pct ?? '--'}%
          </div>
          <Tag color="volcano" style={{ margin: '6px 0' }}>{sPanel.label || '--'}</Tag>
          <Progress
            percent={100}
            success={{ percent: Number(sPanel.up_ratio_pct ?? 50), strokeColor: A_UP_COLOR }}
            strokeColor={A_DOWN_COLOR}
            showInfo={false}
            size="small"
          />
          <div style={{ fontSize: 12, marginTop: 6 }}>
            涨 <b style={{ color: A_UP_COLOR }}>{sPanel.up_count ?? 0}</b> / 跌{' '}
            <b style={{ color: A_DOWN_COLOR }}>{sPanel.down_count ?? 0}</b> · 中位数{' '}
            <b style={{ color: pctColor(sPanel.median_pct) }}>{fmtPct(sPanel.median_pct)}</b>
          </div>
          <div style={{ fontSize: 12, color: '#475569', marginTop: 6 }}>
            风格剪刀差：
            <b style={{ color: pctColor(sPanel.scissors_pct) }}>
              {sPanel.scissors_pct > 0 ? `+${sPanel.scissors_pct}` : sPanel.scissors_pct}%
            </b>
            <div>{sPanel.style_label}</div>
          </div>
          <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 6, borderTop: '1px dashed #e2e8f0', paddingTop: 6 }}>
            恒指 <b style={{ color: pctColor(hk.hsi_pct) }}>{fmtPct(hk.hsi_pct)}</b> · 恒科{' '}
            <b style={{ color: pctColor(hk.hstech_pct) }}>{fmtPct(hk.hstech_pct)}</b> · USD/CNY {ea.usdcny ?? '--'}
          </div>
        </Card>
      </Col>

      {/* ③ 情绪看板（短线情绪，原涨跌停看板升级） */}
      <Col xs={24} sm={12} lg={6}>
        <Card
          size="small"
          title="③ 情绪看板（短线情绪）"
          extra={<Tag color={sentTagColor} style={{ margin: 0 }}>{sentLabel}</Tag>}
          style={{ height: '100%' }}
        >
          <Row gutter={[8, 8]}>
            <Col span={12}>
              <Statistic title="涨停家数" value={lPanel.limit_up_count ?? 0} valueStyle={{ color: A_UP_COLOR, fontSize: 19 }} />
            </Col>
            <Col span={12}>
              <Statistic title="跌停家数" value={lPanel.limit_down_count ?? 0} valueStyle={{ color: A_DOWN_COLOR, fontSize: 19 }} />
            </Col>
            <Col span={12}>
              <Statistic title="炸板家数" value={lPanel.broken_count ?? 0} valueStyle={{ fontSize: 16, color: '#d97706' }} />
            </Col>
            <Col span={12}>
              <Statistic title="封板成功率" value={lPanel.seal_rate_pct ?? '--'} suffix="%" valueStyle={{ fontSize: 16 }} />
            </Col>
            <Col span={12}>
              <Statistic title="最高连板高度" value={lPanel.max_board ?? 1} suffix="板" valueStyle={{ fontSize: 17, color: '#cf1322' }} />
            </Col>
            <Col span={12}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 4 }}>昨日涨停溢价</div>
              <div style={{ fontSize: 16, fontWeight: 700, color: pctColor(lPanel.prev_zt_avg_pct) }}>
                {lPanel.prev_zt_avg_pct !== null && lPanel.prev_zt_avg_pct !== undefined
                  ? fmtPct(lPanel.prev_zt_avg_pct)
                  : '--'}
              </div>
              {lPanel.prev_zt_up_ratio !== null && lPanel.prev_zt_up_ratio !== undefined && (
                <div style={{ fontSize: 11, color: '#64748b' }}>红盘率 {lPanel.prev_zt_up_ratio}%</div>
              )}
            </Col>
          </Row>
        </Card>
      </Col>

      {/* ④ 资金看板 */}
      <Col xs={24} sm={12} lg={6}>
        <Card size="small" title="④ 资金看板" style={{ height: '100%' }}>
          <div style={{ fontSize: 19, fontWeight: 800, color: '#0f172a' }}>
            {cPanel.current_turnover_yi ?? '--'} <span style={{ fontSize: 12, fontWeight: 500 }}>亿（实时）</span>
          </div>
          <div style={{ fontSize: 12, marginTop: 2 }}>
            预计全天：<b>{cPanel.est_full_day_yi ?? '--'} 亿</b>（昨 {cPanel.prev_day_yi ?? '--'} 亿）
          </div>
          {cPanel.sync_diff_yi !== null && cPanel.sync_diff_yi !== undefined && (
            <div style={{ fontSize: 11.5, color: '#475569' }}>
              较昨此时：
              <b style={{ color: cPanel.sync_diff_yi >= 0 ? A_UP_COLOR : A_DOWN_COLOR }}>
                {cPanel.sync_diff_yi >= 0 ? `+${cPanel.sync_diff_yi}` : cPanel.sync_diff_yi} 亿
              </b>
            </div>
          )}
          <div style={{ fontSize: 11.5, fontWeight: 700, color: (cPanel.vol_diff_pct ?? 0) >= 0 ? A_UP_COLOR : A_DOWN_COLOR, marginTop: 2 }}>
            {cPanel.label}
          </div>
          <div style={{ marginTop: 8, borderTop: '1px dashed #e2e8f0', paddingTop: 6, fontSize: 11.5 }}>
            <div style={{ fontWeight: 700, color: A_UP_COLOR, marginBottom: 3 }}>主力净流入前三</div>
            {(cPanel.top_inflow_sectors || []).slice(0, 3).map((x: any) => (
              <div key={x.name} style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span>{x.name}</span>
                <b style={{ color: A_UP_COLOR }}>+{x.net_inflow_yi}亿</b>
              </div>
            ))}
          </div>
        </Card>
      </Col>

      {/* ⑤ 行业看板 */}
      <Col xs={24} sm={12} lg={6}>
        <Card size="small" title="⑤ 行业看板（领涨 vs 领跌）" style={{ height: '100%' }}>
          <div style={{ fontSize: 11.5, fontWeight: 700, color: A_UP_COLOR, marginBottom: 4 }}>🔥 领涨行业</div>
          {(iPanel.top_sectors || []).slice(0, 4).map((s: any) => (
            <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, lineHeight: 1.6 }}>
              <span><b>{s.name}</b> <span style={{ fontSize: 11, color: '#64748b' }}>({s.leader})</span></span>
              <b style={{ color: A_UP_COLOR }}>{fmtPct(s.pct)}</b>
            </div>
          ))}
          <div style={{ fontSize: 11.5, fontWeight: 700, color: A_DOWN_COLOR, marginTop: 8, marginBottom: 4, borderTop: '1px dashed #e2e8f0', paddingTop: 6 }}>
            💧 领跌行业
          </div>
          {(iPanel.bottom_sectors || []).slice(0, 3).map((s: any) => (
            <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, lineHeight: 1.6 }}>
              <span>{s.name}</span>
              <b style={{ color: A_DOWN_COLOR }}>{fmtPct(s.pct)}</b>
            </div>
          ))}
        </Card>
      </Col>
    </Row>
  );
};
