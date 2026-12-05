import React from 'react';
import { Button, Col, Input, Radio, Row, Space } from 'antd';
import { CopyOutlined, DownloadOutlined } from '@ant-design/icons';
import { fmtNum, fmtPct } from '../../api';
import { HighlightedText } from './HighlightedText';

interface ReviewClientCardProps {
  data: any;
  cardTitle: string;
  setCardTitle: (v: string) => void;
  authorTag: string;
  setAuthorTag: (v: string) => void;
  exportingImg: boolean;
  onExportPng: (copyToClipboard: boolean) => void;
  onCopyWechat: () => void;
}

export const ReviewClientCard: React.FC<ReviewClientCardProps> = ({
  data,
  cardTitle,
  setCardTitle,
  authorTag,
  setAuthorTag,
  exportingImg,
  onExportPng,
  onCopyWechat,
}) => {
  const sent = data.sentiment || {};
  const breadth = data.breadth || {};
  const diffYi = data.turnover_diff_yi;
  const diffPct = data.turnover_diff_pct;
  const card = data.client_card || {};
  const catalysts: any[] = data.news_catalysts || [];
  const topInds: any[] = data.industry_top || [];
  const botInds: any[] = data.industry_bottom || [];

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle" gutter={[8, 8]}>
        <Col>
          <Space wrap size={6}>
            <Radio.Group
              size="small"
              value={cardTitle}
              onChange={(e) => setCardTitle(e.target.value)}
              optionType="button"
              options={[
                { label: '盘后大盘复盘', value: '盘后大盘复盘' },
                { label: '晚报', value: '晚报' },
                { label: '午报', value: '午报' },
                { label: '早报', value: '早报' },
              ]}
            />
            <Input
              size="small"
              value={authorTag}
              onChange={(e) => setAuthorTag(e.target.value)}
              style={{ width: 95 }}
              placeholder="署名"
            />
          </Space>
        </Col>
        <Col>
          <Space wrap>
            <Button size="small" type="primary" icon={<CopyOutlined />} loading={exportingImg} onClick={() => onExportPng(true)}>
              复制长图发微信
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exportingImg} onClick={() => onExportPng(false)}>
              下载 PNG
            </Button>
            <Button size="small" icon={<CopyOutlined />} onClick={onCopyWechat}>
              复制文字版
            </Button>
          </Space>
        </Col>
      </Row>

      <div
        id="clean-review-card"
        style={{
          maxWidth: 660,
          margin: '0 auto',
          borderRadius: 12,
          overflow: 'hidden',
          border: '1px solid #cbd5e1',
          background: '#ffffff',
          color: '#0f172a',
          fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
          boxShadow: '0 8px 24px rgba(15,23,42,0.07)',
        }}
      >
        {/* 1. 深蓝渐变报头 */}
        <div style={{ background: 'linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%)', color: '#ffffff', padding: '18px 22px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <div style={{ fontSize: 22, fontWeight: 800, letterSpacing: 1 }}>{cardTitle}</div>
              <div style={{ fontSize: 12.5, opacity: 0.85, marginTop: 3 }}>
                {card.subtitle || '大盘复盘 · 量价结构 · 资金动向与后市观察'}
              </div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: 15, fontWeight: 800, color: '#fbbf24' }}>{data.date}</div>
              <div style={{ fontSize: 12, opacity: 0.85, marginTop: 2 }}>{authorTag}</div>
            </div>
          </div>
        </div>

        <div style={{ padding: '16px 22px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* 2. 黄色 30 秒核心看点速读 */}
          {(card.key_points || []).length > 0 && (
            <div style={{ background: '#fffbeb', border: '1.5px solid #fcd34d', borderRadius: 10, padding: '12px 14px' }}>
              <div style={{ fontSize: 13.5, fontWeight: 800, color: '#b45309', marginBottom: 8 }}>
                🎯 今日 30 秒核心看点速读（重点标注）
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {card.key_points.map((kp: any, idx: number) => (
                  <div key={idx} style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                    <span
                      style={{
                        display: 'inline-block',
                        background: '#d97706',
                        color: '#fff',
                        fontWeight: 700,
                        fontSize: 11,
                        padding: '1px 6px',
                        borderRadius: 4,
                        marginRight: 6,
                      }}
                    >
                      看点{idx + 1}·{kp.tag}
                    </span>
                    <b style={{ color: '#0f172a' }}>
                      <HighlightedText text={kp.title} />
                    </b>
                    <div style={{ fontSize: 11.5, color: '#78350f', marginLeft: 56, marginTop: 1 }}>↳ {kp.hint}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 3. 六大核心指数与两市量能 */}
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 8 }}>
              📈 大盘六大核心指数与两市量能定格
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
              {(data.indices || []).slice(0, 6).map((idx: any) => {
                const up = (idx.pct ?? 0) >= 0;
                return (
                  <div
                    key={idx.symbol || idx.name}
                    style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
                      <b style={{ color: '#1e293b' }}>{idx.name}</b>
                      <span
                        style={{
                          fontWeight: 800,
                          fontSize: 11.5,
                          color: up ? '#cf1322' : '#15803d',
                          background: up ? '#fff1f0' : '#f0fdf4',
                          padding: '0 5px',
                          borderRadius: 4,
                        }}
                      >
                        {fmtPct(idx.pct)}
                      </span>
                    </div>
                    <div style={{ fontSize: 15, fontWeight: 800, color: up ? '#cf1322' : '#15803d', marginTop: 3 }}>
                      {fmtNum(idx.price, 2)}
                    </div>
                  </div>
                );
              })}
            </div>
            <div
              style={{
                marginTop: 8,
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                padding: '8px 12px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontSize: 12.5,
              }}
            >
              <span>
                <b style={{ color: '#1e293b' }}>沪深两市成交额：</b>
                <b style={{ color: '#0f172a', fontSize: 14 }}>
                  {data.total_turnover_yi ? `${data.total_turnover_yi.toLocaleString()} 亿` : '--'}
                </b>
              </span>
              <span style={{ color: (diffYi ?? 0) >= 0 ? '#cf1322' : '#15803d', fontWeight: 700 }}>
                {diffYi !== null && diffYi !== undefined
                  ? `较昨 ${diffYi >= 0 ? '放量 +' : '缩量 '}${diffYi}亿 (${(diffPct ?? 0) >= 0 ? '+' : ''}${diffPct}%)`
                  : ''}
              </span>
            </div>
          </div>

          {/* 4. 板块冷暖 */}
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 8 }}>
              📊 市场情绪与板块冷暖（涨 {breadth.up ?? 0} / 跌 {breadth.down ?? 0} · 涨停 {breadth.limit_up ?? 0} · 封板率 {breadth.seal_rate_pct ?? '--'}%）
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, background: '#f8fafc', padding: '10px 12px', borderRadius: 8, border: '1px solid #e2e8f0' }}>
              <div>
                <div style={{ fontSize: 11.5, fontWeight: 700, color: '#cf1322', marginBottom: 5 }}>🔥 领涨前四行业板块</div>
                {topInds.slice(0, 4).map((it: any, i: number) => {
                  const barW = Math.min(100, Math.max(12, Math.abs(it.pct || 0) * 18));
                  return (
                    <div key={i} style={{ marginBottom: 4, fontSize: 12 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                        <span>{it.name}</span>
                        <b style={{ color: '#cf1322' }}>{fmtPct(it.pct)}</b>
                      </div>
                      <div style={{ height: 5, background: '#fee2e2', borderRadius: 3, overflow: 'hidden', marginTop: 1 }}>
                        <div style={{ width: `${barW}%`, height: '100%', background: '#ef4444' }} />
                      </div>
                    </div>
                  );
                })}
              </div>
              <div>
                <div style={{ fontSize: 11.5, fontWeight: 700, color: '#15803d', marginBottom: 5 }}>💧 回调前四行业板块</div>
                {botInds.slice(0, 4).map((it: any, i: number) => {
                  const barW = Math.min(100, Math.max(12, Math.abs(it.pct || 0) * 18));
                  return (
                    <div key={i} style={{ marginBottom: 4, fontSize: 12 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                        <span>{it.name}</span>
                        <b style={{ color: '#15803d' }}>{fmtPct(it.pct)}</b>
                      </div>
                      <div style={{ height: 5, background: '#dcfce7', borderRadius: 3, overflow: 'hidden', marginTop: 1 }}>
                        <div style={{ width: `${barW}%`, height: '100%', background: '#22c55e' }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* 4.5 涨停阶梯与赚钱效应 */}
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 6 }}>
              🔥 赚钱效应与涨停连板阶梯
            </div>
            <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12, lineHeight: 1.65 }}>
              <div style={{ marginBottom: 6 }}>
                情绪温度：<b style={{ color: '#cf1322' }}>{sent.temperature ?? '--'}℃</b> ｜ 昨涨停今溢价：
                <b style={{ color: (breadth.prev_zt_premium_pct ?? 0) >= 0 ? '#cf1322' : '#15803d' }}>
                  {breadth.prev_zt_premium_pct !== null && breadth.prev_zt_premium_pct !== undefined
                    ? `${breadth.prev_zt_premium_pct > 0 ? '+' : ''}${breadth.prev_zt_premium_pct}%`
                    : '--'}
                </b>{' '}
                ｜ 炸板 <b>{breadth.broken ?? 0}</b> 家 ｜ 最高 <b>{breadth.max_board ?? 1}</b> 板
              </div>
              {(card.ladder_summary || []).length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  {card.ladder_summary.map((tier: any, idx: number) => (
                    <div key={idx}>
                      <span
                        style={{
                          display: 'inline-block',
                          background: tier.streak >= 3 ? '#fee2e2' : '#e0f2fe',
                          color: tier.streak >= 3 ? '#b91c1c' : '#0369a1',
                          fontWeight: 700,
                          fontSize: 11,
                          padding: '0 6px',
                          borderRadius: 4,
                          marginRight: 6,
                        }}
                      >
                        {tier.label}({tier.total_count}家)
                      </span>
                      <span style={{ color: '#334155' }}>{(tier.stocks || []).join('、')}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 5. 今日核心驱动与因果归因 */}
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 6 }}>
              📰 今日盘面核心驱动与催化（全时段核实归因）
            </div>
            <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12.5, lineHeight: 1.6 }}>
              {catalysts.length > 0 ? (
                catalysts.slice(0, 4).map((n: any, i: number) => {
                  const tagTxt = n.tag || '市场驱动';
                  const isShock = ['海外冲击', '利空'].includes(tagTxt);
                  const isSector = tagTxt === '板块催化';
                  const badgeBg = isShock ? '#dcfce7' : isSector ? '#fee2e2' : '#fef3c7';
                  const badgeColor = isShock ? '#15803d' : isSector ? '#b91c1c' : '#b45309';
                  return (
                    <div key={i} style={{ marginBottom: i < catalysts.length - 1 ? 8 : 0 }}>
                      <div>
                        <span
                          style={{
                            display: 'inline-block',
                            background: badgeBg,
                            color: badgeColor,
                            fontWeight: 700,
                            fontSize: 11,
                            padding: '0 5px',
                            borderRadius: 4,
                            marginRight: 6,
                          }}
                        >
                          {tagTxt}
                        </span>
                        <b style={{ color: '#0f172a' }}>
                          <HighlightedText text={n.title} />
                        </b>
                      </div>
                      {n.reason_hint && (
                        <div style={{ fontSize: 11.5, color: '#1d4ed8', marginLeft: 52, marginTop: 2, fontWeight: 600 }}>
                          ↳ 传导逻辑：{n.reason_hint}
                        </div>
                      )}
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 11, marginLeft: 52, marginTop: 2, color: '#64748b' }}>
                        <span>影响方向：<b>{n.sector}</b></span>
                        <span>出处：{n.source} · {n.pub_time}</span>
                      </div>
                    </div>
                  );
                })
              ) : (
                <div style={{ fontSize: 12, color: '#475569' }}>
                  {data.catalyst_note || '今日交易时段公开快讯中未见单一重磅事件驱动，盘面波动主要受场内资金轮动与量价结构影响。'}
                </div>
              )}
            </div>
          </div>

          {/* 6. 大盘传导总结与三态观察路标 */}
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 6 }}>
              🧭 大盘复盘总结与后市三态观察路标
            </div>
            <div style={{ fontSize: 12.5, color: '#334155', marginBottom: 8, lineHeight: 1.6 }}>
              <HighlightedText text={card.interpretation || ''} />
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {(card.scenarios || []).map((sc: any, i: number) => (
                <div
                  key={i}
                  style={{
                    padding: '7px 10px',
                    borderRadius: 6,
                    borderLeft: `4px solid ${i === 0 ? '#16a34a' : i === 2 ? '#d97706' : '#2563eb'}`,
                    background: i === 0 ? '#f0fdf4' : i === 2 ? '#fffbeb' : '#eff6ff',
                    fontSize: 12.5,
                  }}
                >
                  <b>{sc.tag}：</b>
                  <HighlightedText text={sc.desc} />
                </div>
              ))}
            </div>
          </div>

          {/* 7. 合规免责声明 */}
          <div style={{ borderTop: '1px dashed #cbd5e1', paddingTop: 10, fontSize: 11.5, color: '#64748b', lineHeight: 1.5 }}>
            {card.compliance_footer}
          </div>
        </div>
      </div>
    </Space>
  );
};
