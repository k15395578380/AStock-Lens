import React, { useState } from 'react';
import { Alert, Button, Card, Input, Space, Tabs, message } from 'antd';
import {
  CopyOutlined,
  DownloadOutlined,
  EditOutlined,
  FileImageOutlined,
  PrinterOutlined,
  RobotOutlined,
  SoundOutlined,
} from '@ant-design/icons';
import { fmtPct } from '../../api';
import { HighlightedText, MiniIntradaySvg } from './MorningShared';

interface MorningClientCardProps {
  ws: any;
  columnTitle: string;
  authorTag: string;
  complianceFooter: string;
  pickedNewsItems: any[];
  aiCardNews: any[] | null;
  wechatCopy: string;
  onChangeWechatCopy: (v: string) => void;
  dividendScript: string;
  onChangeDividendScript: (v: string) => void;
  growthScript: string;
  onChangeGrowthScript: (v: string) => void;
  viewInterpretation: string;
  viewOptimistic: string;
  viewBase: string;
  viewCautious: string;
  polishingViewpoint: boolean;
  onChangeViewpoint: (field: 'interpretation' | 'optimistic' | 'base' | 'cautious', val: string) => void;
  onPolishViewpoint: () => void;
}

export const MorningClientCard: React.FC<MorningClientCardProps> = ({
  ws,
  columnTitle,
  authorTag,
  complianceFooter,
  pickedNewsItems,
  aiCardNews,
  wechatCopy,
  onChangeWechatCopy,
  dividendScript,
  onChangeDividendScript,
  growthScript,
  onChangeGrowthScript,
  viewInterpretation,
  viewOptimistic,
  viewBase,
  viewCautious,
  polishingViewpoint,
  onChangeViewpoint,
  onPolishViewpoint,
}) => {
  const [exportingImg, setExportingImg] = useState<boolean>(false);

  const intradayList: any[] = ws?.overseas_intraday || [];
  const anchors: any[] = ws?.global_anchors || [];
  const rateAnchors = anchors.filter((a) => a.category === 'fx' || a.category === 'rate');
  const newsList: any[] = ws?.overnight_news || [];
  const keyPoints: any[] = ws?.key_points || [];
  const cardSpec = ws?.drafts?.card_spec || {};
  const snap = ws?.yesterday_snapshot || {};
  const topInds: any[] = snap.industry_rank?.top || [];
  const botInds: any[] = snap.industry_rank?.bottom || [];

  const copyText = async (txt: string, label: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      message.success(`已复制「${label}」，可直接粘贴发送给客户`);
    } catch {
      message.warning('复制受限，请选中文本框内容按 Command+C 复制');
    }
  };

  const handlePrintCard = () => {
    const el = document.getElementById('clean-morning-card');
    if (!el) return;
    const win = window.open('', '_blank', 'width=700,height=960');
    if (!win) return;
    win.document.write(`
      <html>
        <head>
          <title>${columnTitle} - ${ws?.today_date || ''}</title>
          <style>
            body { margin: 20px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; background: #fff; }
          </style>
        </head>
        <body>${el.outerHTML}<script>setTimeout(() => window.print(), 250);</script></body>
      </html>
    `);
    win.document.close();
  };

  const handleExportPng = async (copyToClipboard = false) => {
    const el = document.getElementById('clean-morning-card');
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
        message.success('高清图文晨报已复制到剪贴板，直接在微信对话框按 Command+V 即可发送！');
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${columnTitle}_${ws?.today_date || '盘前'}.png`;
        a.click();
        URL.revokeObjectURL(url);
        message.success(`已下载高清对客长图：${columnTitle}_${ws?.today_date || ''}.png`);
      }
    } catch {
      handlePrintCard();
    } finally {
      setExportingImg(false);
    }
  };

  const displayNews =
    aiCardNews && aiCardNews.length > 0
      ? aiCardNews
      : (pickedNewsItems.length > 0 ? pickedNewsItems.slice(0, 6) : newsList.slice(0, 4)).map((n: any) => ({
          tag: n.level === 'P1' ? '重点' : n.sentiment || '资讯',
          title: n.headline,
          detail: n.detail || '',
          sector: n.sector || '宏观与市场综合',
          pub_time: n.pub_time || '',
          source: n.source || '财联社电报',
        }));

  return (
    <Card bodyStyle={{ padding: '8px 20px 20px' }}>
      <Tabs
        defaultActiveKey="visual_card"
        items={[
          {
            key: 'visual_card',
            label: (
              <span>
                <FileImageOutlined /> ① 图文重点标注晨报卡（推荐 · 一键导出图片发客户）
              </span>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Alert
                  type="info"
                  showIcon
                  message="专为客户手机阅读设计：内置外盘分时走势图、三大核心看点色块与数字高亮，零私人账户痕迹"
                  action={
                    <Space wrap>
                      <Button type="primary" icon={<CopyOutlined />} loading={exportingImg} onClick={() => handleExportPng(true)}>
                        复制长图直发微信
                      </Button>
                      <Button icon={<DownloadOutlined />} loading={exportingImg} onClick={() => handleExportPng(false)}>
                        下载 PNG 长图
                      </Button>
                      <Button size="small" icon={<PrinterOutlined />} onClick={handlePrintCard}>
                        PDF
                      </Button>
                    </Space>
                  }
                />

                <Card
                  size="small"
                  type="inner"
                  title="✍️ 我的盘前观点与三态观察（自己填写 · 实时同步长卡 · 支持 AI 润色）"
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<RobotOutlined />}
                      loading={polishingViewpoint}
                      onClick={onPolishViewpoint}
                    >
                      AI 润色我的观点
                    </Button>
                  }
                  bodyStyle={{ padding: '10px 12px' }}
                >
                  <Space direction="vertical" size={8} style={{ width: '100%' }}>
                    <Input.TextArea
                      rows={2}
                      placeholder="填写市场传导逻辑 / 今日核心观点..."
                      value={viewInterpretation}
                      onChange={(e) => onChangeViewpoint('interpretation', e.target.value)}
                      style={{ fontSize: 12.5 }}
                    />
                    <Input
                      size="small"
                      addonBefore="🟢 乐观情形"
                      placeholder="填乐观触发条件与应对..."
                      value={viewOptimistic}
                      onChange={(e) => onChangeViewpoint('optimistic', e.target.value)}
                    />
                    <Input
                      size="small"
                      addonBefore="🟡 基准情形"
                      placeholder="填基准震荡/轮动预期..."
                      value={viewBase}
                      onChange={(e) => onChangeViewpoint('base', e.target.value)}
                    />
                    <Input
                      size="small"
                      addonBefore="🔴 审慎情形"
                      placeholder="填审慎防守信号与风控提示..."
                      value={viewCautious}
                      onChange={(e) => onChangeViewpoint('cautious', e.target.value)}
                    />
                  </Space>
                </Card>

                <div
                  id="clean-morning-card"
                  style={{
                    maxWidth: 650,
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
                  <div style={{ background: 'linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%)', color: '#ffffff', padding: '18px 22px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div>
                        <div style={{ fontSize: 23, fontWeight: 800, letterSpacing: 1 }}>{columnTitle}</div>
                        <div style={{ fontSize: 12.5, opacity: 0.85, marginTop: 3 }}>
                          {cardSpec.subtitle || '晨间客观资讯 · 外盘分时映射 · 盘面三态观察'}
                        </div>
                      </div>
                      <div style={{ textAlign: 'right' }}>
                        <div style={{ fontSize: 15, fontWeight: 800, color: '#fbbf24' }}>{ws?.today_date}</div>
                        <div style={{ fontSize: 12, opacity: 0.85, marginTop: 2 }}>{authorTag}</div>
                      </div>
                    </div>
                  </div>

                  <div style={{ padding: '16px 22px', display: 'flex', flexDirection: 'column', gap: 15 }}>
                    {keyPoints.length > 0 && (
                      <div style={{ background: '#fffbeb', border: '1.5px solid #fcd34d', borderRadius: 10, padding: '12px 14px' }}>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: '#b45309', marginBottom: 8 }}>
                          🎯 今日 30 秒核心看点速读（重点标注）
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                          {keyPoints.map((kp: any, idx: number) => (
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
                              <div style={{ fontSize: 11.5, color: '#78350f', marginLeft: 52, marginTop: 1 }}>↳ {kp.hint}</div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {intradayList.length > 0 && (
                      <div>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 8 }}>
                          🌍 隔夜全球核心指数分时走势与跨市场锚点
                        </div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
                          {intradayList.map((it: any) => {
                            const up = (it.pct ?? 0) >= 0;
                            return (
                              <div key={it.code} style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '7px 9px' }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
                                  <b style={{ color: '#1e293b' }}>{it.name}</b>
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
                                    {fmtPct(it.pct)}
                                  </span>
                                </div>
                                <div style={{ fontSize: 12, color: '#475569', fontWeight: 600, marginBottom: 2 }}>{it.last}</div>
                                <MiniIntradaySvg points={it.points} prevClose={it.prev_close} pct={it.pct} height={34} />
                              </div>
                            );
                          })}
                          {rateAnchors.slice(0, 1).map((_ra: any, idx: number) => (
                            <div
                              key={idx}
                              style={{
                                background: '#f8fafc',
                                border: '1px solid #e2e8f0',
                                borderRadius: 8,
                                padding: '7px 9px',
                                display: 'flex',
                                flexDirection: 'column',
                                justifyContent: 'space-between',
                              }}
                            >
                              <div style={{ fontSize: 12, fontWeight: 700, color: '#1e293b' }}>汇率与长债锚</div>
                              {rateAnchors.slice(0, 3).map((r: any, j: number) => (
                                <div key={j} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5 }}>
                                  <span style={{ color: '#64748b' }}>{r.name.replace('收益率', '')}</span>
                                  <b style={{ color: '#0f172a' }}>{r.value}</b>
                                </div>
                              ))}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {(topInds.length > 0 || (snap.indices || []).length > 0) && (
                      <div>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 8 }}>
                          📊 A 股上一交易日量价定格（成交约 <span style={{ color: '#cf1322' }}>{snap.total_turnover_yi ?? '--'} 亿</span>）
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
                    )}

                    <div>
                      <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 6 }}>
                        📰 昨夜今晨重点政策与产业资讯（已核实客观事实）
                      </div>
                      <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12.5, lineHeight: 1.65 }}>
                        {displayNews.map((n: any, i: number) => {
                          const tagTxt = n.tag || '资讯';
                          const isWarm = ['利好', '偏暖'].includes(tagTxt);
                          const isCold = ['利空', '审慎'].includes(tagTxt);
                          const isKey = tagTxt === '重点';
                          const badgeBg = isWarm ? '#fee2e2' : isCold ? '#dcfce7' : isKey ? '#fef3c7' : '#e0f2fe';
                          const badgeColor = isWarm ? '#b91c1c' : isCold ? '#15803d' : isKey ? '#b45309' : '#0369a1';
                          return (
                            <div key={i} style={{ marginBottom: 10 }}>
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
                              {n.detail && (
                                <div style={{ fontSize: 11.5, color: '#334155', marginLeft: 42, marginTop: 2, lineHeight: 1.55 }}>
                                  具体内容：<HighlightedText text={n.detail} />
                                </div>
                              )}
                              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 11.5, marginLeft: 42, marginTop: 2 }}>
                                {n.sector && (
                                  <span style={{ color: '#1d4ed8' }}>
                                    涉及行业/方向：<b>{n.sector}</b>
                                  </span>
                                )}
                                {(n.pub_time || n.source) && (
                                  <span style={{ color: '#64748b' }}>
                                    出处：{n.source || '公开电报'}{n.pub_time ? ` · ${String(n.pub_time).slice(0, 16)}` : ''}
                                  </span>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    <div>
                      <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1e3a8a', marginBottom: 6 }}>
                        🧭 市场传导逻辑与今日三态观察路标
                      </div>
                      <div style={{ fontSize: 12.5, color: '#334155', marginBottom: 8, lineHeight: 1.6 }}>
                        <HighlightedText text={viewInterpretation || cardSpec.interpretation || ''} />
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {[
                          { tag: '🟢 乐观情形', desc: viewOptimistic, border: '#16a34a', bg: '#f0fdf4' },
                          { tag: '🟡 基准情形', desc: viewBase, border: '#eab308', bg: '#fefce8' },
                          { tag: '🔴 审慎情形', desc: viewCautious, border: '#dc2626', bg: '#fef2f2' },
                        ].map((sc, i) => (
                          <div
                            key={i}
                            style={{
                              padding: '7px 10px',
                              borderRadius: 6,
                              borderLeft: `4px solid ${sc.border}`,
                              background: sc.bg,
                              fontSize: 12.5,
                            }}
                          >
                            <b>{sc.tag}：</b>
                            <HighlightedText text={sc.desc || ''} />
                          </div>
                        ))}
                      </div>
                    </div>

                    <div style={{ borderTop: '1px dashed #cbd5e1', paddingTop: 10, fontSize: 11.5, color: '#64748b', lineHeight: 1.5 }}>
                      {complianceFooter || cardSpec.compliance_footer}
                    </div>
                  </div>
                </div>
              </Space>
            ),
          },
          {
            key: 'wechat',
            label: (
              <span>
                <EditOutlined /> ② 微信纯文字重点版（可微调复制）
              </span>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Alert
                  type="success"
                  showIcon
                  message="已加入 🔴30秒核心看点 与 重点符号标注，适合直接复制粘贴到客户微信群"
                  action={
                    <Button type="primary" icon={<CopyOutlined />} onClick={() => copyText(wechatCopy, `${columnTitle}微信早报`)}>
                      一键复制发微信
                    </Button>
                  }
                />
                <Input.TextArea
                  rows={18}
                  value={wechatCopy}
                  onChange={(e) => onChangeWechatCopy(e.target.value)}
                  style={{ fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif', fontSize: 13.5, lineHeight: 1.7 }}
                />
              </Space>
            ),
          },
          {
            key: 'tiered',
            label: (
              <span>
                <SoundOutlined /> ③ 分层客户 1对1 口径（稳健 vs 成长）
              </span>
            ),
            children: (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Card
                  size="small"
                  style={{ borderLeft: '4px solid #1677ff' }}
                  title="🛡️ 面向【稳健 / 红利收息型客户】沟通口径（持有银行、水电、高股息、固收+）"
                  extra={
                    <Button size="small" type="primary" ghost icon={<CopyOutlined />} onClick={() => copyText(dividendScript, '稳健型客户沟通口径')}>
                      复制话术
                    </Button>
                  }
                >
                  <Input.TextArea rows={5} value={dividendScript} onChange={(e) => onChangeDividendScript(e.target.value)} style={{ fontSize: 13.5, lineHeight: 1.65 }} />
                </Card>

                <Card
                  size="small"
                  style={{ borderLeft: '4px solid #7c3aed' }}
                  title="🚀 面向【进取 / 硬科技成长型客户】沟通口径（持有半导体、AI算力、新能源、宽基）"
                  extra={
                    <Button size="small" type="primary" ghost icon={<CopyOutlined />} onClick={() => copyText(growthScript, '进取型客户沟通口径')}>
                      复制话术
                    </Button>
                  }
                >
                  <Input.TextArea rows={5} value={growthScript} onChange={(e) => onChangeGrowthScript(e.target.value)} style={{ fontSize: 13.5, lineHeight: 1.65 }} />
                </Card>
              </Space>
            ),
          },
        ]}
      />
    </Card>
  );
};
