import React from 'react';

// 纯原生内联 SVG 分时迷你图（同时兼容工作台展示与对客 PNG 长图无损导出）
export const MiniIntradaySvg: React.FC<{
  points: Array<{ t: string; v: number; pct: number }>;
  prevClose: number;
  pct: number | null | undefined;
  width?: number;
  height?: number;
}> = ({ points, prevClose, pct, width = 160, height = 46 }) => {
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
  const padY = 4;
  const usableH = height - padY * 2;

  const toX = (i: number) => +((i / (points.length - 1)) * width).toFixed(1);
  const toY = (v: number) => +(padY + (1 - (v - minV) / span) * usableH).toFixed(1);

  const lineD = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${toX(i)},${toY(p.v)}`).join(' ');
  const baseY = prevClose ? toY(prevClose) : toY(vals[0]);
  const areaD = `${lineD} L${width},${height} L0,${height} Z`;
  const isUp = (pct ?? 0) >= 0;
  const stroke = isUp ? '#cf1322' : '#16a34a';
  const fill = isUp ? 'rgba(207,19,34,0.10)' : 'rgba(22,163,74,0.10)';

  return (
    <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" style={{ display: 'block' }}>
      <line x1={0} y1={baseY} x2={width} y2={baseY} stroke="#94a3b8" strokeWidth="1" strokeDasharray="3,3" />
      <path d={areaD} fill={fill} />
      <path d={lineD} fill="none" stroke={stroke} strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
};

// 自动将文本中的关键数字、涨跌幅与重点词做醒目高亮渲染
export const HighlightedText: React.FC<{ text: string }> = ({ text }) => {
  if (!text) return null;
  const parts = text.split(/([+-]?\d+(?:\.\d+)?%|(?:\d+(?:\.\d+)?)\s*(?:亿元|亿|万亿|BP|基点)|利好|超预期|降准|降息|创新高|回落|风险|分化)/g);
  return (
    <>
      {parts.map((part, idx) => {
        if (!part) return null;
        if (/^\+\d/.test(part) || ['利好', '超预期', '降准', '降息', '创新高'].includes(part)) {
          return (
            <span key={idx} style={{ color: '#cf1322', fontWeight: 700, background: '#fff1f0', padding: '0 3px', borderRadius: 3 }}>
              {part}
            </span>
          );
        }
        if (/^-\d/.test(part) || ['回落', '风险'].includes(part)) {
          return (
            <span key={idx} style={{ color: '#15803d', fontWeight: 700, background: '#f0fdf4', padding: '0 3px', borderRadius: 3 }}>
              {part}
            </span>
          );
        }
        if (/\d/.test(part)) {
          return (
            <span key={idx} style={{ color: '#1d4ed8', fontWeight: 700 }}>
              {part}
            </span>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
};
