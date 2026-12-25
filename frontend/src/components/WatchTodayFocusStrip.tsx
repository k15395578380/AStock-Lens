import React, { useMemo } from 'react';
import { Tag } from 'antd';
import { BellFilled, CompassOutlined } from '@ant-design/icons';
import { fmtPct } from '../api';
import { QuoteItem, WatchItem } from './TerminalLeftWatchlist';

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

interface FocusStockChip {
  code: string;
  name: string;
  price: number | null;
  pct: number | null;
  reason: string;
  isAlert: boolean;
}

interface Props {
  indices: any[];
  upCnt: number;
  downCnt: number;
  turnoverYi: number | null;
  sentiment: any;
  topSectorName?: string;
  topSectorPct?: number | null;
  continuityVerdict?: string;
  watchlist: WatchItem[];
  quotesMap: Record<string, QuoteItem>;
  streamLive: boolean;
  updatedAt?: string;
  onSelectStock: (code: string, name: string) => void;
}

export const WatchTodayFocusStrip: React.FC<Props> = ({
  indices,
  upCnt,
  downCnt,
  turnoverYi,
  sentiment,
  topSectorName,
  topSectorPct,
  continuityVerdict,
  watchlist,
  quotesMap,
  streamLive,
  updatedAt,
  onSelectStock,
}) => {
  const headline = useMemo(() => {
    if (continuityVerdict && continuityVerdict.trim().length > 4) {
      return continuityVerdict.trim();
    }
    const sh = indices.find((x) => String(x.name || '').includes('上证')) || indices[0];
    const shPct = sh ? Number(sh.pct ?? sh.change_pct ?? 0) : null;
    const total = upCnt + downCnt;
    const upRatio = total > 0 ? upCnt / total : 0.5;

    let tone = '震荡分化';
    if (shPct != null) {
      if (shPct >= 0.8 && upRatio >= 0.6) tone = '普涨偏强';
      else if (shPct <= -0.8 && upRatio <= 0.38) tone = '普跌承压';
      else if (upRatio >= 0.6) tone = '个股活跃修复';
      else if (upRatio <= 0.38) tone = '亏钱效应偏强，谨慎防守';
    }

    const parts: string[] = [`大盘${tone}`];
    if (sh && shPct != null) {
      parts.push(`${sh.name} ${fmtPct(shPct)}`);
    }
    if (total > 0) {
      parts.push(`涨跌 ${upCnt}:${downCnt}`);
    }
    if (turnoverYi != null) {
      parts.push(`成交 ${Number(turnoverYi).toFixed(0)}亿`);
    }
    if (sentiment?.cycle_phase) {
      parts.push(`短线${sentiment.cycle_phase}`);
    }
    if (topSectorName) {
      parts.push(`领涨：${topSectorName}${topSectorPct != null ? `(${fmtPct(topSectorPct)})` : ''}`);
    }
    return parts.join(' · ');
  }, [continuityVerdict, indices, upCnt, downCnt, turnoverYi, sentiment, topSectorName, topSectorPct]);

  const topThreeStocks: FocusStockChip[] = useMemo(() => {
    const candidates: Array<FocusStockChip & { priority: number }> = [];

    for (const w of watchlist) {
      const q = quotesMap[w.code];
      const px = q?.price ?? null;
      const pct = q?.pct ?? null;
      const name = q?.name || w.name || w.code;

      const hitHigh = px != null && w.alertHigh != null && w.alertHigh > 0 && px >= w.alertHigh;
      const hitLow = px != null && w.alertLow != null && w.alertLow > 0 && px <= w.alertLow;

      if (hitHigh || hitLow) {
        candidates.push({
          code: w.code,
          name,
          price: px,
          pct,
          reason: hitHigh ? `触高价线 ${w.alertHigh}` : `触低价线 ${w.alertLow}`,
          isAlert: true,
          priority: 1000 + Math.abs(pct ?? 0),
        });
        continue;
      }

      const hasPos = Boolean(w.cost && w.shares && w.cost > 0 && w.shares > 0);
      const absPct = Math.abs(pct ?? 0);
      let reason = '核心自选';
      if (pct != null && absPct >= 3) {
        reason = pct > 0 ? '自选领涨' : '自选异动回撤';
      } else if (hasPos && px != null && w.cost) {
        const pnlPct = ((px - w.cost) / w.cost) * 100;
        reason = `持仓 ${fmtPct(pnlPct, 1)}`;
      }

      candidates.push({
        code: w.code,
        name,
        price: px,
        pct,
        reason,
        isAlert: false,
        priority: (hasPos ? 100 : 0) + absPct,
      });
    }

    candidates.sort((a, b) => b.priority - a.priority);
    return candidates.slice(0, 3);
  }, [watchlist, quotesMap]);

  return (
    <div
      style={{
        background: 'linear-gradient(90deg, #eff6ff 0%, #ffffff 55%, #f8fafc 100%)',
        border: '1px solid #bfdbfe',
        borderLeft: `4px solid ${TERM_ACCENT}`,
        borderRadius: 8,
        padding: '8px 12px',
        marginBottom: 10,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: 8,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 260, flex: '1 1 360px' }}>
        <Tag color="blue" style={{ margin: 0, fontWeight: 800 }}>
          <CompassOutlined /> 今日先看
        </Tag>
        <span style={{ fontSize: 13.5, fontWeight: 800, color: '#0f172a', lineHeight: 1.4 }}>{headline}</span>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: '#475569' }}>重点关注：</span>
        {topThreeStocks.length === 0 ? (
          <span style={{ fontSize: 12, color: '#64748b' }}>添加自选股后自动提炼</span>
        ) : (
          topThreeStocks.map((item) => (
            <div
              key={item.code}
              onClick={() => onSelectStock(item.code, item.name)}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 5,
                padding: '2px 9px',
                borderRadius: 999,
                cursor: 'pointer',
                background: item.isAlert ? '#fff1f2' : '#ffffff',
                border: item.isAlert ? `1.5px solid ${TERM_UP}` : '1px solid #cbd5e1',
                fontSize: 12.5,
              }}
            >
              {item.isAlert && <BellFilled style={{ color: TERM_UP, fontSize: 11 }} />}
              <span style={{ fontWeight: 800, color: '#0f172a' }}>{item.name}</span>
              <span className="term-mono" style={{ fontWeight: 800, color: termColor(item.pct) }}>
                {fmtPct(item.pct)}
              </span>
              <span style={{ fontSize: 11.5, color: item.isAlert ? TERM_UP : '#475569', fontWeight: 600 }}>
                · {item.reason}
              </span>
            </div>
          ))
        )}
        <span className="term-mono" style={{ fontSize: 11, color: '#64748b', marginLeft: 4 }}>
          {streamLive ? '⚡秒级推送' : '轮询就绪'}
          {updatedAt ? ` · ${updatedAt}` : ''}
        </span>
      </div>
    </div>
  );
};
