import { QuoteItem, WatchItem } from '../components/TerminalLeftWatchlist';

export interface TriggeredPriceAlert {
  key: string;
  code: string;
  name: string;
  direction: 'high' | 'low';
  price: number;
  threshold: number;
  pct: number | null;
  message: string;
}

const ALERT_FIRED_STORAGE_KEY = 'astock_watch_alerts_fired_v1';

export function getTodayDateStr(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export function loadFiredAlertKeys(todayStr = getTodayDateStr()): Set<string> {
  if (typeof window === 'undefined') return new Set();
  try {
    const raw = window.localStorage.getItem(ALERT_FIRED_STORAGE_KEY);
    if (!raw) return new Set();
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return new Set();
    const prefix = `${todayStr}:`;
    return new Set(arr.filter((k) => typeof k === 'string' && k.startsWith(prefix)));
  } catch {
    return new Set();
  }
}

export function saveFiredAlertKeys(keys: Set<string>, todayStr = getTodayDateStr()): void {
  if (typeof window === 'undefined') return;
  try {
    const prefix = `${todayStr}:`;
    const list = Array.from(keys).filter((k) => k.startsWith(prefix)).slice(-200);
    window.localStorage.setItem(ALERT_FIRED_STORAGE_KEY, JSON.stringify(list));
  } catch {
    // ignore storage errors
  }
}

/**
 * 评估价格预警：同一标的同一方向同一阈值每个自然日只触发 1 次；
 * 文案只陈述客观触线事实，不包含任何买卖建议（符合对客合规要求）。
 */
export function evaluateWatchlistAlerts(
  watchlist: WatchItem[],
  quotesMap: Record<string, QuoteItem>,
  firedSet: Set<string>,
  todayStr = getTodayDateStr()
): TriggeredPriceAlert[] {
  const triggered: TriggeredPriceAlert[] = [];

  for (const w of watchlist) {
    const q = quotesMap[w.code];
    const px = q?.price;
    if (px == null || Number.isNaN(px) || px <= 0) continue;

    const displayName = (q?.name || w.name || w.code).trim();

    if (w.alertHigh != null && w.alertHigh > 0 && px >= w.alertHigh) {
      const key = `${todayStr}:${w.code}:high:${Number(w.alertHigh).toFixed(4)}`;
      if (!firedSet.has(key)) {
        firedSet.add(key);
        triggered.push({
          key,
          code: w.code,
          name: displayName,
          direction: 'high',
          price: px,
          threshold: w.alertHigh,
          pct: q?.pct ?? null,
          message: `${displayName}(${w.code}) 现价 ${px.toFixed(2)} 元，价格触及设定高价线 ${Number(w.alertHigh).toFixed(2)} 元`,
        });
      }
    }

    if (w.alertLow != null && w.alertLow > 0 && px <= w.alertLow) {
      const key = `${todayStr}:${w.code}:low:${Number(w.alertLow).toFixed(4)}`;
      if (!firedSet.has(key)) {
        firedSet.add(key);
        triggered.push({
          key,
          code: w.code,
          name: displayName,
          direction: 'low',
          price: px,
          threshold: w.alertLow,
          pct: q?.pct ?? null,
          message: `${displayName}(${w.code}) 现价 ${px.toFixed(2)} 元，价格触及设定低价线 ${Number(w.alertLow).toFixed(2)} 元`,
        });
      }
    }
  }

  return triggered;
}

export function requestBrowserNotificationPermission(): void {
  if (typeof window === 'undefined' || typeof Notification === 'undefined') return;
  if (Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {});
  }
}

export function sendSystemPriceNotification(alert: TriggeredPriceAlert, onClick?: () => void): void {
  if (typeof window === 'undefined' || typeof Notification === 'undefined') return;
  if (Notification.permission !== 'granted') return;
  try {
    const title = alert.direction === 'high' ? `🔔 触及高价线 · ${alert.name}` : `🔔 触及低价线 · ${alert.name}`;
    const n = new Notification(title, {
      body: alert.message,
      tag: alert.key,
    });
    if (onClick) {
      n.onclick = () => {
        window.focus();
        onClick();
        n.close();
      };
    }
  } catch {
    // ignore browser notification restrictions
  }
}
