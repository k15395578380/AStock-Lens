import React, { useMemo, useState } from 'react';
import { Button, Segmented, Space, Spin, Tabs, Tag, Timeline, message } from 'antd';
import { CopyOutlined, HistoryOutlined, RadarChartOutlined } from '@ant-design/icons';
import { fmtPct } from '../api';

const TERM_UP = '#D91E2A';
const TERM_DOWN = '#008A5E';
const TERM_FLAT = '#475569';
const TERM_ACCENT = '#1D4ED8';

function termColor(val: number | null | undefined): string {
  if (val == null || Number.isNaN(val)) return TERM_FLAT;
  if (val > 0) return TERM_UP;
  if (val < 0) return TERM_DOWN;
  return TERM_FLAT;
}

interface Props {
  tapeChanges: any[];
  continuity: any;
  newsItems: any[];
  onSelectStock: (code: string, name: string) => void;
}

export const TerminalRightRail: React.FC<Props> = ({
  tapeChanges,
  continuity,
  newsItems,
  onSelectStock,
}) => {
  const [newsFilter, setNewsFilter] = useState<'all' | 'important'>('all');

  const filteredNews = useMemo(() => {
    if (newsFilter === 'important') {
      return newsItems.filter((n) => n.important || n.level === 'high' || n.is_red);
    }
    return newsItems;
  }, [newsItems, newsFilter]);

  const handleCopyBrief = async () => {
    const txt = continuity?.today_plain_brief?.copy_text;
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      message.success('已复制今日人话版，可直接粘贴发送');
    } catch {
      message.info('当前浏览器不支持自动复制');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="term-panel">
        <div className="term-panel-header">
          <Space size={6}>
            <RadarChartOutlined style={{ color: TERM_UP }} />
            <span>实时盘口异动脉冲</span>
            <span className="term-mono" style={{ fontSize: 11, color: '#475569' }}>({tapeChanges.length})</span>
          </Space>
          <span style={{ fontSize: 12, color: '#475569' }}>点击直切主图</span>
        </div>

        <div style={{ maxHeight: 300, overflowY: 'auto' }}>
          {tapeChanges.length === 0 ? (
            <div style={{ padding: 20, textAlign: 'center', fontSize: 13.5, color: '#475569' }}>
              非交易时段或暂无盘口异动推送
            </div>
          ) : (
            tapeChanges.map((c: any, idx: number) => {
              const isDive = c.signal === '高台跳水';
              const badgeBg =
                c.signal === '封涨停板'
                  ? '#ffe4e6'
                  : c.signal === '火箭发射'
                    ? '#ffedd5'
                    : isDive
                      ? '#d1fae5'
                      : '#dbeafe';
              const badgeFg =
                c.signal === '封涨停板'
                  ? TERM_UP
                  : c.signal === '火箭发射'
                    ? '#c2410c'
                    : isDive
                      ? TERM_DOWN
                      : TERM_ACCENT;
              return (
                <div
                  key={`${c.code}-${c.time}-${idx}`}
                  className="term-tape-row"
                  onClick={() => onSelectStock(c.code, c.name)}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                    <span className="term-mono" style={{ fontSize: 12.5, color: '#475569', flexShrink: 0 }}>
                      {c.time || '--:--'}
                    </span>
                    <span
                      style={{
                        fontSize: 12,
                        fontWeight: 800,
                        padding: '1px 5px',
                        borderRadius: 3,
                        background: badgeBg,
                        color: badgeFg,
                        flexShrink: 0,
                      }}
                    >
                      {c.signal}
                    </span>
                    <span
                      style={{
                        fontSize: 14,
                        fontWeight: 700,
                        color: '#0f172a',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {c.name}
                    </span>
                  </div>
                  <span className="term-mono" style={{ fontSize: 12.5, color: '#475569', flexShrink: 0 }}>
                    {c.code}
                  </span>
                </div>
              );
            })
          )}
        </div>
      </div>

      <div className="term-panel" style={{ padding: '4px 10px 10px' }}>
        <Tabs
          size="small"
          items={[
            {
              key: 'plain',
              label: '💬 今日人话 · 连续性',
              children: !continuity?.today_plain_brief ? (
                <Spin size="small" />
              ) : (
                <Space direction="vertical" size={8} style={{ width: '100%' }}>
                  <div
                    style={{
                      padding: '8px 10px',
                      borderRadius: 5,
                      background: '#eff6ff',
                      borderLeft: `3px solid ${TERM_ACCENT}`,
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontSize: 13, fontWeight: 800, color: TERM_ACCENT }}>
                        一句话定调 · {continuity.trade_date}
                      </span>
                      <Button
                        size="small"
                        type="link"
                        style={{ padding: 0, fontSize: 13, fontWeight: 700, color: TERM_ACCENT }}
                        icon={<CopyOutlined />}
                        onClick={handleCopyBrief}
                      >
                        复制人话版
                      </Button>
                    </div>
                    <div style={{ fontSize: 15, fontWeight: 800, color: '#0f172a', lineHeight: 1.45 }}>
                      {continuity.today_plain_brief.one_liner}
                    </div>
                  </div>

                  {(continuity.today_plain_brief.three_points || []).map((pt: any, i: number) => (
                    <div
                      key={i}
                      style={{
                        padding: '6px 9px',
                        borderRadius: 5,
                        background: '#f8fafc',
                        border: '1px solid #e2e8f0',
                      }}
                    >
                      <div style={{ fontSize: 13, fontWeight: 800, color: '#334155', marginBottom: 2 }}>
                        {i + 1}. {pt.title}
                      </div>
                      <div style={{ fontSize: 14, color: '#0f172a', lineHeight: 1.5 }}>{pt.text}</div>
                    </div>
                  ))}

                  {(continuity.continuity_timeline || []).length > 0 && (
                    <div style={{ marginTop: 4 }}>
                      <div style={{ fontSize: 13.5, fontWeight: 800, color: TERM_ACCENT, marginBottom: 8 }}>
                        <HistoryOutlined style={{ marginRight: 5 }} />
                        近 5 日观点台账（不改口可追溯）
                      </div>
                      <div style={{ maxHeight: 180, overflowY: 'auto', paddingRight: 4 }}>
                        <Timeline
                          items={continuity.continuity_timeline.map((node: any) => ({
                            color: node.status_color === 'orange' ? 'orange' : node.status_color === 'green' ? 'green' : 'blue',
                            children: (
                              <div style={{ fontSize: 13 }}>
                                <Space size={5}>
                                  <span className="term-mono" style={{ fontWeight: 700, color: '#0f172a' }}>{node.date}</span>
                                  <Tag color={node.status_color} style={{ margin: 0, fontSize: 10 }}>{node.status_tag}</Tag>
                                  {node.sh_pct != null && (
                                    <span className="term-mono" style={{ color: termColor(node.sh_pct) }}>
                                      {fmtPct(node.sh_pct)}
                                    </span>
                                  )}
                                </Space>
                                <div style={{ color: '#334155', marginTop: 2 }}>{node.headline}</div>
                              </div>
                            ),
                          }))}
                        />
                      </div>
                    </div>
                  )}
                </Space>
              ),
            },
            {
              key: 'news',
              label: `📡 7×24 快讯 (${filteredNews.length})`,
              children: (
                <Space direction="vertical" size={8} style={{ width: '100%' }}>
                  <Segmented
                    size="small"
                    value={newsFilter}
                    onChange={(v) => setNewsFilter(v as 'all' | 'important')}
                    options={[
                      { label: '全部快讯', value: 'all' },
                      { label: '只看重要', value: 'important' },
                    ]}
                  />
                  <div style={{ maxHeight: 340, overflowY: 'auto' }}>
                    {filteredNews.length === 0 ? (
                      <div style={{ padding: 16, textAlign: 'center', fontSize: 13.5, color: '#475569' }}>暂无快讯</div>
                    ) : (
                      filteredNews.slice(0, 18).map((n: any, idx: number) => (
                        <div
                          key={idx}
                          style={{
                            padding: '7px 4px',
                            borderBottom: '1px solid #e2e8f0',
                            fontSize: 13.5,
                            lineHeight: 1.5,
                          }}
                        >
                          <span className="term-mono" style={{ fontSize: 12.5, fontWeight: 700, color: TERM_ACCENT, marginRight: 6 }}>
                            {n.time || n.pub_time || ''}
                          </span>
                          <span style={{ color: n.important || n.is_red ? '#b91c1c' : '#0f172a', fontWeight: n.important || n.is_red ? 700 : 400 }}>
                            {n.title || n.content || ''}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </Space>
              ),
            },
          ]}
        />
      </div>
    </div>
  );
};
