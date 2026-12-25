import React, { useCallback, useEffect, useState } from 'react';
import { Button, Card, Empty, Input, InputNumber, Select, Space, Table, Tag, Tooltip, Typography } from 'antd';
import { FilterOutlined, PlusOutlined, RadarChartOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { apiFetch, fmtPct, pctColor } from '../api';
import { StockHoverMiniChart } from './StockHoverMiniChart';

const { Text } = Typography;

interface ScreenerRow {
  code: string;
  name: string;
  board: string;
  price: number;
  pct: number;
  amount_yi: number | null;
  turnover: number | null;
  amplitude_pct: number | null;
  vol_ratio: number | null;
  mkt_cap_yi: number | null;
  pe: number | null;
}

interface ClientScreenerCardProps {
  watchlistCodes: Set<string>;
  onAddWatchlist: (code: string, name?: string) => void;
}

const PRESET_TABS = [
  { id: 'main_up', label: '放量主升', tip: '涨幅 3%~7% · 成交 ≥5亿' },
  { id: 'limit_surge', label: '强势冲板', tip: '涨幅 ≥8% · 成交 ≥3亿' },
  { id: 'pullback', label: '放量低吸', tip: '涨幅 -5%~-1.5% · 成交 ≥3亿' },
  { id: 'high_turnover', label: '高换手活跃', tip: '换手 ≥8% · 成交 ≥5亿' },
  { id: 'turnover_top', label: '成交额风向标', tip: '成交额 ≥10亿 全市场 Top' },
];

export const ClientScreenerCard: React.FC<ClientScreenerCardProps> = ({
  watchlistCodes,
  onAddWatchlist,
}) => {
  const navigate = useNavigate();

  const [preset, setPreset] = useState<string>('main_up');
  const [keyword, setKeyword] = useState<string>('');
  const [board, setBoard] = useState<string>('all');
  const [minPct, setMinPct] = useState<number | null>(null);
  const [maxPct, setMaxPct] = useState<number | null>(null);
  const [minAmountYi, setMinAmountYi] = useState<number | null>(null);
  const [sortBy, setSortBy] = useState<string>('amount_yi');

  const [loading, setLoading] = useState<boolean>(false);
  const [rows, setRows] = useState<ScreenerRow[]>([]);
  const [matchedCount, setMatchedCount] = useState<number>(0);
  const [updatedAt, setUpdatedAt] = useState<string>('');
  const [sourceMode, setSourceMode] = useState<string>('');

  const runScreener = useCallback(
    async (opts?: {
      nextPreset?: string;
      nextKeyword?: string;
      nextBoard?: string;
      nextMinPct?: number | null;
      nextMaxPct?: number | null;
      nextMinAmountYi?: number | null;
      nextSortBy?: string;
    }) => {
      const p = opts?.nextPreset !== undefined ? opts.nextPreset : preset;
      const kw = opts?.nextKeyword !== undefined ? opts.nextKeyword : keyword;
      const bd = opts?.nextBoard !== undefined ? opts.nextBoard : board;
      const mnP = opts?.nextMinPct !== undefined ? opts.nextMinPct : minPct;
      const mxP = opts?.nextMaxPct !== undefined ? opts.nextMaxPct : maxPct;
      const mnA = opts?.nextMinAmountYi !== undefined ? opts.nextMinAmountYi : minAmountYi;
      const sb = opts?.nextSortBy !== undefined ? opts.nextSortBy : sortBy;

      const qs = new URLSearchParams();
      if (p) qs.set('preset', p);
      if (kw.trim()) qs.set('keyword', kw.trim());
      if (bd && bd !== 'all') qs.set('board', bd);
      if (mnP !== null && mnP !== undefined) qs.set('min_pct', String(mnP));
      if (mxP !== null && mxP !== undefined) qs.set('max_pct', String(mxP));
      if (mnA !== null && mnA !== undefined) qs.set('min_amount_yi', String(mnA));
      qs.set('sort_by', sb || 'amount_yi');
      qs.set('limit', '20');

      setLoading(true);
      try {
        const res = await apiFetch<any>(`/api/client/screener?${qs.toString()}`);
        setRows(res?.items || []);
        setMatchedCount(Number(res?.matched_count || 0));
        setUpdatedAt(res?.updated_at || '');
        setSourceMode(res?.source_mode || '');
      } catch {
        setRows([]);
        setMatchedCount(0);
      } finally {
        setLoading(false);
      }
    },
    [preset, keyword, board, minPct, maxPct, minAmountYi, sortBy],
  );

  useEffect(() => {
    runScreener({ nextPreset: 'main_up' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSelectPreset = (id: string) => {
    setPreset(id);
    setMinPct(null);
    setMaxPct(null);
    setMinAmountYi(null);
    const defaultSort = id === 'limit_surge' ? 'pct' : id === 'high_turnover' ? 'turnover' : 'amount_yi';
    setSortBy(defaultSort);
    runScreener({
      nextPreset: id,
      nextMinPct: null,
      nextMaxPct: null,
      nextMinAmountYi: null,
      nextSortBy: defaultSort,
    });
  };

  const handleCustomFilter = () => {
    const hasCustomRange = minPct !== null || maxPct !== null || minAmountYi !== null;
    const activePreset = hasCustomRange ? '' : preset;
    if (hasCustomRange) setPreset('');
    runScreener({ nextPreset: activePreset });
  };

  const columns = [
    {
      title: '标的 / 板块（悬停看分时）',
      key: 'name',
      width: 175,
      render: (_: any, r: ScreenerRow) => (
        <StockHoverMiniChart code={r.code} name={r.name} isIndex={false}>
          <div>
            <Space size={4}>
              <b style={{ borderBottom: '1px dotted #94A3B8' }}>{r.name}</b>
              <Text type="secondary" style={{ fontSize: 11.5 }}>{r.code}</Text>
            </Space>
            <div style={{ fontSize: 11, color: '#64748B' }}>{r.board}</div>
          </div>
        </StockHoverMiniChart>
      ),
    },
    {
      title: '现价',
      dataIndex: 'price',
      width: 82,
      align: 'right' as const,
      render: (v: number) => (
        <span className="financial-num" style={{ fontWeight: 700 }}>
          {v != null ? v.toFixed(v < 10 ? 3 : 2) : '--'}
        </span>
      ),
    },
    {
      title: '涨跌幅',
      dataIndex: 'pct',
      width: 90,
      align: 'right' as const,
      render: (v: number) => (
        <span className="financial-num" style={{ fontWeight: 700, color: pctColor(v) }}>
          {fmtPct(v)}
        </span>
      ),
    },
    {
      title: '成交额',
      dataIndex: 'amount_yi',
      width: 90,
      align: 'right' as const,
      render: (v: number | null) => (
        <span className="financial-num" style={{ fontWeight: 600 }}>
          {v !== null ? `${v.toFixed(1)}亿` : '--'}
        </span>
      ),
    },
    {
      title: '换手 / 振幅',
      key: 'ta',
      width: 110,
      align: 'right' as const,
      render: (_: any, r: ScreenerRow) => (
        <div style={{ fontSize: 12, color: '#475569' }}>
          <div>{r.turnover !== null ? `换 ${r.turnover.toFixed(1)}%` : '--'}</div>
          <div style={{ fontSize: 11, color: '#64748B' }}>
            {r.amplitude_pct !== null ? `振 ${r.amplitude_pct.toFixed(1)}%` : '--'}
          </div>
        </div>
      ),
    },
    {
      title: '总市值 / PE',
      key: 'mv',
      width: 110,
      align: 'right' as const,
      render: (_: any, r: ScreenerRow) => (
        <div style={{ fontSize: 12, color: '#475569' }}>
          <div>{r.mkt_cap_yi !== null ? `${Math.round(r.mkt_cap_yi)}亿` : '--'}</div>
          <div style={{ fontSize: 11, color: '#64748B' }}>
            {r.pe !== null ? `PE ${r.pe.toFixed(1)}` : '--'}
          </div>
        </div>
      ),
    },
    {
      title: '操作',
      key: 'act',
      width: 140,
      render: (_: any, r: ScreenerRow) => {
        const added = watchlistCodes.has(r.code);
        return (
          <Space size={4}>
            <Button
              size="small"
              type={added ? 'default' : 'primary'}
              ghost={!added}
              disabled={added}
              icon={<PlusOutlined />}
              onClick={() => onAddWatchlist(r.code, r.name)}
            >
              {added ? '已自选' : '自选'}
            </Button>
            <Tooltip title="一键拉取该股白盒估值体检报告">
              <Button
                size="small"
                icon={<RadarChartOutlined />}
                onClick={() => navigate(`/stock-research?q=${encodeURIComponent(r.code)}`)}
              >
                体检
              </Button>
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  return (
    <Card
      size="small"
      title={
        <Space wrap size={8}>
          <FilterOutlined style={{ color: '#0F766E' }} />
          <span>盘中实时异动选股雷达（全市场多维筛选 · 零配额限制）</span>
          {updatedAt && (
            <Text type="secondary" style={{ fontSize: 11.5, fontWeight: 400 }}>
              更新 {updatedAt} · 命中 {matchedCount} 只
              {sourceMode === 'local_snapshot' ? '（本地收盘快照）' : ''}
            </Text>
          )}
        </Space>
      }
      extra={
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => runScreener()}>
          刷新筛选
        </Button>
      }
    >
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        {/* 一键预设策略 */}
        <Space wrap size={6}>
          <Text type="secondary" style={{ fontSize: 12 }}>一键策略：</Text>
          {PRESET_TABS.map((t) => (
            <Tooltip key={t.id} title={t.tip}>
              <Tag.CheckableTag
                checked={preset === t.id}
                onChange={() => handleSelectPreset(t.id)}
                style={{
                  border: '1px solid #CBD5E1',
                  padding: '2px 10px',
                  borderRadius: 14,
                  fontSize: 12,
                }}
              >
                {t.label}
              </Tag.CheckableTag>
            </Tooltip>
          ))}
        </Space>

        {/* 自定义多维条件栏 */}
        <Space wrap size={8}>
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined style={{ color: '#94A3B8' }} />}
            placeholder="代码或简称关键词"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            onPressEnter={handleCustomFilter}
            style={{ width: 150 }}
          />
          <Select
            size="small"
            value={board}
            onChange={setBoard}
            style={{ width: 100 }}
            options={[
              { label: '全部板块', value: 'all' },
              { label: '沪深主板', value: 'main' },
              { label: '创业板', value: 'cyb' },
              { label: '科创板', value: 'kcb' },
              { label: '北交所', value: 'bse' },
            ]}
          />
          <Space size={4}>
            <Text type="secondary" style={{ fontSize: 12 }}>涨幅%</Text>
            <InputNumber
              size="small"
              placeholder="最小"
              value={minPct}
              onChange={(v) => setMinPct(v === null ? null : Number(v))}
              style={{ width: 68 }}
            />
            <span>~</span>
            <InputNumber
              size="small"
              placeholder="最大"
              value={maxPct}
              onChange={(v) => setMaxPct(v === null ? null : Number(v))}
              style={{ width: 68 }}
            />
          </Space>
          <Space size={4}>
            <Text type="secondary" style={{ fontSize: 12 }}>成交≥</Text>
            <InputNumber
              size="small"
              min={0}
              placeholder="亿元"
              value={minAmountYi}
              onChange={(v) => setMinAmountYi(v === null ? null : Number(v))}
              style={{ width: 72 }}
            />
          </Space>
          <Select
            size="small"
            value={sortBy}
            onChange={setSortBy}
            style={{ width: 112 }}
            options={[
              { label: '按成交额', value: 'amount_yi' },
              { label: '按涨跌幅', value: 'pct' },
              { label: '按换手率', value: 'turnover' },
              { label: '按振幅', value: 'amplitude_pct' },
              { label: '按量比', value: 'vol_ratio' },
            ]}
          />
          <Button size="small" type="primary" loading={loading} onClick={handleCustomFilter}>
            执行筛选
          </Button>
        </Space>

        <Table
          rowKey="code"
          size="small"
          loading={loading}
          pagination={{ pageSize: 8, size: 'small', hideOnSinglePage: true }}
          scroll={{ x: 820 }}
          columns={columns}
          dataSource={rows}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前条件下暂无匹配标的，可适当放宽涨跌幅或成交额门槛" /> }}
        />
      </Space>
    </Card>
  );
};
