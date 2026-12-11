import React from 'react';
import { A_DOWN_COLOR, A_DOWN_COLOR_DARK, A_UP_COLOR, A_UP_COLOR_DARK } from '../../api';

// 纯原生内联 SVG 分时迷你图（同时兼容工作台展示与对客 PNG 长图无损导出）
export const MiniIntradaySvg: React.FC<{
  points: Array<{ t: string; v: number; pct: number }>;
  prevClose: number;
  pct: number | null | undefined;
  width?: number;
  height?: number;
  dark?: boolean;
}> = ({ points, prevClose, pct, width = 160, height = 46, dark = false }) => {
  if (!points || points.length < 2) {
    return (
      <div style={{ height, display: 'flex', alignItems: 'center', fontSize: 11, color: '#94a3b8' }}>
        暂无分时轨迹
      </div>
    );
  }
  const vals = points.map((p) => p.v);
  const allVals = prevClose ? [...vals, prevClose] : vals;
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const span = Math.max(maxV - minV, (prevClose || 1) * 0.002);
  const padY = 5;
  const usableH = height - padY * 2;

  const toX = (i: number) => +((i / (points.length - 1)) * (width - 4) + 1).toFixed(1);
  const toY = (v: number) => +(padY + (1 - (v - minV) / span) * usableH).toFixed(1);

  const lineD = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${toX(i)},${toY(p.v)}`).join(' ');
  const lastX = toX(points.length - 1);
  const lastY = toY(points[points.length - 1].v);
  const baseY = prevClose ? toY(prevClose) : toY(vals[0]);
  const areaD = `${lineD} L${lastX},${height} L1,${height} Z`;
  const isUp = (pct ?? 0) >= 0;
  const stroke = isUp ? (dark ? A_UP_COLOR_DARK : A_UP_COLOR) : dark ? A_DOWN_COLOR_DARK : A_DOWN_COLOR;
  const fill = isUp
    ? dark
      ? 'rgba(242,99,99,0.16)'
      : 'rgba(201,42,42,0.09)'
    : dark
      ? 'rgba(61,214,140,0.16)'
      : 'rgba(24,121,78,0.09)';
  const baseStroke = dark ? 'rgba(255,255,255,0.20)' : '#CBD5E1';

  return (
    <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" style={{ display: 'block' }}>
      <line x1={0} y1={baseY} x2={width} y2={baseY} stroke={baseStroke} strokeWidth="1" strokeDasharray="3,3" />
      <path d={areaD} fill={fill} />
      <path d={lineD} fill="none" stroke={stroke} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={lastX} cy={lastY} r="2.6" fill={stroke} />
    </svg>
  );
};

// 机构研报级重点文本渲染：克制、清晰、等宽数字对齐
export const HighlightedText: React.FC<{ text: string; dark?: boolean }> = ({ text, dark = false }) => {
  if (!text) return null;
  const parts = text.split(/([+-]?\d+(?:\.\d+)?%|(?:\d+(?:\.\d+)?)\s*(?:亿元|亿|万亿|BP|基点)|利好|超预期|降准|降息|创新高|回落|风险|分化)/g);
  return (
    <>
      {parts.map((part, idx) => {
        if (!part) return null;
        if (/^\+\d/.test(part) || ['利好', '超预期', '降准', '降息', '创新高'].includes(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? A_UP_COLOR_DARK : A_UP_COLOR,
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        if (/^-\d/.test(part) || ['回落', '风险'].includes(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? A_DOWN_COLOR_DARK : A_DOWN_COLOR,
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        if (/\d/.test(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? '#FDE68A' : '#0F1D3A',
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
};
