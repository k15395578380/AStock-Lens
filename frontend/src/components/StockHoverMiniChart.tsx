import React, { useState } from 'react';
import { Popover, Spin, Typography } from 'antd';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, fmtPct, pctColor } from '../api';

const { Text } = Typography;

// 前端内存缓存（60 秒有效），避免反复悬停同一只个股重复请求
const curveCache = new Map<string, { ts: number; data: any }>();

const MiniCurveSvg: React.FC<{
  points: Array<{ time: string; price: number; pct: number }>;
  preClose?: number | null;
  pct?: number | null;
}> = ({ points, preClose, pct }) => {
  const width = 240;
  const height = 84;
  if (!points || points.length < 2) {
    return (
      <div style={{ width, height, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#94a3b8', fontSize: 12 }}>
        暂无当日分时走势
      </div>
    );
  }
  const vals = points.map((p) => p.price);
  const allVals = preClose ? [...vals, preClose] : vals;
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const span = Math.max(maxV - minV, (preClose || vals[0] || 1) * 0.004);
  const padY = 6;
  const usableH = height - padY * 2;
  const toX = (i: number) => +((i / (points.length - 1)) * width).toFixed(1);
  const toY = (v: number) => +(padY + (1 - (v - minV) / span) * usableH).toFixed(1);

  const lineD = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${toX(i)},${toY(p.price)}`).join(' ');
  const areaD = `${lineD} L${width},${height} L0,${height} Z`;
  const baseY = preClose ? toY(preClose) : toY(vals[0]);
  const isUp = (pct ?? 0) >= 0;
  const stroke = isUp ? A_UP_COLOR : A_DOWN_COLOR;
  const fill = isUp ? 'rgba(201,42,42,0.10)' : 'rgba(24,121,78,0.10)';

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ display: 'block' }}>
      <line x1={0} y1={baseY} x2={width} y2={baseY} stroke="#94a3b8" strokeWidth="1" strokeDasharray="3,3" />
      <path d={areaD} fill={fill} />
      <path d={lineD} fill="none" stroke={stroke} strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
};

interface StockHoverMiniChartProps {
  code: string;
  name?: string;
  isIndex?: boolean;
  children: React.ReactNode;
}

export const StockHoverMiniChart: React.FC<StockHoverMiniChartProps> = ({
  code,
  name,
  isIndex = false,
  children,
}) => {
  const [loading, setLoading] = useState(false);
  const [curve, setCurve] = useState<any>(null);

  const handleOpenChange = async (open: boolean) => {
    if (!open || !code) return;
    const key = `${isIndex ? 'idx' : 'stk'}:${code}`;
    const hit = curveCache.get(key);
    if (hit && Date.now() - hit.ts < 60_000) {
      setCurve(hit.data);
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetch(
        `/api/intraday/mini-curve?symbol=${encodeURIComponent(code)}&is_index=${isIndex ? 'true' : 'false'}`
      );
      curveCache.set(key, { ts: Date.now(), data: res });
      setCurve(res);
    } catch {
      setCurve({ available: false, points: [] });
    } finally {
      setLoading(false);
    }
  };

  const content = (
    <div className="stock-hover-mini" style={{ width: 252 }}>
      {loading && !curve ? (
        <div style={{ height: 96, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <Spin size="small" tip="加载分时..." />
        </div>
      ) : (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
            <span style={{ fontWeight: 700, fontSize: 13 }}>
              {name || curve?.name || code}{' '}
              <Text type="secondary" style={{ fontSize: 11 }}>{code}</Text>
            </span>
            {curve?.latest_price !== null && curve?.latest_price !== undefined && (
              <span style={{ color: pctColor(curve?.latest_pct), fontWeight: 700, fontSize: 12.5 }}>
                {curve.latest_price} ({fmtPct(curve.latest_pct)})
              </span>
            )}
          </div>
          <MiniCurveSvg points={curve?.points || []} preClose={curve?.pre_close} pct={curve?.latest_pct} />
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: '#94a3b8', marginTop: 2 }}>
            <span>09:30</span>
            <span>{curve?.date || ''} 分时</span>
            <span>15:00</span>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <Popover
      content={content}
      trigger="hover"
      mouseEnterDelay={0.22}
      onOpenChange={handleOpenChange}
      overlayInnerStyle={{ padding: '10px 12px' }}
    >
      <span style={{ cursor: 'pointer' }}>{children}</span>
    </Popover>
  );
};
