export type OpsMilestoneKey = 'morning' | 'intraday' | 'review' | 'ipo' | 'stock';

export interface DailyOpsRecord {
  date: string;
  milestones: Record<OpsMilestoneKey, boolean>;
  outreachCount: number;
  lastActionLabel: string;
  updatedAt: string;
}

const STORAGE_KEY = 'astock_daily_ops_ledger_v1';
export const OPS_UPDATED_EVENT = 'astock-ops-updated';

export function getTodayKey(now = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function getRecommendedDailyPath(now = new Date()): string {
  const mins = now.getHours() * 60 + now.getMinutes();
  // 09:25 之前默认盘前速递；09:25–15:05 默认盘中看盘；15:05 之后默认盘后复盘
  if (mins < 9 * 60 + 25) return '/morning-brief';
  if (mins <= 15 * 60 + 5) return '/intraday-cockpit';
  return '/review';
}

export function getSessionRhythmHint(now = new Date()): { label: string; targetPath: string } {
  const mins = now.getHours() * 60 + now.getMinutes();
  if (mins < 9 * 60 + 25) return { label: '盘前窗口 · 先发晨报抢占首屏', targetPath: '/morning-brief' };
  if (mins <= 15 * 60 + 5) return { label: '盘中窗口 · 盯盘同步发快评', targetPath: '/intraday-cockpit' };
  return { label: '盘后窗口 · 发复盘并做 1 对 1 转化', targetPath: '/review' };
}

function emptyRecord(date: string): DailyOpsRecord {
  return {
    date,
    milestones: {
      morning: false,
      intraday: false,
      review: false,
      ipo: false,
      stock: false,
    },
    outreachCount: 0,
    lastActionLabel: '',
    updatedAt: '',
  };
}

function readLedger(): Record<string, DailyOpsRecord> {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

function writeLedger(ledger: Record<string, DailyOpsRecord>): void {
  if (typeof window === 'undefined') return;
  try {
    // 仅保留最近 30 天，避免 localStorage 膨胀
    const keys = Object.keys(ledger).sort().slice(-30);
    const trimmed: Record<string, DailyOpsRecord> = {};
    for (const k of keys) trimmed[k] = ledger[k];
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
    window.dispatchEvent(new CustomEvent(OPS_UPDATED_EVENT));
  } catch {
    // ignore storage quota errors
  }
}

export function getTodayOps(): DailyOpsRecord {
  const today = getTodayKey();
  const ledger = readLedger();
  const rec = ledger[today];
  if (!rec) return emptyRecord(today);
  return {
    ...emptyRecord(today),
    ...rec,
    milestones: {
      ...emptyRecord(today).milestones,
      ...(rec.milestones || {}),
    },
  };
}

export function getOpsStreak(): number {
  const ledger = readLedger();
  const activeDates = Object.keys(ledger)
    .filter((d) => {
      const r = ledger[d];
      if (!r) return false;
      const doneAny = Object.values(r.milestones || {}).some(Boolean);
      return doneAny || (r.outreachCount || 0) > 0;
    })
    .sort()
    .reverse();

  if (activeDates.length === 0) return 0;

  // 计算连续有运营记录的天数（周末跳过自然日断档不算中断，简化为最近 14 天内有记录的有效日计数）
  const today = getTodayKey();
  let streak = 0;
  let cursor = new Date(`${today}T12:00:00`);
  for (let i = 0; i < 21; i += 1) {
    const key = getTodayKey(cursor);
    const dayOfWeek = cursor.getDay();
    if (activeDates.includes(key)) {
      streak += 1;
    } else if (i === 0) {
      // 今天尚未开始，允许看昨天是否连续
    } else if (dayOfWeek === 0 || dayOfWeek === 6) {
      // 周末非交易日不打断连续性
    } else {
      break;
    }
    cursor.setDate(cursor.getDate() - 1);
  }
  return streak;
}

export function recordOpsAction(opts: {
  milestone?: OpsMilestoneKey;
  incrementOutreach?: boolean;
  label?: string;
}): DailyOpsRecord {
  const today = getTodayKey();
  const ledger = readLedger();
  const prev = ledger[today] ? { ...emptyRecord(today), ...ledger[today] } : emptyRecord(today);
  const nextMilestones = {
    ...emptyRecord(today).milestones,
    ...(prev.milestones || {}),
  };
  if (opts.milestone) {
    nextMilestones[opts.milestone] = true;
  }
  const now = new Date();
  const hhmm = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  const updated: DailyOpsRecord = {
    date: today,
    milestones: nextMilestones,
    outreachCount: (prev.outreachCount || 0) + (opts.incrementOutreach ? 1 : 0),
    lastActionLabel: opts.label ? `${hhmm} ${opts.label}` : prev.lastActionLabel,
    updatedAt: now.toISOString(),
  };
  ledger[today] = updated;
  writeLedger(ledger);
  return updated;
}
