import React, { useState } from 'react';
import { AutoComplete, Empty, Space } from 'antd';
import { BellOutlined, DeleteOutlined, EditOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { apiFetch, fmtPct } from '../api';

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

export interface WatchItem {
  code: string;
  name?: string;
  cost?: number | null;
  shares?: number | null;
  alertHigh?: number | null;
  alertLow?: number | null;
}

export interface QuoteItem {
  code: string;
  name: string;
  price: number | null;
  pre_close: number | null;
  pct: number | null;
  high: number | null;
  low: number | null;
  amount_yi: number | null;
  amplitude_pct: number | null;
  is_etf: boolean;
}

interface Props {
  watchlist: WatchItem[];
  quotesMap: Record<string, QuoteItem>;
  flashMap: Record<string, 'up' | 'down'>;
  activeCode: string;
  activeIsIndex: boolean;
  presetLabels: Array<{ key: string; label: string }>;
  portfolioSummary: { hasPos: boolean; totalMv: number; pnl: number; pnlPct: number };
  onSelectSymbol: (code: string, name: string) => void;
  onAddCode: (code: string, name?: string) => void;
  onRemoveCode: (code: string) => void;
  onEditItem: (item: WatchItem) => void;
  onApplyPack: (packKey: string) => void;
}

export const TerminalLeftWatchlist: React.FC<Props> = ({
  watchlist,
  quotesMap,
  flashMap,
  activeCode,
  activeIsIndex,
  presetLabels,
  portfolioSummary,
  onSelectSymbol,
  onAddCode,
  onRemoveCode,
  onEditItem,
  onApplyPack,
}) => {
  const [searchText, setSearchText] = useState('');
  const [searchOptions, setSearchOptions] = useState<Array<{ value: string; label: React.ReactNode; code: string; name: string }>>([]);

  const handleSearchChange = async (val: string) => {
    setSearchText(val);
    const q = val.trim();
    if (!q) {
      setSearchOptions([]);
      return;
    }
    try {
      const res = await apiFetch<any>(`/api/sector-lens/search-stocks?q=${encodeURIComponent(q)}&limit=8`);
      const list = Array.isArray(res?.items) ? res.items : Array.isArray(res) ? res : [];
      setSearchOptions(
        list.map((it: any) => ({
          value: it.code,
          code: it.code,
          name: it.name,
          label: (
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5 }}>
              <span style={{ fontWeight: 600 }}>{it.name}</span>
              <span style={{ color: '#64748b', fontFamily: 'monospace' }}>{it.code}</span>
            </div>
          ),
        }))
      );
    } catch {
      setSearchOptions([]);
    }
  };

  return (
    <div className="term-panel">
      <div className="term-panel-header">
        <Space size={6}>
          <ThunderboltOutlined style={{ color: TERM_ACCENT }} />
          <span>自选报价矩阵</span>
          <span className="term-mono" style={{ fontSize: 11, color: '#475569' }}>({watchlist.length})</span>
        </Space>
        <Space size={4}>
          {presetLabels.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => onApplyPack(p.key)}
              style={{
                background: '#ffffff',
                border: '1px solid #cbd5e1',
                color: '#1e293b',
                borderRadius: 4,
                padding: '1px 6px',
                fontSize: 12,
                cursor: 'pointer',
              }}
            >
              {p.label}
            </button>
          ))}
        </Space>
      </div>

      <div style={{ padding: '8px 10px', borderBottom: '1px solid #e2e8f0' }}>
        <AutoComplete
          style={{ width: '100%' }}
          value={searchText}
          options={searchOptions}
          onSearch={handleSearchChange}
          onSelect={(_val, opt: any) => {
            onAddCode(opt.code, opt.name);
            setSearchText('');
          }}
          placeholder="输入代码/名称回车加自选（如 600519）"
          size="small"
          onKeyDown={(e) => {
            if (e.key === 'Enter' && /^\d{6}$/.test(searchText.trim())) {
              onAddCode(searchText.trim());
              setSearchText('');
            }
          }}
        />
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1fr) 74px 76px',
          padding: '5px 10px',
          fontSize: 11,
          color: '#64748b',
          borderBottom: '1px solid #e2e8f0',
          background: '#f8fafc',
        }}
      >
        <span>名称 / 代码</span>
        <span style={{ textAlign: 'right' }}>最新价</span>
        <span style={{ textAlign: 'right' }}>涨跌幅</span>
      </div>

      <div style={{ maxHeight: 560, overflowY: 'auto' }}>
        {watchlist.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无自选股" style={{ padding: 24 }} />
        ) : (
          watchlist.map((w) => {
            const q = quotesMap[w.code];
            const price = q?.price ?? null;
            const pct = q?.pct ?? null;
            const displayName = q?.name || w.name || w.code;
            const isActive = !activeIsIndex && activeCode === w.code;
            const flash = flashMap[w.code];
            const alertHit =
              price != null &&
              ((w.alertHigh != null && price >= w.alertHigh) || (w.alertLow != null && price <= w.alertLow));
            const pnlPct = w.cost && price != null ? ((price - w.cost) / w.cost) * 100 : null;

            return (
              <div
                key={w.code}
                className={`term-watch-row ${isActive ? 'active' : ''} ${
                  flash === 'up' ? 'term-flash-up' : flash === 'down' ? 'term-flash-down' : ''
                }`}
                onClick={() => onSelectSymbol(w.code, displayName)}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <span
                      style={{
                        fontWeight: 700,
                        fontSize: 15,
                        color: isActive ? TERM_ACCENT : '#0f172a',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {displayName}
                    </span>
                    {alertHit && <BellOutlined style={{ color: TERM_UP, fontSize: 11 }} />}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 1 }}>
                    <span className="term-mono" style={{ fontSize: 12.5, color: '#475569' }}>
                      {w.code}
                    </span>
                    {pnlPct != null && (
                      <span className="term-mono" style={{ fontSize: 12, color: termColor(pnlPct) }}>
                        盈{fmtPct(pnlPct, 1)}
                      </span>
                    )}
                    <span
                      style={{ marginLeft: 'auto', display: 'inline-flex', gap: 4 }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <EditOutlined
                        style={{ fontSize: 12.5, color: '#475569', cursor: 'pointer' }}
                        onClick={() => onEditItem(w)}
                      />
                      <DeleteOutlined
                        style={{ fontSize: 12.5, color: '#475569', cursor: 'pointer' }}
                        onClick={() => onRemoveCode(w.code)}
                      />
                    </span>
                  </div>
                </div>

                <div
                  className="term-mono"
                  style={{ textAlign: 'right', fontSize: 15.5, fontWeight: 800, color: termColor(pct) }}
                >
                  {price != null ? price.toFixed(2) : '--'}
                </div>

                <div style={{ textAlign: 'right' }}>
                  <span
                    className="term-mono"
                    style={{
                      display: 'inline-block',
                      minWidth: 68,
                      textAlign: 'center',
                      padding: '3px 6px',
                      borderRadius: 5,
                      fontSize: 13.5,
                      fontWeight: 800,
                      color: '#ffffff',
                      background:
                        pct == null
                          ? '#64748b'
                          : pct > 0
                            ? '#D91E2A'
                            : pct < 0
                              ? '#008A5E'
                              : '#64748b',
                    }}
                  >
                    {fmtPct(pct)}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>

      {portfolioSummary.hasPos && (
        <div
          className="term-mono"
          style={{
            padding: '8px 10px',
            background: '#f8fafc',
            borderTop: '1px solid #e2e8f0',
            display: 'flex',
            justifyContent: 'space-between',
            fontSize: 13.5,
          }}
        >
          <span style={{ color: '#475569' }}>
            持仓市值 <b style={{ color: '#0f172a' }}>{(portfolioSummary.totalMv / 10000).toFixed(2)}万</b>
          </span>
          <span style={{ color: termColor(portfolioSummary.pnl), fontWeight: 700 }}>
            {portfolioSummary.pnl >= 0 ? '+' : ''}
            {portfolioSummary.pnl.toFixed(0)} ({fmtPct(portfolioSummary.pnlPct)})
          </span>
        </div>
      )}
    </div>
  );
};
