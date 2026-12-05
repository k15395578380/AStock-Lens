import React, { useState } from 'react';
import { Alert, Button, Card, Col, Row, Select, Space, Typography, message } from 'antd';
import { CopyOutlined, DownloadOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { fmtPct, pctColor } from '../../api';

const { Text } = Typography;

interface IntradayFlashCardProps {
  instantBrief: any;
  savedSnapshots: any[];
  compareSnapTime: string;
  onChangeCompareSnapTime: (val: string) => void;
  aiBrief: any;
}

export const IntradayFlashCard: React.FC<IntradayFlashCardProps> = ({
  instantBrief,
  savedSnapshots,
  compareSnapTime,
  onChangeCompareSnapTime,
  aiBrief,
}) => {
  const [exportingImg, setExportingImg] = useState(false);

  const brief = instantBrief || {};
  const badge = brief.verdict_badge || { text: '盘中结构轮动', bg: '#d97706' };
  const brSum = brief.breadth_summary || {};
  const volSum = brief.volume_summary || {};
  const leaders = brief.leaders || {};
  const catalysts: any[] = brief.news_catalysts || [];
  const watchpoints: string[] = brief.afternoon_watchpoints || [];

  const upRatioBar = Math.max(5, Math.min(95, Number(brSum.up_ratio_pct ?? 50)));
  const snaps: any[] = savedSnapshots || [];
  const baseSnap = snaps.find((s) => s.snap_time === compareSnapTime);
  const curSh = (brief.indices_summary || []).find((x: any) => x.name.includes('上证'))?.pct;
  const curCy = (brief.indices_summary || []).find((x: any) => x.name.includes('创业板'))?.pct;

  const copyFlashText = async (txt: string) => {
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      message.success('已复制《盘中快报》文字版，可直接粘贴发送！');
    } catch {
      message.warning('复制受限，请手动选中复制');
    }
  };

  const handleExportFlashPng = async (copyToClipboard = false) => {
    const el = document.getElementById('intraday-flash-card');
    if (!el) return;
    setExportingImg(true);
    try {
      const rect = el.getBoundingClientRect();
      const w = Math.ceil(rect.width);
      const h = Math.ceil(rect.height);
      const scale = 2;
      const clone = el.cloneNode(true) as HTMLElement;
      clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
      const serialized = new XMLSerializer().serializeToString(clone);
      const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><foreignObject width="100%" height="100%">${serialized}</foreignObject></svg>`;
      const dataUrl = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);

      const img = new Image();
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve();
        img.onerror = (err) => reject(err);
        img.src = dataUrl;
      });

      const canvas = document.createElement('canvas');
      canvas.width = w * scale;
      canvas.height = h * scale;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('Canvas 初始化失败');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(scale, scale);
      ctx.drawImage(img, 0, 0);

      const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      if (!blob) throw new Error('生成图片失败');

      if (copyToClipboard && navigator.clipboard && (window as any).ClipboardItem) {
        await navigator.clipboard.write([new (window as any).ClipboardItem({ 'image/png': blob })]);
        message.success('高清《盘中快报》长图已复制到剪贴板，直接在微信按 Command+V 即可发送！');
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `盘中快报_${brief.curve_date || ''}_${(brief.snapshot_time || '').replace(':', '')}.png`;
        a.click();
        URL.revokeObjectURL(url);
        message.success('已下载高清《盘中快报》PNG 长图');
      }
    } catch {
      message.warning('导出长图受限，请尝试截图或复制文字版');
    } finally {
      setExportingImg(false);
    }
  };

  return (
    <Card size="small" bodyStyle={{ padding: '14px 18px' }}>
      <Row justify="space-between" align="middle" gutter={[10, 10]} style={{ marginBottom: 12 }}>
        <Col>
          <Space wrap>
            <ThunderboltOutlined style={{ color: '#1677ff' }} />
            <b>《盘中快报》对客汇报长卡（一键复制或导出 PNG 发微信）</b>
            {snaps.length > 0 && (
              <>
                <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>对比快照：</Text>
                <Select
                  size="small"
                  style={{ width: 118 }}
                  value={compareSnapTime}
                  onChange={onChangeCompareSnapTime}
                  options={snaps.map((s) => ({ value: s.snap_time, label: `${s.snap_time} 快照` }))}
                />
              </>
            )}
          </Space>
        </Col>
        <Col>
          <Space wrap>
            <Button size="small" icon={<CopyOutlined />} onClick={() => copyFlashText(brief.wechat_flash_text)}>
              复制文字版快报
            </Button>
            <Button size="small" type="primary" icon={<CopyOutlined />} loading={exportingImg} onClick={() => handleExportFlashPng(true)}>
              复制长图发微信
            </Button>
            <Button size="small" icon={<DownloadOutlined />} loading={exportingImg} onClick={() => handleExportFlashPng(false)}>
              下载 PNG 长图
            </Button>
          </Space>
        </Col>
      </Row>

      <Row gutter={[16, 16]} align="top">
        <Col xs={24} lg={12}>
          <div
            id="intraday-flash-card"
            style={{
              maxWidth: 560,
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
            <div style={{ background: 'linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%)', color: '#ffffff', padding: '14px 18px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div>
                  <div style={{ fontSize: 20, fontWeight: 800, letterSpacing: 0.5 }}>⚡ 盘中快报</div>
                  <div style={{ fontSize: 12, opacity: 0.85, marginTop: 2 }}>
                    {(brief.curve_date || '').slice(5)} {brief.snapshot_time || '--'} · 大盘与资金节奏速览
                  </div>
                </div>
                <div
                  style={{
                    background: badge.bg || '#d97706',
                    color: '#ffffff',
                    fontSize: 12,
                    fontWeight: 700,
                    padding: '4px 10px',
                    borderRadius: 6,
                    whiteSpace: 'nowrap',
                  }}
                >
                  {badge.text}
                </div>
              </div>
            </div>

            <div style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6 }}>
                  {(brief.indices_summary || []).map((idx: any) => {
                    const up = (idx.pct ?? 0) >= 0;
                    return (
                      <div
                        key={idx.name}
                        style={{
                          background: up ? '#fff1f2' : '#f0fdf4',
                          border: `1px solid ${up ? '#fecdd3' : '#bbf7d0'}`,
                          borderRadius: 8,
                          padding: '6px 4px',
                          textAlign: 'center',
                        }}
                      >
                        <div style={{ fontSize: 11.5, color: '#334155', fontWeight: 600 }}>{idx.name.replace('指数', '')}</div>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: up ? '#cf1322' : '#15803d', marginTop: 1 }}>{idx.price}</div>
                        <div style={{ fontSize: 11.5, fontWeight: 700, color: up ? '#cf1322' : '#15803d' }}>{fmtPct(idx.pct)}</div>
                      </div>
                    );
                  })}
                </div>

                <div style={{ marginTop: 10 }}>
                  <div style={{ height: 7, borderRadius: 4, overflow: 'hidden', display: 'flex', background: '#e2e8f0' }}>
                    <div style={{ width: `${upRatioBar}%`, background: '#ef4444' }} />
                    <div style={{ width: `${100 - upRatioBar}%`, background: '#16a34a' }} />
                  </div>
                  <div style={{ textAlign: 'center', fontSize: 12, marginTop: 5, color: '#334155' }}>
                    涨 <b style={{ color: '#cf1322' }}>{brSum.up_count ?? 0}</b> 家 / 跌{' '}
                    <b style={{ color: '#15803d' }}>{brSum.down_count ?? 0}</b> 家 · 涨停{' '}
                    <b style={{ color: '#cf1322' }}>{brSum.limit_up_count ?? 0}</b> 家 · 跌停{' '}
                    <b style={{ color: '#15803d' }}>{brSum.limit_down_count ?? 0}</b> 家 · 中位数{' '}
                    <b style={{ color: pctColor(brSum.median_pct) }}>{fmtPct(brSum.median_pct)}</b>
                  </div>
                </div>
              </div>

              <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '10px 12px', fontSize: 12, lineHeight: 1.65 }}>
                <div>
                  <b>💰 成交量能：</b>
                  已成交 <b>{volSum.current_turnover_yi ?? '--'} 亿</b> ｜ 预计全天 <b>{volSum.est_full_day_yi ?? '--'} 亿</b>（
                  <span style={{ color: (volSum.vol_diff_pct ?? 0) >= 0 ? '#cf1322' : '#15803d', fontWeight: 700 }}>
                    {volSum.label}
                  </span>
                  ）
                </div>
                <div style={{ marginTop: 3 }}><b>🧲 资金主攻方向：</b>{brief.main_capital_focus || '--'}</div>
                <div style={{ marginTop: 3 }}><b>⚖️ 权重与题材节奏：</b>{brief.rhythm_summary || '--'}</div>
              </div>

              <div>
                <div style={{ fontSize: 13, fontWeight: 800, color: '#0f172a', marginBottom: 6 }}>🔥 领涨主线</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {(leaders.up_sectors || []).map((s: any) => (
                    <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12.5 }}>
                      <div>
                        <b style={{ color: '#0f172a' }}>{s.name}</b>
                        <span style={{ color: '#cf1322', fontWeight: 800, marginLeft: 8 }}>{fmtPct(s.pct)}</span>
                      </div>
                      <span style={{ background: '#f1f5f9', color: '#334155', fontSize: 11.5, padding: '2px 8px', borderRadius: 4 }}>
                        领涨：{s.leader} {s.leader_pct !== null && s.leader_pct !== undefined ? fmtPct(s.leader_pct) : ''}
                      </span>
                    </div>
                  ))}
                </div>

                <div style={{ fontSize: 13, fontWeight: 800, color: '#0f172a', marginTop: 10, marginBottom: 4 }}>💧 领跌方向</div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, fontSize: 12.5 }}>
                  {(leaders.down_sectors || []).map((s: any) => (
                    <span key={s.name}>
                      <b>{s.name}</b> <span style={{ color: '#15803d', fontWeight: 700 }}>{fmtPct(s.pct)}</span>
                    </span>
                  ))}
                </div>
              </div>

              <div style={{ background: '#f1f5f9', borderRadius: 8, padding: '9px 12px', fontSize: 12, lineHeight: 1.6 }}>
                <div style={{ fontWeight: 800, color: '#1e3a8a', marginBottom: 4 }}>📰 核心催化消息</div>
                {catalysts.length > 0 ? (
                  catalysts.slice(0, 2).map((c: any, idx: number) => (
                    <div key={idx} style={{ marginBottom: 4, wordBreak: 'break-word' }}>
                      • <b>[{c.source}{c.time ? ` ${c.time}` : ''}]</b> {c.title}
                    </div>
                  ))
                ) : (
                  <div style={{ color: '#475569', wordBreak: 'break-word' }}>• {brief.fallback_note}</div>
                )}
              </div>

              {watchpoints.length > 0 && (
                <div style={{ background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8, padding: '9px 12px', fontSize: 12, lineHeight: 1.6 }}>
                  <div style={{ fontWeight: 800, color: '#b45309', marginBottom: 4 }}>👀 下午观察要点</div>
                  {watchpoints.map((wp: string, i: number) => (
                    <div key={i} style={{ color: '#78350f' }}>{i + 1}. {wp}</div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </Col>

        <Col xs={24} lg={12}>
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {baseSnap && (
              <Card size="small" title={`🔄 对比 ${baseSnap.snap_time} 历史快照变化`}>
                <Row gutter={[10, 8]} style={{ fontSize: 12.5 }}>
                  <Col span={8}>
                    上证变化：
                    <b>
                      {curSh !== undefined && baseSnap.sh_pct !== undefined
                        ? `${(curSh - baseSnap.sh_pct) >= 0 ? '+' : ''}${(curSh - baseSnap.sh_pct).toFixed(2)}%`
                        : '--'}
                    </b>
                  </Col>
                  <Col span={8}>
                    创业板变化：
                    <b>
                      {curCy !== undefined && baseSnap.cy_pct !== undefined
                        ? `${(curCy - baseSnap.cy_pct) >= 0 ? '+' : ''}${(curCy - baseSnap.cy_pct).toFixed(2)}%`
                        : '--'}
                    </b>
                  </Col>
                  <Col span={8}>
                    上涨家数变化：
                    <b>
                      {(brSum.up_count ?? 0) - (baseSnap.up_count ?? 0) >= 0 ? '+' : ''}
                      {(brSum.up_count ?? 0) - (baseSnap.up_count ?? 0)} 家
                    </b>
                  </Col>
                  <Col span={8}>
                    涨停家数变化：
                    <b>
                      {(brSum.limit_up_count ?? 0) - (baseSnap.limit_up ?? 0) >= 0 ? '+' : ''}
                      {(brSum.limit_up_count ?? 0) - (baseSnap.limit_up ?? 0)} 家
                    </b>
                  </Col>
                  <Col span={16}>
                    预计全天量能变化：
                    <b>
                      {(volSum.est_full_day_yi ?? 0) - (baseSnap.est_full_day_yi ?? 0) >= 0 ? '+' : ''}
                      {((volSum.est_full_day_yi ?? 0) - (baseSnap.est_full_day_yi ?? 0)).toFixed(0)} 亿
                    </b>
                  </Col>
                </Row>
              </Card>
            )}

            {aiBrief?.brief_text ? (
              <Alert
                type="info"
                showIcon
                message={`AI 盘中即时简评（${aiBrief.snapshot_time} · ${aiBrief.model}）`}
                description={<div style={{ whiteSpace: 'pre-wrap', fontSize: 12.5, lineHeight: 1.65 }}>{aiBrief.brief_text}</div>}
              />
            ) : (
              <Alert
                type="info"
                showIcon
                message="点击右上角「生成 AI 盘中简评」，可一键输出 200 字通俗客观盘中诊断"
                description="提示：你可以先点击「定格当前快照」存下早盘盘面，下午再打开时就能直观对比全天资金回流或冲高回落。"
              />
            )}
          </Space>
        </Col>
      </Row>
    </Card>
  );
};
