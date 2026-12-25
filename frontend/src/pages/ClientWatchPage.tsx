import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Drawer,
  Empty,
  InputNumber,
  Modal,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import {
  FireOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  SoundOutlined,
  ThunderboltOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { apiFetch, apiFetchSWR, fmtPct, readSessionSnap, writeSessionSnap } from '../api';
import { ClientScreenerCard } from '../components/ClientScreenerCard';
import { QuoteItem, TerminalLeftWatchlist, WatchItem } from '../components/TerminalLeftWatchlist';
import { MainChartMode, MainChartQuoteHint, TerminalMainChart } from '../components/TerminalMainChart';
import { DeskViewMode, TerminalPanoramaDeck } from '../components/TerminalPanoramaDeck';
import { TerminalRightRail } from '../components/TerminalRightRail';
import { WatchTodayFocusStrip } from '../components/WatchTodayFocusStrip';
import {
  evaluateWatchlistAlerts,
  loadFiredAlertKeys,
  requestBrowserNotificationPermission,
  saveFiredAlertKeys,
  sendSystemPriceNotification,
} from '../utils/watchAlerts';
import { MasterScorecardPanel } from './stock/MasterScorecardPanel';
import '../styles/terminal.css';

const { Text } = Typography;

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

const WATCHLIST_KEY = 'astock_client_watchlist_v1';
const SOUND_PREF_KEY = 'astock_client_sound_enabled_v1';
const REFRESH_SEC = 15;
const BG_ALERT_POLL_SEC = 30;

function loadSoundPref(): boolean {
  if (typeof window === 'undefined') return true;
  try {
    const raw = window.localStorage.getItem(SOUND_PREF_KEY);
    if (raw === '0' || raw === 'false') return false;
    return true;
  } catch {
    return true;
  }
}

function saveSoundPref(enabled: boolean): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(SOUND_PREF_KEY, enabled ? '1' : '0');
  } catch {
    // ignore
  }
}

function postWatchTelemetry(payload: Record<string, any>): void {
  void apiFetch('/api/client/telemetry', {
    method: 'POST',
    body: JSON.stringify(payload),
  }).catch(() => {});
}

const PRESET_PACKS: Record<string, { label: string; items: WatchItem[] }> = {
  etf: {
    label: '核心宽基',
    items: [
      { code: '510300', name: '沪深300ETF' },
      { code: '510500', name: '中证500ETF' },
      { code: '588000', name: '科创50ETF' },
      { code: '159915', name: '创业板ETF' },
      { code: '512890', name: '红利低波ETF' },
    ],
  },
  tech: {
    label: '科技龙头',
    items: [
      { code: '300750', name: '宁德时代' },
      { code: '688981', name: '中芯国际' },
      { code: '688041', name: '海光信息' },
      { code: '300308', name: '中际旭创' },
      { code: '002475', name: '立讯精密' },
    ],
  },
  dividend: {
    label: '高息蓝筹',
    items: [
      { code: '600036', name: '招商银行' },
      { code: '600900', name: '长江电力' },
      { code: '601088', name: '中国神华' },
      { code: '600938', name: '中国海油' },
      { code: '510880', name: '红利ETF' },
    ],
  },
};

const INDEX_CODE_MAP: Record<string, string> = {
  上证指数: '000001',
  深证成指: '399001',
  创业板指: '399006',
  科创50: '000688',
  沪深300: '000300',
  中证2000: '932000',
};

function loadWatchlist(): WatchItem[] {
  if (typeof window === 'undefined') return PRESET_PACKS.tech.items;
  try {
    const raw = window.localStorage.getItem(WATCHLIST_KEY);
    if (!raw) return PRESET_PACKS.tech.items;
    const arr = JSON.parse(raw);
    if (Array.isArray(arr) && arr.length > 0) return arr;
  } catch {
    // ignore
  }
  return PRESET_PACKS.tech.items;
}

function saveWatchlist(items: WatchItem[], syncServer = true): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(WATCHLIST_KEY, JSON.stringify(items));
  } catch {
    // ignore
  }
  if (syncServer) {
    void apiFetch('/api/client/watchlist', {
      method: 'POST',
      body: JSON.stringify({ items }),
    }).catch(() => {});
  }
}

function playDeskBeep(highPitch = true): void {
  try {
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = highPitch ? 880 : 520;
    gain.gain.setValueAtTime(0.06, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.16);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.17);
  } catch {
    // ignore
  }
}

export const ClientWatchPage: React.FC = () => {
  const navigate = useNavigate();

  const [watchlist, setWatchlist] = useState<WatchItem[]>(loadWatchlist);
  const [quotesMap, setQuotesMap] = useState<Record<string, QuoteItem>>({});
  const [flashMap, setFlashMap] = useState<Record<string, 'up' | 'down'>>({});
  const prevPriceRef = useRef<Record<string, number>>({});

  const [deskView, setDeskView] = useState<DeskViewMode>('short');
  const [drillIndustry, setDrillIndustry] = useState<string>('');
  const [panorama, setPanorama] = useState<any>(() => readSessionSnap('astock_snap_panorama_v1', 30 * 60_000));
  const [loadingPanorama, setLoadingPanorama] = useState<boolean>(false);

  const [cockpit, setCockpit] = useState<any>(() => readSessionSnap('astock_snap_cockpit_v1', 15 * 60_000));
  const [tapeRadar, setTapeRadar] = useState<any>(() => readSessionSnap('astock_snap_tape_v1', 15 * 60_000));
  const [continuity, setContinuity] = useState<any>(() => readSessionSnap('astock_snap_cont_v1', 30 * 60_000));
  const [newsItems, setNewsItems] = useState<any[]>([]);
  const [smartMoney, setSmartMoney] = useState<any>(null);
  const [enrichmentMap, setEnrichmentMap] = useState<Record<string, any>>({});

  const [autoRefresh, setAutoRefresh] = useState<boolean>(true);
  const [soundEnabled, setSoundEnabled] = useState<boolean>(loadSoundPref);
  const [streamLive, setStreamLive] = useState<boolean>(false);
  const [quotesUpdatedAt, setQuotesUpdatedAt] = useState<string>('');
  const watchlistRef = useRef<WatchItem[]>(watchlist);
  watchlistRef.current = watchlist;
  const soundEnabledRef = useRef<boolean>(soundEnabled);
  soundEnabledRef.current = soundEnabled;
  const firedAlertsRef = useRef<Set<string>>(loadFiredAlertKeys());
  const titleFlashTimerRef = useRef<number | null>(null);
  const origDocTitleRef = useRef<string>(typeof document !== 'undefined' ? document.title : 'AStock Lens');
  const isMarketOpen =
    cockpit?.market_status?.is_market_open ??
    (cockpit?.is_market_open !== false && cockpit?.market_open !== false);
  const effectiveRefreshSec = isMarketOpen ? REFRESH_SEC : 120;
  const [countdown, setCountdown] = useState<number>(REFRESH_SEC);
  const [clockStr, setClockStr] = useState<string>(() => new Date().toTimeString().slice(0, 8));
  const [refreshTick, setRefreshTick] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(false);

  const [activeSymbol, setActiveSymbol] = useState<{ code: string; name: string; isIndex: boolean }>(() => {
    const first = loadWatchlist()[0];
    return first
      ? { code: first.code, name: first.name || first.code, isIndex: false }
      : { code: '000001', name: '上证指数', isIndex: true };
  });
  const [chartMode, setChartMode] = useState<MainChartMode>('intraday');

  // 不离屏六大投资研究大师白盒体检抽屉
  const [masterDrawerOpen, setMasterDrawerOpen] = useState(false);
  const [masterDrawerLoading, setMasterDrawerLoading] = useState(false);
  const [masterDrawerTarget, setMasterDrawerTarget] = useState<{ code: string; name: string } | null>(null);
  const [masterDrawerItem, setMasterDrawerItem] = useState<any>(null);
  const masterCacheRef = useRef<Record<string, any>>({});

  const [editingItem, setEditingItem] = useState<WatchItem | null>(null);
  const [editCost, setEditCost] = useState<number | null>(null);
  const [editShares, setEditShares] = useState<number | null>(null);
  const [editAlertHigh, setEditAlertHigh] = useState<number | null>(null);
  const [editAlertLow, setEditAlertLow] = useState<number | null>(null);

  const lastTapeKeyRef = useRef<string>('');

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      setClockStr(new Date().toTimeString().slice(0, 8));
      if (autoRefresh) {
        setCountdown((prev) => (prev <= 1 ? effectiveRefreshSec : prev - 1));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, effectiveRefreshSec]);

  const startTitleFlash = useCallback((alertLabel: string) => {
    if (typeof document === 'undefined') return;
    if (titleFlashTimerRef.current != null) {
      window.clearInterval(titleFlashTimerRef.current);
    }
    let toggle = false;
    titleFlashTimerRef.current = window.setInterval(() => {
      if (!document.hidden) {
        if (titleFlashTimerRef.current != null) {
          window.clearInterval(titleFlashTimerRef.current);
          titleFlashTimerRef.current = null;
        }
        document.title = origDocTitleRef.current;
        return;
      }
      toggle = !toggle;
      document.title = toggle ? `【价格提醒】${alertLabel}` : origDocTitleRef.current;
    }, 1100);
  }, []);

  const applyQuotesResult = useCallback(
    (
      res: { ok: boolean; updated_at?: string; items: QuoteItem[] } | null,
      mode: 'replace' | 'merge' = 'replace'
    ) => {
      if (res?.ok && Array.isArray(res.items)) {
        if (res.updated_at) setQuotesUpdatedAt(res.updated_at);
        const incomingMap: Record<string, QuoteItem> = {};
        const nextFlash: Record<string, 'up' | 'down'> = {};
        for (const q of res.items) {
          incomingMap[q.code] = q;
          const prevP = prevPriceRef.current[q.code];
          if (prevP != null && q.price != null && q.price !== prevP) {
            nextFlash[q.code] = q.price > prevP ? 'up' : 'down';
          }
          if (q.price != null) prevPriceRef.current[q.code] = q.price;
        }

        setQuotesMap((prev) => {
          const merged = mode === 'merge' ? { ...prev, ...incomingMap } : { ...prev, ...incomingMap };
          const alerts = evaluateWatchlistAlerts(watchlistRef.current, merged, firedAlertsRef.current);
          if (alerts.length > 0) {
            saveFiredAlertKeys(firedAlertsRef.current);
            postWatchTelemetry({ event: 'alert_triggered', alert_count: alerts.length });
            if (soundEnabledRef.current) {
              playDeskBeep(alerts[0].direction === 'high');
            }
            for (const al of alerts) {
              message.warning({ content: `🔔 ${al.message}`, duration: 7 });
              sendSystemPriceNotification(al, () => {
                setActiveSymbol({ code: al.code, name: al.name, isIndex: false });
              });
            }
            if (typeof document !== 'undefined' && document.hidden) {
              startTitleFlash(`${alerts[0].name} ${alerts[0].price.toFixed(2)}元`);
            }
          }
          return merged;
        });

        if (Object.keys(nextFlash).length > 0) {
          setFlashMap(nextFlash);
          window.setTimeout(() => setFlashMap({}), 950);
        }
      }
    },
    [startTitleFlash]
  );

  const fetchQuotes = useCallback(
    async (items: WatchItem[], force = false) => {
      if (!items.length) return;
      const codes = items.map((i) => i.code).join(',');
      const url = `/api/client/quotes?codes=${encodeURIComponent(codes)}`;
      try {
        const res = await apiFetchSWR<{ ok: boolean; items: QuoteItem[] }>(url, {
          ttlMs: isMarketOpen ? 5_000 : 60_000,
          staleMs: 120_000,
          force,
          onRevalidate: (fresh) => applyQuotesResult(fresh),
        });
        applyQuotesResult(res);
      } catch {
        // ignore
      }
    },
    [isMarketOpen, applyQuotesResult]
  );

  const fetchAllPanels = useCallback(
    async (force = false) => {
      if (force) setLoading(true);
      try {
        const [cp, tr, cb, nw, sm] = await Promise.allSettled([
          apiFetchSWR<any>('/api/intraday/cockpit', {
            ttlMs: isMarketOpen ? 10_000 : 120_000,
            staleMs: 300_000,
            force,
            onRevalidate: (fresh) => {
              if (fresh) {
                setCockpit(fresh);
                writeSessionSnap('astock_snap_cockpit_v1', fresh);
              }
            },
          }),
          apiFetchSWR<any>(`/api/client/tape-radar${force ? '?force=true' : ''}`, {
            ttlMs: isMarketOpen ? 30_000 : 300_000,
            staleMs: 600_000,
            force,
            onRevalidate: (fresh) => {
              if (fresh?.ok) {
                setTapeRadar(fresh);
                writeSessionSnap('astock_snap_tape_v1', fresh);
              }
            },
          }),
          apiFetchSWR<any>(`/api/client/continuity-brief${force ? '?force=true' : ''}`, {
            ttlMs: isMarketOpen ? 45_000 : 600_000,
            staleMs: 900_000,
            force,
            onRevalidate: (fresh) => {
              if (fresh?.ok) {
                setContinuity(fresh);
                writeSessionSnap('astock_snap_cont_v1', fresh);
              }
            },
          }),
          apiFetchSWR<any>('/api/news?limit=25', {
            ttlMs: 30_000,
            staleMs: 300_000,
            force,
            onRevalidate: (fresh) => {
              if (fresh) setNewsItems(Array.isArray(fresh.items) ? fresh.items : Array.isArray(fresh) ? fresh : []);
            },
          }),
          apiFetchSWR<any>('/api/client/smart-money', {
            ttlMs: 60_000,
            staleMs: 600_000,
            force,
            onRevalidate: (fresh) => {
              if (fresh?.ok) setSmartMoney(fresh);
            },
          }),
        ]);
        if (cp.status === 'fulfilled' && cp.value) {
          setCockpit(cp.value);
          writeSessionSnap('astock_snap_cockpit_v1', cp.value);
        }
        if (tr.status === 'fulfilled' && tr.value?.ok) {
          setTapeRadar(tr.value);
          writeSessionSnap('astock_snap_tape_v1', tr.value);
          const firstChange = tr.value.tape_changes?.[0];
          const newKey = firstChange ? `${firstChange.time}-${firstChange.code}-${firstChange.signal}` : '';
          if (soundEnabled && newKey && lastTapeKeyRef.current && newKey !== lastTapeKeyRef.current) {
            playDeskBeep(firstChange.signal !== '高台跳水');
          }
          if (newKey) lastTapeKeyRef.current = newKey;
        }
        if (cb.status === 'fulfilled' && cb.value?.ok) {
          setContinuity(cb.value);
          writeSessionSnap('astock_snap_cont_v1', cb.value);
        }
        if (nw.status === 'fulfilled' && nw.value) {
          setNewsItems(Array.isArray(nw.value.items) ? nw.value.items : Array.isArray(nw.value) ? nw.value : []);
        }
        if (sm.status === 'fulfilled' && sm.value?.ok) {
          setSmartMoney(sm.value);
        }
      } finally {
        setLoading(false);
        setRefreshTick((t) => t + 1);
        setCountdown(effectiveRefreshSec);
      }
    },
    [soundEnabled, isMarketOpen, effectiveRefreshSec]
  );

  const applySuggestedAlert = useCallback(
    async (code: string, name: string, alertLow: number | null, alertHigh: number | null) => {
      if (alertLow == null && alertHigh == null) return;
      requestBrowserNotificationPermission();
      try {
        const res = await apiFetch<{ ok: boolean; items?: WatchItem[] }>('/api/client/watchlist/apply-alert', {
          method: 'POST',
          body: JSON.stringify({ code, name, alert_low: alertLow, alert_high: alertHigh }),
        });
        if (res?.ok && Array.isArray(res.items)) {
          setWatchlist(res.items);
          saveWatchlist(res.items, false);
          message.success(`已为「${name}」套用安全垫观察带：低 ${alertLow ?? '--'} / 高 ${alertHigh ?? '--'} 元`);
        }
      } catch (err: any) {
        message.error(err?.message || '套用安全垫预警失败');
      }
    },
    []
  );

  const fetchPanorama = useCallback(async (force = false) => {
    if (force) setLoadingPanorama(true);
    try {
      const url = `/api/client/panorama${force ? '?force=true' : ''}`;
      const res = await apiFetchSWR<any>(url, {
        ttlMs: 90_000,
        staleMs: 900_000,
        force,
        onRevalidate: (fresh) => {
          if (fresh?.ok) {
            setPanorama(fresh);
            writeSessionSnap('astock_snap_panorama_v1', fresh);
          }
        },
      });
      if (res?.ok) {
        setPanorama(res);
        writeSessionSnap('astock_snap_panorama_v1', res);
      }
    } catch {
      // ignore
    } finally {
      setLoadingPanorama(false);
    }
  }, []);

  useEffect(() => {
    fetchQuotes(watchlist);
    fetchAllPanels(false);
    fetchPanorama(false);

    // 步骤 3：服务端 SQLite 自选同步 & 首次无缝迁移原 localStorage 自选（保留原本地备份）
    let cancelled = false;
    (async () => {
      try {
        const remote = await apiFetch<{ ok: boolean; initialized: boolean; items: WatchItem[] }>(
          '/api/client/watchlist'
        );
        if (cancelled || !remote?.ok) return;
        if (remote.initialized && Array.isArray(remote.items) && remote.items.length > 0) {
          setWatchlist(remote.items);
          saveWatchlist(remote.items, false);
          fetchQuotes(remote.items);
          postWatchTelemetry({ event: 'page_open', watchlist_count: remote.items.length });
        } else {
          const localItems = loadWatchlist();
          await apiFetch('/api/client/watchlist', {
            method: 'POST',
            body: JSON.stringify({ items: localItems, migrate_only: true }),
          });
          postWatchTelemetry({ event: 'page_open', watchlist_count: localItems.length });
        }
      } catch {
        postWatchTelemetry({ event: 'page_open', watchlist_count: watchlistRef.current.length });
      }
    })();

    // 步骤 1 埋点：本地统计可见停留秒数（每 60 秒聚合写一次本地库，零外传）
    const dwellTimer = window.setInterval(() => {
      if (!document.hidden) {
        postWatchTelemetry({ event: 'dwell', dwell_sec: 60, watchlist_count: watchlistRef.current.length });
      }
    }, 60_000);

    return () => {
      cancelled = true;
      window.clearInterval(dwellTimer);
      if (titleFlashTimerRef.current != null) {
        window.clearInterval(titleFlashTimerRef.current);
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // 步骤 4：自选行情秒级 SSE 增量推送（首帧 snapshot + 变动 delta）；失败或隐藏时自动回退轮询
  const watchlistCodesKey = useMemo(() => watchlist.map((w) => w.code).join(','), [watchlist]);

  // 零外网批量拉取自选股投研双轴评分、安全垫与近10日龙虎榜（<10ms）
  useEffect(() => {
    if (!watchlistCodesKey) return;
    let cancelled = false;
    apiFetch<{ ok: boolean; items?: Record<string, any> }>(
      `/api/client/watchlist/enrichment?codes=${encodeURIComponent(watchlistCodesKey)}`
    )
      .then((res) => {
        if (!cancelled && res?.ok && res.items) setEnrichmentMap(res.items);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [watchlistCodesKey]);
  useEffect(() => {
    if (!autoRefresh || !watchlistCodesKey || typeof EventSource === 'undefined') {
      setStreamLive(false);
      return;
    }
    let es: EventSource | null = null;
    const connect = () => {
      if (document.hidden) return;
      if (es) es.close();
      const url = `/api/client/quotes/stream?codes=${encodeURIComponent(watchlistCodesKey)}&interval_sec=3`;
      es = new EventSource(url);
      es.addEventListener('snapshot', (ev: MessageEvent) => {
        try {
          setStreamLive(true);
          applyQuotesResult(JSON.parse(ev.data), 'replace');
        } catch {
          // ignore
        }
      });
      es.addEventListener('delta', (ev: MessageEvent) => {
        try {
          setStreamLive(true);
          applyQuotesResult(JSON.parse(ev.data), 'merge');
        } catch {
          // ignore
        }
      });
      es.onerror = () => {
        setStreamLive(false);
        if (es) {
          es.close();
          es = null;
        }
      };
    };
    connect();
    const onVisStream = () => {
      if (document.hidden) {
        setStreamLive(false);
        if (es) {
          es.close();
          es = null;
        }
      } else {
        document.title = origDocTitleRef.current;
        connect();
      }
    };
    document.addEventListener('visibilitychange', onVisStream);
    return () => {
      setStreamLive(false);
      document.removeEventListener('visibilitychange', onVisStream);
      if (es) es.close();
    };
  }, [autoRefresh, watchlistCodesKey, applyQuotesResult]);

  // 步骤 2：前台常规刷新 + 后台隐藏时仅对「设了价格预警的标的」低频（30s）静默盯盘检查
  useEffect(() => {
    if (!autoRefresh) return;
    const fgTimer = window.setInterval(() => {
      if (document.hidden) return;
      if (!streamLive) {
        fetchQuotes(watchlist);
      }
      fetchAllPanels(false);
    }, effectiveRefreshSec * 1000);

    const bgAlertTimer = window.setInterval(() => {
      if (!document.hidden) return;
      const alertItems = watchlistRef.current.filter(
        (w) => (w.alertHigh != null && w.alertHigh > 0) || (w.alertLow != null && w.alertLow > 0)
      );
      if (alertItems.length > 0) {
        void fetchQuotes(alertItems, true);
      }
    }, BG_ALERT_POLL_SEC * 1000);

    const onVis = () => {
      if (!document.hidden) {
        document.title = origDocTitleRef.current;
        fetchQuotes(watchlist);
        fetchAllPanels(false);
      }
    };
    document.addEventListener('visibilitychange', onVis);
    return () => {
      window.clearInterval(fgTimer);
      window.clearInterval(bgAlertTimer);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [autoRefresh, watchlist, effectiveRefreshSec, streamLive, fetchQuotes, fetchAllPanels]);

  const handleJumpToChart = useCallback(
    (code: string, name: string, mode: MainChartMode = 'day') => {
      setActiveSymbol({ code, name, isIndex: false });
      setChartMode(mode);
      setDeskView('short');
    },
    []
  );

  // 实盘键盘快捷键：↑/↓ 快速切换自选股，K 键循环切换 分时 / 日K / 周K / 月K
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || target?.isContentEditable) return;
      if (e.key === 'k' || e.key === 'K') {
        e.preventDefault();
        const order: MainChartMode[] = ['intraday', 'day', 'week', 'month'];
        setChartMode((m) => order[(order.indexOf(m) + 1) % order.length]);
        return;
      }
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && watchlist.length > 0) {
        e.preventDefault();
        const idx = watchlist.findIndex((w) => w.code === activeSymbol.code);
        const nextIdx =
          e.key === 'ArrowDown'
            ? (idx + 1) % watchlist.length
            : (idx - 1 + watchlist.length) % watchlist.length;
        const nextItem = watchlist[nextIdx];
        if (nextItem) {
          const q = quotesMap[nextItem.code];
          setActiveSymbol({ code: nextItem.code, name: q?.name || nextItem.name || nextItem.code, isIndex: false });
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [watchlist, activeSymbol.code, quotesMap]);

  const openMasterDrawer = useCallback(async (code: string, name: string) => {
    setMasterDrawerTarget({ code, name });
    setMasterDrawerOpen(true);
    if (masterCacheRef.current[code]) {
      setMasterDrawerItem(masterCacheRef.current[code]);
      return;
    }
    setMasterDrawerItem(null);
    setMasterDrawerLoading(true);
    try {
      const res = await apiFetch<any>('/api/stock-research/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_text: code, force: false }),
      });
      const item = Array.isArray(res?.items) ? res.items[0] : null;
      if (item) {
        masterCacheRef.current[code] = item;
        setMasterDrawerItem(item);
      } else {
        message.warning('暂未解析到该标的的大师体检数据');
      }
    } catch (err: any) {
      message.error(err?.message || '加载六大研究大师体检失败');
    } finally {
      setMasterDrawerLoading(false);
    }
  }, []);

  const addCodeToWatchlist = useCallback(
    (code: string, name?: string) => {
      const clean = code.trim().replace(/[^0-9]/g, '').slice(0, 6);
      if (clean.length !== 6) {
        message.warning('请输入 6 位股票或 ETF 代码');
        return;
      }
      setWatchlist((prev) => {
        if (prev.some((x) => x.code === clean)) {
          message.info(`${name || clean} 已在自选池中`);
          return prev;
        }
        const next = [{ code: clean, name: name || clean }, ...prev];
        saveWatchlist(next);
        fetchQuotes(next);
        message.success(`已加入自选：${name || clean}`);
        return next;
      });
      setActiveSymbol({ code: clean, name: name || clean, isIndex: false });
    },
    [fetchQuotes]
  );

  const removeCode = (code: string) => {
    const next = watchlist.filter((x) => x.code !== code);
    setWatchlist(next);
    saveWatchlist(next);
  };

  const applyPresetPack = (packKey: string) => {
    const pack = PRESET_PACKS[packKey];
    if (!pack) return;
    setWatchlist(pack.items);
    saveWatchlist(pack.items);
    fetchQuotes(pack.items);
    const first = pack.items[0];
    if (first) setActiveSymbol({ code: first.code, name: first.name || first.code, isIndex: false });
    message.success(`已切换组合：${pack.label}`);
  };

  const openEditModal = (item: WatchItem) => {
    requestBrowserNotificationPermission();
    setEditingItem(item);
    setEditCost(item.cost ?? null);
    setEditShares(item.shares ?? null);
    setEditAlertHigh(item.alertHigh ?? null);
    setEditAlertLow(item.alertLow ?? null);
  };

  const saveEditModal = () => {
    if (!editingItem) return;
    requestBrowserNotificationPermission();
    const next = watchlist.map((w) =>
      w.code === editingItem.code
        ? { ...w, cost: editCost, shares: editShares, alertHigh: editAlertHigh, alertLow: editAlertLow }
        : w
    );
    setWatchlist(next);
    saveWatchlist(next);
    setEditingItem(null);
    message.success('已保存至本地数据库，盘中及后台将自动盯盘提醒');
    fetchQuotes(next, true);
  };

  const indices: any[] = useMemo(() => {
    const raw = cockpit?.indices_bar || cockpit?.indices || cockpit?.market_indices || [];
    return Array.isArray(raw) ? raw.slice(0, 6) : [];
  }, [cockpit]);

  const breadth = cockpit?.breadth || {};
  const moneyEff = cockpit?.five_gauges?.money_effect || {};
  const upCnt = Number(moneyEff.up_count ?? breadth.up_total ?? breadth.up_count ?? breadth.up ?? 0);
  const downCnt = Number(moneyEff.down_count ?? breadth.down_total ?? breadth.down_count ?? breadth.down ?? 0);
  const totalBreadth = Math.max(1, upCnt + downCnt);
  const upRatio = Math.round((upCnt / totalBreadth) * 100);
  const turnoverYi =
    cockpit?.five_gauges?.volume_pulse?.current_turnover_yi ??
    cockpit?.cockpit_panels?.capital?.current_turnover_yi ??
    cockpit?.total_turnover_yi ??
    cockpit?.turnover_yi ??
    null;

  const sent = tapeRadar?.sentiment || null;
  const mainFundTop: any[] = tapeRadar?.main_fund_top || [];
  const tapeChanges: any[] = tapeRadar?.tape_changes || [];
  const breakingAlerts: any[] = useMemo(() => tapeChanges.slice(0, 4), [tapeChanges]);

  const upSectors: any[] = (
    cockpit?.cockpit_panels?.industry?.top_sectors ||
    cockpit?.index_drivers?.sector_lifters ||
    cockpit?.sectors_up ||
    cockpit?.top_sectors ||
    []
  ).slice(0, 6);
  const downSectors: any[] = (
    cockpit?.cockpit_panels?.industry?.bottom_sectors ||
    cockpit?.index_drivers?.sector_draggers ||
    cockpit?.sectors_down ||
    cockpit?.bottom_sectors ||
    []
  ).slice(0, 6);

  const activeQuoteHint: MainChartQuoteHint | null = useMemo(() => {
    if (activeSymbol.isIndex) {
      const idxHit = indices.find(
        (x) => (INDEX_CODE_MAP[x.name] || x.code) === activeSymbol.code || x.name === activeSymbol.name
      );
      if (!idxHit) return null;
      return {
        price: idxHit.price ?? idxHit.close ?? null,
        pct: idxHit.pct ?? idxHit.change_pct ?? null,
        amount_yi: idxHit.amount_yi ?? null,
      };
    }
    const q = quotesMap[activeSymbol.code];
    if (!q) return null;
    return {
      price: q.price,
      pct: q.pct,
      pre_close: q.pre_close,
      high: q.high,
      low: q.low,
      amount_yi: q.amount_yi,
      amplitude_pct: q.amplitude_pct,
    };
  }, [activeSymbol, indices, quotesMap]);

  const portfolioSummary = useMemo(() => {
    let totalMv = 0;
    let totalCost = 0;
    let hasPos = false;
    for (const w of watchlist) {
      const q = quotesMap[w.code];
      if (w.cost && w.shares && q?.price != null) {
        hasPos = true;
        totalMv += q.price * w.shares;
        totalCost += w.cost * w.shares;
      }
    }
    const pnl = totalMv - totalCost;
    const pnlPct = totalCost > 0 ? (pnl / totalCost) * 100 : 0;
    return { hasPos, totalMv, pnl, pnlPct };
  }, [watchlist, quotesMap]);

  const watchlistCodeSet = useMemo(() => new Set(watchlist.map((w) => w.code)), [watchlist]);
  const presetLabels = useMemo(() => Object.entries(PRESET_PACKS).map(([key, p]) => ({ key, label: p.label })), []);

  const fundColumns = [
    {
      title: '标的',
      key: 'name',
      width: 135,
      render: (_: any, r: any) => (
        <div
          style={{ cursor: 'pointer' }}
          onClick={() => setActiveSymbol({ code: r.code, name: r.name, isIndex: false })}
        >
          <span style={{ fontWeight: 800, color: '#0f172a', fontSize: 14 }}>{r.name}</span>
          <span className="term-mono" style={{ fontSize: 12.5, color: '#475569', marginLeft: 5 }}>{r.code}</span>
        </div>
      ),
    },
    {
      title: '现价',
      dataIndex: 'price',
      width: 66,
      align: 'right' as const,
      render: (v: number | null) => <span className="term-mono">{v != null ? v.toFixed(2) : '--'}</span>,
    },
    {
      title: '涨跌幅',
      dataIndex: 'pct',
      width: 76,
      align: 'right' as const,
      render: (v: number | null) => (
        <span className="term-mono" style={{ fontWeight: 700, color: termColor(v) }}>
          {fmtPct(v)}
        </span>
      ),
    },
    {
      title: '主力净流入',
      dataIndex: 'main_net_inflow_yi',
      width: 92,
      align: 'right' as const,
      render: (v: number | null) => (
        <span className="term-mono" style={{ fontWeight: 700, color: v != null && v > 0 ? TERM_UP : TERM_DOWN }}>
          {v != null ? `${v > 0 ? '+' : ''}${v.toFixed(2)}亿` : '--'}
        </span>
      ),
    },
    {
      title: '操作',
      key: 'ops',
      width: 105,
      align: 'right' as const,
      render: (_: any, r: any) => (
        <Space size={4}>
          <Button
            size="small"
            disabled={watchlistCodeSet.has(r.code)}
            icon={<PlusOutlined />}
            onClick={() => addCodeToWatchlist(r.code, r.name)}
          />
          <Tooltip title="不离屏大师白盒体检">
            <Button
              size="small"
              icon={<TrophyOutlined style={{ color: TERM_ACCENT }} />}
              onClick={() => openMasterDrawer(r.code, r.name)}
            />
          </Tooltip>
        </Space>
      ),
    },
  ];

  return (
    <div className="astock-terminal">
      {/* 顶部实盘跑马灯 + 多空张力条 */}
      <div className="term-topbar">
        <div
          className="term-countdown-bar"
          style={{ width: autoRefresh ? `${(countdown / REFRESH_SEC) * 100}%` : '0%' }}
        />

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7, paddingRight: 8, borderRight: '1px solid #cbd5e1' }}>
              <span className={`term-live-dot ${autoRefresh ? '' : 'paused'}`} />
              <span className="term-mono" style={{ fontSize: 14, fontWeight: 800, color: TERM_ACCENT, letterSpacing: 0.6 }}>
                LIVE
              </span>
              <span className="term-mono" style={{ fontSize: 14, fontWeight: 700, color: '#0f172a' }}>{clockStr}</span>
            </div>

            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {indices.length > 0 ? (
                indices.map((idx: any) => {
                  const rawSym = String(idx.symbol || '').replace(/^(sh|sz|bj)/i, '');
                  const idxCode = rawSym || INDEX_CODE_MAP[idx.name] || idx.code || '000001';
                  const pctVal = idx.pct ?? idx.change_pct ?? null;
                  const priceVal = idx.price ?? idx.close ?? null;
                  const isActive = activeSymbol.isIndex && activeSymbol.code === idxCode;
                  return (
                    <div
                      key={idx.name}
                      className={`term-index-chip ${isActive ? 'active' : ''}`}
                      onClick={() => setActiveSymbol({ code: idxCode, name: idx.name, isIndex: true })}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <span style={{ fontSize: 13, color: '#334155', fontWeight: 700 }}>{idx.name}</span>
                        <span className="term-mono" style={{ fontSize: 13, fontWeight: 800, color: termColor(pctVal) }}>
                          {fmtPct(pctVal)}
                        </span>
                      </div>
                      <div className="term-mono" style={{ fontSize: 16, fontWeight: 800, color: '#0f172a', marginTop: 1 }}>
                        {priceVal != null ? Number(priceVal).toFixed(2) : '--'}
                      </div>
                    </div>
                  );
                })
              ) : (
                <span style={{ fontSize: 13.5, color: '#475569' }}>正在同步六大核心指数实时行情...</span>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
            <div style={{ minWidth: 185 }}>
              <div className="term-mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, fontWeight: 700, marginBottom: 4 }}>
                <span style={{ color: TERM_UP, fontWeight: 700 }}>涨 {upCnt || '--'}</span>
                <span style={{ color: TERM_ACCENT }}>
                  {turnoverYi != null ? `额 ${Number(turnoverYi).toFixed(0)}亿` : '多空张力'}
                </span>
                <span style={{ color: TERM_DOWN, fontWeight: 700 }}>跌 {downCnt || '--'}</span>
              </div>
              <div className="term-tug-track">
                <div style={{ width: `${upRatio}%`, background: TERM_UP, transition: 'width 0.4s ease' }} />
                <div style={{ width: `${100 - upRatio}%`, background: TERM_DOWN, transition: 'width 0.4s ease' }} />
              </div>
            </div>

            {sent && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <Tag
                  color={sent.cycle_score >= 60 ? 'red' : sent.cycle_score >= 45 ? 'blue' : 'green'}
                  style={{ margin: 0, fontWeight: 700 }}
                >
                  {sent.cycle_phase} {sent.cycle_score}分
                </Tag>
                <span className="term-mono" style={{ fontSize: 13.5, fontWeight: 600, color: '#0f172a' }}>
                  涨停<b style={{ color: TERM_UP, marginLeft: 2 }}>{sent.limit_up_count}</b> / 跌停
                  <b style={{ color: TERM_DOWN, marginLeft: 2 }}>{sent.limit_down_count}</b>
                  {sent.max_height > 0 && (
                    <span style={{ color: TERM_ACCENT, marginLeft: 6 }}>{sent.max_height}连板</span>
                  )}
                </span>
              </div>
            )}

            <Space size={8}>
              <Tooltip title={soundEnabled ? '自选价格提醒与盘口异动提示音已开启' : '开启自选价格提醒与盘口异动提示音'}>
                <Button
                  size="small"
                  type={soundEnabled ? 'primary' : 'default'}
                  style={soundEnabled ? { background: '#2563EB', borderColor: '#3B82F6', color: '#ffffff' } : undefined}
                  icon={<SoundOutlined />}
                  onClick={() => {
                    const next = !soundEnabled;
                    setSoundEnabled(next);
                    saveSoundPref(next);
                    if (next) {
                      requestBrowserNotificationPermission();
                      playDeskBeep(true);
                    }
                  }}
                />
              </Tooltip>
              <Tooltip title="每 15 秒自动刷新行情与盘口异动">
                <Switch
                  size="small"
                  checked={autoRefresh}
                  onChange={setAutoRefresh}
                  checkedChildren="自动"
                  unCheckedChildren="暂停"
                />
              </Tooltip>
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={loading}
                onClick={() => {
                  fetchQuotes(watchlist, true);
                  fetchAllPanels(true);
                  if (deskView === 'macro' || deskView === 'industry') {
                    fetchPanorama(true);
                  }
                }}
              />
            </Space>
          </div>
        </div>
      </div>

      {/* 步骤 6：首屏「今日一句话 + 重点关注三只」速览条 */}
      <WatchTodayFocusStrip
        indices={indices}
        upCnt={upCnt}
        downCnt={downCnt}
        turnoverYi={turnoverYi}
        sentiment={sent}
        topSectorName={upSectors[0]?.name || upSectors[0]?.sector}
        topSectorPct={upSectors[0]?.pct ?? upSectors[0]?.change_pct ?? null}
        continuityVerdict={continuity?.three_lines?.[0] || continuity?.summary_verdict}
        watchlist={watchlist}
        quotesMap={quotesMap}
        streamLive={streamLive}
        updatedAt={quotesUpdatedAt}
        onSelectStock={(code, name) => {
          setActiveSymbol({ code, name, isIndex: false });
          setDeskView('short');
        }}
      />

      {/* 四维全景高对比实盘指挥卡（短线微观 / 宏观大盘 / 产业主线 / 长线自选体检） */}
      {(() => {
        const topL1 = panorama?.industries?.l2_top?.[0] || panorama?.industries?.l1?.[0] || upSectors[0] || null;
        const erpPct = panorama?.macro?.erp?.erp_percentile_5y;
        const etfPhase = panorama?.broad_etf?.phase_label;
        const deckCards: Array<{
          key: DeskViewMode;
          icon: string;
          title: string;
          sub: string;
          badgeText: string;
          badgeColor: string;
        }> = [
          {
            key: 'short',
            icon: '⚡',
            title: '短线微观盯盘',
            sub: '分时K线 · 连板梯队 · 主力异动',
            badgeText: sent
              ? `${sent.cycle_phase} ${sent.cycle_score}分 · 涨停${sent.limit_up_count}`
              : '实时分时 · 盘口异动',
            badgeColor: sent && sent.cycle_score >= 60 ? TERM_UP : TERM_ACCENT,
          },
          {
            key: 'macro',
            icon: '🌍',
            title: '宏观与大盘底仓',
            sub: '隔夜外盘 · 四维罗盘 · 宽基ETF',
            badgeText:
              erpPct != null
                ? `ERP ${erpPct}%分位${etfPhase ? ` · ${etfPhase}` : ''}`
                : '外盘锚点 · 股债赔率',
            badgeColor: TERM_ACCENT,
          },
          {
            key: 'industry',
            icon: '🏭',
            title: '产业与主线钻取',
            sub: '一/二级热力 · 双向强弱 · 龙头钻取',
            badgeText: topL1
              ? `${topL1.name || topL1.sector} ${fmtPct(topL1.pct ?? topL1.change_pct)}`
              : '主线轮动 · 成分龙头',
            badgeColor: termColor(topL1?.pct ?? topL1?.change_pct),
          },
          {
            key: 'long',
            icon: '🔭',
            title: '长线与自选体检',
            sub: '巴/林/格/马/费/段六大师 · 组合健康度',
            badgeText: `${watchlist.length}只自选${
              portfolioSummary.hasPos ? ` · ${fmtPct(portfolioSummary.pnlPct)}` : ' · 六大师横评'
            }`,
            badgeColor: portfolioSummary.hasPos ? termColor(portfolioSummary.pnlPct) : TERM_ACCENT,
          },
        ];
        return (
          <div style={{ marginBottom: 10 }}>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(4, minmax(0, 1fr))',
                gap: 8,
              }}
            >
              {deckCards.map((c) => {
                const active = deskView === c.key;
                return (
                  <div
                    key={c.key}
                    onClick={() => setDeskView(c.key)}
                    style={{
                      padding: '10px 12px',
                      borderRadius: 8,
                      cursor: 'pointer',
                      background: active ? '#eff6ff' : '#ffffff',
                      border: active ? `2px solid ${TERM_ACCENT}` : '1px solid #cbd5e1',
                      boxShadow: active ? '0 2px 8px rgba(29, 78, 216, 0.12)' : 'none',
                      transition: 'all 0.15s ease',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                      <span
                        style={{
                          fontSize: 15,
                          fontWeight: 900,
                          color: active ? TERM_ACCENT : '#0f172a',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {c.icon} {c.title}
                      </span>
                      {active && (
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 800,
                            color: '#ffffff',
                            background: TERM_ACCENT,
                            padding: '1px 7px',
                            borderRadius: 999,
                            whiteSpace: 'nowrap',
                          }}
                        >
                          当前视角
                        </span>
                      )}
                    </div>
                    <div
                      className="term-mono"
                      style={{
                        fontSize: 13.5,
                        fontWeight: 800,
                        color: c.badgeColor,
                        marginTop: 4,
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {c.badgeText}
                    </div>
                    <div
                      style={{
                        fontSize: 11.5,
                        color: '#475569',
                        marginTop: 2,
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {c.sub}
                    </div>
                  </div>
                );
              })}
            </div>
            {panorama?.panorama_verdict && (
              <div
                onClick={() => setDeskView('macro')}
                style={{
                  marginTop: 7,
                  fontSize: 13.5,
                  fontWeight: 700,
                  color: '#0f172a',
                  background: '#ffffff',
                  border: '1px solid #bfdbfe',
                  borderLeft: `4px solid ${TERM_ACCENT}`,
                  borderRadius: 6,
                  padding: '6px 12px',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                }}
              >
                <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  <span style={{ color: TERM_ACCENT, fontWeight: 800, marginRight: 8 }}>宏观定调</span>
                  {panorama.panorama_verdict}
                </div>
                <span style={{ fontSize: 12, color: TERM_ACCENT, fontWeight: 700, whiteSpace: 'nowrap' }}>
                  查看宏观全景 →
                </span>
              </div>
            )}
          </div>
        );
      })()}

      {/* 盘口实时异动快讯条（封涨停/火箭发射/跳水一键直达） */}
      {deskView === 'short' && breakingAlerts.length > 0 && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '7px 12px',
            marginBottom: 10,
            background: '#ffffff',
            border: '1px solid #cbd5e1',
            borderLeft: `4px solid ${TERM_UP}`,
            borderRadius: 6,
            overflowX: 'auto',
          }}
        >
          <span
            style={{
              fontSize: 13,
              fontWeight: 800,
              color: TERM_UP,
              whiteSpace: 'nowrap',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            <ThunderboltOutlined /> 实盘异动直击
          </span>
          {breakingAlerts.map((item: any, idx: number) => {
            const isNeg = item.signal === '高台跳水' || item.signal === '大幅杀跌';
            return (
              <div
                key={`${item.code}-${idx}`}
                onClick={() => setActiveSymbol({ code: item.code, name: item.name, isIndex: false })}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '3px 10px',
                  borderRadius: 999,
                  background: isNeg ? '#ecfdf5' : '#fff1f2',
                  border: `1px solid ${isNeg ? '#a7f3d0' : '#fecdd3'}`,
                  cursor: 'pointer',
                  whiteSpace: 'nowrap',
                }}
              >
                <span className="term-mono" style={{ fontSize: 12, color: '#475569' }}>{item.time}</span>
                <span style={{ fontSize: 13.5, fontWeight: 800, color: '#0f172a' }}>{item.name}</span>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: isNeg ? TERM_DOWN : TERM_UP }}>
                  {item.signal}
                </span>
                {item.pct != null && (
                  <span className="term-mono" style={{ fontSize: 12.5, fontWeight: 800, color: termColor(item.pct) }}>
                    {fmtPct(item.pct)}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 主工作区：短线三栏盯盘 OR 宏观大盘 / 产业主线 / 长线自选全景 */}
      {deskView !== 'short' ? (
        <TerminalPanoramaDeck
          viewMode={deskView}
          panorama={panorama}
          loadingPanorama={loadingPanorama}
          watchlist={watchlist}
          watchlistCodeSet={watchlistCodeSet}
          initialIndustry={drillIndustry}
          onRefreshPanorama={() => fetchPanorama(true)}
          onJumpToChart={handleJumpToChart}
          onAddWatchlist={addCodeToWatchlist}
          onOpenMasterDrawer={openMasterDrawer}
        />
      ) : (
      <div className="term-grid-3col">
        <TerminalLeftWatchlist
          watchlist={watchlist}
          quotesMap={quotesMap}
          flashMap={flashMap}
          activeCode={activeSymbol.code}
          activeIsIndex={activeSymbol.isIndex}
          presetLabels={presetLabels}
          portfolioSummary={portfolioSummary}
          onSelectSymbol={(code, name) => setActiveSymbol({ code, name, isIndex: false })}
          onAddCode={addCodeToWatchlist}
          onRemoveCode={removeCode}
          onEditItem={openEditModal}
          onApplyPack={applyPresetPack}
        />

        <div style={{ minWidth: 0 }}>
          {!activeSymbol.isIndex && enrichmentMap[activeSymbol.code]?.dual_axis_score && (() => {
            const enr = enrichmentMap[activeSymbol.code];
            const da = enr.dual_axis_score;
            const sa = enr.suggested_alerts;
            return (
              <div
                style={{
                  marginBottom: 8,
                  padding: '6px 12px',
                  borderRadius: 6,
                  background: '#f8fafc',
                  border: '1px solid #bfdbfe',
                  borderLeft: `4px solid ${TERM_ACCENT}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 8,
                  fontSize: 12.5,
                }}
              >
                <Space size={6} wrap>
                  <Tag color={da.quality_score >= 65 && da.value_score >= 60 ? 'red' : 'blue'} style={{ margin: 0, fontWeight: 800 }}>
                    {da.quadrant_tag}
                  </Tag>
                  <span className="term-mono" style={{ fontWeight: 700, color: '#0f172a' }}>
                    好坏轴 {da.quality_score} · 价值轴 {da.value_score}
                    {da.roic_pct != null ? ` · ROIC ${da.roic_pct}%` : ''}
                  </span>
                  {da.tracking_metric && (
                    <span style={{ color: '#475569' }}>唯一跟踪：{da.tracking_metric}</span>
                  )}
                  {enr.has_upcoming_6m_unlock && (
                    <Tag color="orange" style={{ margin: 0 }}>解禁 {enr.next_unlock_date}</Tag>
                  )}
                  {enr.recent_lhb && (
                    <Tag color="volcano" style={{ margin: 0 }}>近10日龙虎榜 {enr.recent_lhb.date?.slice(5)}</Tag>
                  )}
                </Space>
                {sa?.available && (
                  <Button
                    size="small"
                    type="primary"
                    ghost
                    onClick={() => applySuggestedAlert(activeSymbol.code, activeSymbol.name, sa.alert_low, sa.alert_high)}
                  >
                    套用安全垫预警 ({sa.alert_low}~{sa.alert_high})
                  </Button>
                )}
              </div>
            );
          })()}
          <TerminalMainChart
            code={activeSymbol.code}
            name={activeSymbol.name}
            isIndex={activeSymbol.isIndex}
            quoteHint={activeQuoteHint}
            inWatchlist={watchlistCodeSet.has(activeSymbol.code)}
            chartMode={chartMode}
            onChartModeChange={setChartMode}
            onAddWatchlist={addCodeToWatchlist}
            onOpenMasterDrawer={openMasterDrawer}
            refreshTrigger={refreshTick}
          />

          <div className="term-panel" style={{ padding: '6px 12px 12px' }}>
            <Tabs
              size="small"
              items={[
                {
                  key: 'ladder',
                  label: (
                    <span>
                      <FireOutlined style={{ color: TERM_UP }} /> 开盘啦连板梯队 ({sent?.limit_up_count ?? 0})
                    </span>
                  ),
                  children: !sent ? (
                    <Spin size="small" />
                  ) : (
                    <Space direction="vertical" size={10} style={{ width: '100%' }}>
                      <div
                        className="term-mono"
                        style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(0, 1fr))', gap: 8 }}
                      >
                        <div style={{ padding: '7px 10px', borderRadius: 5, background: '#fff1f2', border: '1px solid #fecdd3' }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700, color: '#475569' }}>涨停家数</div>
                          <div style={{ fontSize: 21, fontWeight: 800, color: TERM_UP }}>{sent.limit_up_count}</div>
                        </div>
                        <div style={{ padding: '7px 10px', borderRadius: 5, background: '#ecfdf5', border: '1px solid #a7f3d0' }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700, color: '#475569' }}>跌停家数</div>
                          <div style={{ fontSize: 21, fontWeight: 800, color: TERM_DOWN }}>{sent.limit_down_count}</div>
                        </div>
                        <div style={{ padding: '7px 10px', borderRadius: 5, background: '#eff6ff', border: '1px solid #bfdbfe' }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700, color: '#475569' }}>封板率 / 炸板</div>
                          <div style={{ fontSize: 19, fontWeight: 800, color: TERM_ACCENT }}>
                            {sent.seal_rate_pct != null ? `${sent.seal_rate_pct}%` : '--'} · {sent.broken_count}家
                          </div>
                        </div>
                        <div style={{ padding: '7px 10px', borderRadius: 5, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700, color: '#475569' }}>最高高度</div>
                          <div style={{ fontSize: 20, fontWeight: 800, color: '#1d4ed8' }}>
                            {sent.max_height > 0 ? `${sent.max_height}板` : '--'}
                          </div>
                        </div>
                        <div style={{ padding: '7px 10px', borderRadius: 5, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700, color: '#475569' }}>昨涨停溢价 / 大面率</div>
                          <div style={{ fontSize: 17, fontWeight: 800, color: termColor(sent.prev_zt_avg_pct) }}>
                            {fmtPct(sent.prev_zt_avg_pct)}
                            {sent.big_noodle_rate_pct != null && (
                              <span style={{ fontSize: 12.5, color: sent.big_noodle_rate_pct >= 20 ? TERM_DOWN : '#475569', marginLeft: 5 }}>
                                面{sent.big_noodle_rate_pct}%
                              </span>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* 连板晋级率 & 四路聪明钱共振条 */}
                      <div
                        style={{
                          display: 'flex',
                          flexWrap: 'wrap',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 8,
                          padding: '6px 10px',
                          borderRadius: 6,
                          background: '#f8fafc',
                          border: '1px solid #e2e8f0',
                          fontSize: 12.5,
                        }}
                      >
                        <Space size={8} wrap className="term-mono">
                          <span style={{ fontWeight: 700, color: '#334155' }}>晋级率:</span>
                          <span>1进2 <b>{sent.promotion_rates?.['1_to_2_pct'] != null ? `${sent.promotion_rates['1_to_2_pct']}%` : '--'}</b></span>
                          <span>2进3 <b>{sent.promotion_rates?.['2_to_3_pct'] != null ? `${sent.promotion_rates['2_to_3_pct']}%` : '--'}</b></span>
                          <span>3进4+ <b>{sent.promotion_rates?.['3_to_4p_pct'] != null ? `${sent.promotion_rates['3_to_4p_pct']}%` : '--'}</b></span>
                        </Space>
                        {smartMoney && (
                          <Space size={6} wrap>
                            <Tag
                              style={{
                                margin: 0,
                                background: smartMoney.resonance_color || TERM_ACCENT,
                                color: '#ffffff',
                                border: 'none',
                                fontWeight: 800,
                              }}
                            >
                              聪明钱 · {smartMoney.resonance_label}
                            </Tag>
                            {smartMoney.macro_erp?.erp_pct != null && (
                              <span className="term-mono" style={{ color: '#0f172a', fontWeight: 700 }}>
                                ERP {smartMoney.macro_erp.erp_pct}%
                              </span>
                            )}
                            {smartMoney.lhb?.inst_net_buy_yi != null && (
                              <span className="term-mono" style={{ color: termColor(smartMoney.lhb.inst_net_buy_yi), fontWeight: 700 }}>
                                机构龙虎 {smartMoney.lhb.inst_net_buy_yi > 0 ? '+' : ''}{smartMoney.lhb.inst_net_buy_yi}亿
                              </span>
                            )}
                            {(smartMoney.top_industries || []).slice(0, 2).map((ind: any, idx: number) => (
                              <Tag
                                key={idx}
                                color="blue"
                                style={{ margin: 0, cursor: 'pointer' }}
                                onClick={() => {
                                  setDrillIndustry(ind.name);
                                  setDeskView('industry');
                                }}
                              >
                                {ind.name}
                              </Tag>
                            ))}
                          </Space>
                        )}
                      </div>

                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 8 }}>
                        {(sent.ladder || []).map((tier: any) => (
                          <div
                            key={tier.tier}
                            style={{
                              background: '#f8fafc',
                              border: '1px solid #cbd5e1',
                              borderRadius: 5,
                              padding: 8,
                            }}
                          >
                            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                              <Tag color={tier.tier === '4板+' ? 'red' : tier.tier === '3板' ? 'volcano' : tier.tier === '2板' ? 'cyan' : 'blue'} style={{ margin: 0 }}>
                                {tier.tier}
                              </Tag>
                              <span className="term-mono" style={{ fontSize: 12.5, color: '#475569' }}>{tier.count}家</span>
                            </div>
                            {(tier.leaders || []).length === 0 ? (
                              <div style={{ fontSize: 13, color: '#64748b' }}>暂无</div>
                            ) : (
                              <Space direction="vertical" size={4} style={{ width: '100%' }}>
                                {tier.leaders.map((st: any) => (
                                  <div
                                    key={st.code}
                                    onClick={() => setActiveSymbol({ code: st.code, name: st.name, isIndex: false })}
                                    style={{
                                      display: 'flex',
                                      justifyContent: 'space-between',
                                      alignItems: 'center',
                                      padding: '4px 6px',
                                      borderRadius: 4,
                                      background: activeSymbol.code === st.code ? '#dbeafe' : '#ffffff',
                                      border: '1px solid #e2e8f0',
                                      cursor: 'pointer',
                                    }}
                                  >
                                    <div>
                                      <div style={{ fontSize: 14, fontWeight: 800, color: '#0f172a' }}>{st.name}</div>
                                      <div style={{ fontSize: 12, color: '#475569' }}>{st.industry || st.code}</div>
                                    </div>
                                    <span className="term-mono" style={{ fontSize: 13, fontWeight: 800, color: TERM_UP }}>
                                      {st.boards}板
                                    </span>
                                  </div>
                                ))}
                              </Space>
                            )}
                          </div>
                        ))}
                      </div>
                    </Space>
                  ),
                },
                {
                  key: 'fund',
                  label: `💰 主力净流入 Top ${mainFundTop.length}`,
                  children: (
                    <Table
                      rowKey="code"
                      size="small"
                      pagination={false}
                      scroll={{ x: 460 }}
                      columns={fundColumns}
                      dataSource={mainFundTop}
                      locale={{ emptyText: <Empty description="暂无主力资金数据" /> }}
                    />
                  ),
                },
                {
                  key: 'screener',
                  label: '🎯 异动选股雷达',
                  children: (
                    <ClientScreenerCard
                      watchlistCodes={watchlistCodeSet}
                      onAddWatchlist={addCodeToWatchlist}
                    />
                  ),
                },
                {
                  key: 'sectors',
                  label: '📊 板块红绿热力',
                  children: (
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 800, color: TERM_UP, marginBottom: 6 }}>领涨主线 Top 6（点击一键钻取龙头）</div>
                        <Space direction="vertical" size={5} style={{ width: '100%' }}>
                          {upSectors.length ? (
                            upSectors.map((s: any, idx: number) => {
                              const secName = s.name || s.sector;
                              return (
                                <div
                                  key={idx}
                                  onClick={() => {
                                    if (secName) {
                                      setDrillIndustry(secName);
                                      setDeskView('industry');
                                    }
                                  }}
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    padding: '6px 10px',
                                    borderRadius: 4,
                                    background: '#fff1f2',
                                    borderLeft: `3px solid ${TERM_UP}`,
                                    cursor: 'pointer',
                                  }}
                                >
                                  <span style={{ fontSize: 14.5, fontWeight: 700, color: '#0f172a' }}>{secName}</span>
                                  <Space size={8}>
                                    <span className="term-mono" style={{ fontWeight: 800, color: TERM_UP }}>
                                      {fmtPct(s.pct ?? s.change_pct)}
                                    </span>
                                    <span style={{ fontSize: 11.5, color: TERM_ACCENT, fontWeight: 700 }}>钻取 →</span>
                                  </Space>
                                </div>
                              );
                            })
                          ) : (
                            <Text type="secondary">暂无板块数据</Text>
                          )}
                        </Space>
                      </div>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 800, color: TERM_DOWN, marginBottom: 6 }}>领跌承压 Top 6（点击一键钻取成分）</div>
                        <Space direction="vertical" size={5} style={{ width: '100%' }}>
                          {downSectors.length ? (
                            downSectors.map((s: any, idx: number) => {
                              const secName = s.name || s.sector;
                              return (
                                <div
                                  key={idx}
                                  onClick={() => {
                                    if (secName) {
                                      setDrillIndustry(secName);
                                      setDeskView('industry');
                                    }
                                  }}
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    padding: '6px 10px',
                                    borderRadius: 4,
                                    background: '#ecfdf5',
                                    borderLeft: `3px solid ${TERM_DOWN}`,
                                    cursor: 'pointer',
                                  }}
                                >
                                  <span style={{ fontSize: 14.5, fontWeight: 700, color: '#0f172a' }}>{secName}</span>
                                  <Space size={8}>
                                    <span className="term-mono" style={{ fontWeight: 800, color: TERM_DOWN }}>
                                      {fmtPct(s.pct ?? s.change_pct)}
                                    </span>
                                    <span style={{ fontSize: 11.5, color: TERM_ACCENT, fontWeight: 700 }}>钻取 →</span>
                                  </Space>
                                </div>
                              );
                            })
                          ) : (
                            <Text type="secondary">暂无板块数据</Text>
                          )}
                        </Space>
                      </div>
                    </div>
                  ),
                },
              ]}
            />
          </div>
        </div>

        <TerminalRightRail
          tapeChanges={tapeChanges}
          continuity={continuity}
          newsItems={newsItems}
          onSelectStock={(code, name) => setActiveSymbol({ code, name, isIndex: false })}
        />
      </div>
      )}

      {/* 不离屏：六大投资研究大师白盒体检抽屉 */}
      <Drawer
        open={masterDrawerOpen}
        onClose={() => setMasterDrawerOpen(false)}
        width={760}
        title={
          <Space size={8}>
            <TrophyOutlined style={{ color: TERM_ACCENT }} />
            <span style={{ fontWeight: 800, fontSize: 16 }}>
              六大研究大师白盒体检 · {masterDrawerTarget?.name || ''} ({masterDrawerTarget?.code || ''})
            </span>
          </Space>
        }
        extra={
          masterDrawerTarget && (
            <Button
              size="small"
              type="primary"
              icon={<SearchOutlined />}
              onClick={() => {
                setMasterDrawerOpen(false);
                navigate(`/stock-research?codes=${encodeURIComponent(masterDrawerTarget.code)}`);
              }}
            >
              进入完整估值研报页
            </Button>
          )
        }
      >
        {masterDrawerLoading ? (
          <div style={{ textAlign: 'center', padding: '72px 0' }}>
            <Spin size="large" tip="正在用巴菲特 / 彼得·林奇 / 格雷厄姆 / 霍华德·马克斯 / 费雪 / 段永平六套框架穿透财报与估值..." />
          </div>
        ) : masterDrawerItem ? (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <div
              className="term-mono"
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(4, minmax(0, 1fr))',
                gap: 8,
              }}
            >
              <div style={{ padding: '8px 10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                <div style={{ fontSize: 12, color: '#475569' }}>PE (TTM)</div>
                <div style={{ fontSize: 18, fontWeight: 800, color: '#0f172a' }}>
                  {masterDrawerItem.pe != null ? Number(masterDrawerItem.pe).toFixed(1) : '--'}
                </div>
              </div>
              <div style={{ padding: '8px 10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                <div style={{ fontSize: 12, color: '#475569' }}>PB</div>
                <div style={{ fontSize: 18, fontWeight: 800, color: '#0f172a' }}>
                  {masterDrawerItem.pb != null ? Number(masterDrawerItem.pb).toFixed(2) : '--'}
                </div>
              </div>
              <div style={{ padding: '8px 10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                <div style={{ fontSize: 12, color: '#475569' }}>ROE</div>
                <div style={{ fontSize: 18, fontWeight: 800, color: TERM_ACCENT }}>
                  {masterDrawerItem.roe != null ? `${Number(masterDrawerItem.roe).toFixed(1)}%` : '--'}
                </div>
              </div>
              <div style={{ padding: '8px 10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                <div style={{ fontSize: 12, color: '#475569' }}>股息率</div>
                <div style={{ fontSize: 18, fontWeight: 800, color: TERM_UP }}>
                  {masterDrawerItem.div_yield_pct != null ? `${Number(masterDrawerItem.div_yield_pct).toFixed(2)}%` : '--'}
                </div>
              </div>
            </div>

            {masterDrawerItem.deep_fundamentals?.dual_axis_score && (() => {
              const da = masterDrawerItem.deep_fundamentals.dual_axis_score;
              const sa = masterDrawerItem.deep_fundamentals.suggested_alerts;
              const dCode = masterDrawerTarget?.code || masterDrawerItem.code || '';
              const dName = masterDrawerItem.name || masterDrawerTarget?.name || dCode;
              return (
                <div
                  style={{
                    padding: '10px 12px',
                    borderRadius: 6,
                    background: '#eff6ff',
                    border: '1px solid #bfdbfe',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: 8,
                  }}
                >
                  <div>
                    <Space size={8} wrap>
                      <Tag color={da.quality_score >= 65 && da.value_score >= 60 ? 'red' : 'blue'} style={{ margin: 0, fontWeight: 800 }}>
                        {da.quadrant_tag}
                      </Tag>
                      <span className="term-mono" style={{ fontWeight: 800, color: '#0f172a' }}>
                        好坏轴 {da.quality_score} / 价值轴 {da.value_score}
                        {da.roic_pct != null ? ` · ROIC ${da.roic_pct}%` : ''}
                      </span>
                    </Space>
                    {da.tracking_metric && (
                      <div style={{ fontSize: 12.5, color: '#334155', marginTop: 4 }}>
                        唯一核心跟踪指标：{da.tracking_metric}
                      </div>
                    )}
                  </div>
                  {sa?.available && dCode && (
                    <Button
                      size="small"
                      type="primary"
                      onClick={() => applySuggestedAlert(dCode, dName, sa.alert_low, sa.alert_high)}
                    >
                      套用安全垫预警 ({sa.alert_low}~{sa.alert_high})
                    </Button>
                  )}
                </div>
              );
            })()}

            <MasterScorecardPanel
              data={masterDrawerItem.master_frameworks}
              stockName={masterDrawerItem.name || masterDrawerTarget?.name}
            />
          </Space>
        ) : (
          <Empty description="暂无该标的大师体检数据，请点击右上角进入完整估值研报页" />
        )}
      </Drawer>

      <Modal
        title={`持仓与价格预警 · ${editingItem?.name || editingItem?.code || ''}`}
        open={Boolean(editingItem)}
        onOk={saveEditModal}
        onCancel={() => setEditingItem(null)}
        okText="保存"
        cancelText="取消"
      >
        <Space direction="vertical" size={12} style={{ width: '100%', paddingTop: 8 }}>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>持仓成本价（元）</div>
            <InputNumber style={{ width: '100%' }} min={0} step={0.1} value={editCost} onChange={(v) => setEditCost(typeof v === 'number' ? v : null)} />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>持股数量（股）</div>
            <InputNumber style={{ width: '100%' }} min={0} step={100} value={editShares} onChange={(v) => setEditShares(typeof v === 'number' ? v : null)} />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>突破高价预警（元）</div>
            <InputNumber style={{ width: '100%' }} min={0} step={0.1} value={editAlertHigh} onChange={(v) => setEditAlertHigh(typeof v === 'number' ? v : null)} />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>跌破低价预警（元）</div>
            <InputNumber style={{ width: '100%' }} min={0} step={0.1} value={editAlertLow} onChange={(v) => setEditAlertLow(typeof v === 'number' ? v : null)} />
          </div>
        </Space>
      </Modal>
    </div>
  );
};
