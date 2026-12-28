// 统一后端 API 请求封装、内存 SWR 缓存与请求去重、A 股红涨绿跌格式化工具

const MAX_GET_CACHE = 120;
const _getCache = new Map<string, { data: any; ts: number }>();
const _inflight = new Map<string, Promise<any>>();

function _setGetCache(url: string, data: any, ts: number): void {
  if (_getCache.has(url)) _getCache.delete(url);
  _getCache.set(url, { data, ts });
  while (_getCache.size > MAX_GET_CACHE) {
    const oldest = _getCache.keys().next().value;
    if (oldest !== undefined) _getCache.delete(oldest);
    else break;
  }
}

export function getCachedApi<T = any>(url: string, maxAgeMs = 10 * 60_000): { data: T; ageMs: number } | null {
  const hit = _getCache.get(url);
  if (!hit) return null;
  const ageMs = Date.now() - hit.ts;
  if (ageMs > maxAgeMs) {
    _getCache.delete(url);
    return null;
  }
  return { data: hit.data as T, ageMs };
}

export function invalidateApiCache(prefix?: string): void {
  if (!prefix) {
    _getCache.clear();
    return;
  }
  for (const k of Array.from(_getCache.keys())) {
    if (k.startsWith(prefix)) _getCache.delete(k);
  }
}

export function readSessionSnap<T = any>(key: string, maxAgeMs = 15 * 60_000): T | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return null;
    const obj = JSON.parse(raw);
    if (!obj || typeof obj.ts !== 'number' || Date.now() - obj.ts > maxAgeMs) return null;
    return obj.data as T;
  } catch {
    return null;
  }
}

export function writeSessionSnap(key: string, data: any): void {
  if (typeof window === 'undefined' || data == null) return;
  try {
    window.sessionStorage.setItem(key, JSON.stringify({ ts: Date.now(), data }));
  } catch {
    // ignore quota errors
  }
}

export interface SwrOptions<T> {
  ttlMs?: number;
  staleMs?: number;
  force?: boolean;
  onRevalidate?: (fresh: T) => void;
}

/**
 * 零资源前端 SWR（Stale-While-Revalidate）：
 * - 新鲜命中（age <= ttlMs）：0ms 直出，零网络请求；
 * - 软过期命中（ttlMs < age <= staleMs）：0ms 秒返旧值渲染，后台单飞静默刷新后通过 onRevalidate 无缝更新；
 * - 强制刷新或硬未命中：直接走去重 apiFetch。
 */
export async function apiFetchSWR<T = any>(url: string, opts: SwrOptions<T> = {}): Promise<T> {
  const { ttlMs = 15_000, staleMs = 180_000, force = false, onRevalidate } = opts;
  if (!force && !url.includes('force=true')) {
    const hit = getCachedApi<T>(url, staleMs);
    if (hit) {
      if (hit.ageMs <= ttlMs) {
        return hit.data;
      }
      // 软过期：秒返旧值，后台静默更新
      void apiFetch<T>(url)
        .then((fresh) => {
          onRevalidate?.(fresh);
        })
        .catch(() => {});
      return hit.data;
    }
  }
  return apiFetch<T>(url);
}

export async function apiFetch<T = any>(url: string, options?: RequestInit): Promise<T> {
  const method = (options?.method || 'GET').toUpperCase();
  const isGet = method === 'GET';

  if (isGet) {
    // /api/health 30 秒内直接复用内存缓存，避免切页重复请求
    if (url === '/api/health') {
      const hit = getCachedApi<T>(url, 30_000);
      if (hit) return hit.data;
    }
    const pending = _inflight.get(url);
    if (pending) return pending as Promise<T>;
  }

  const run = (async (): Promise<T> => {
    const retryDelays = isGet ? [350, 900] : [];
    let res: Response | null = null;
    let lastNetErr: any = null;

    for (let attempt = 0; attempt <= retryDelays.length; attempt += 1) {
      try {
        res = await fetch(url, {
          headers: {
            'Content-Type': 'application/json',
            ...(options?.headers || {}),
          },
          ...options,
        });
        if (isGet && (res.status === 502 || res.status === 503 || res.status === 504) && attempt < retryDelays.length) {
          await new Promise((r) => window.setTimeout(r, retryDelays[attempt]));
          continue;
        }
        break;
      } catch (err: any) {
        lastNetErr = err;
        if (!options?.signal?.aborted && isGet && attempt < retryDelays.length) {
          await new Promise((r) => window.setTimeout(r, retryDelays[attempt]));
          continue;
        }
        throw err;
      }
    }

    if (!res) {
      throw lastNetErr || new Error('网络请求中断，请重试');
    }
    if (!res.ok) {
      let errMsg = `请求失败 (${res.status})`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) {
          errMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch {
        // ignore
      }
      throw new Error(errMsg);
    }
    const data: T = await res.json();
    if (isGet) {
      const now = Date.now();
      if (!url.includes('force=true')) {
        _setGetCache(url, data, now);
      } else {
        // 强制刷新成功后，同步回填对应的非强制缓存键，切页回来 0ms 展示最新数据
        if (url.endsWith('?force=true')) _setGetCache(url.split('?')[0], data, now);
        _setGetCache(url.replace('force=true', 'force=false'), data, now);
      }
    } else {
      // 写操作自动清理同前缀缓存，防止页面展示过期状态
      const segs = url.split('?')[0].split('/').filter(Boolean);
      if (segs.length >= 2) {
        const prefix = `/${segs[0]}/${segs[1]}`;
        invalidateApiCache(prefix);
        if (prefix === '/api/settings') invalidateApiCache('/api/health');
      }
    }
    return data;
  })();

  if (isGet) {
    _inflight.set(url, run);
    const clearPending = () => {
      if (_inflight.get(url) === run) _inflight.delete(url);
    };
    void run.then(clearPending, clearPending);
  }
  return run;
}

export interface StreamCallbacks {
  onMeta?: (model: string) => void;
  onDelta: (chunk: string, accumulated: string) => void;
  onDone?: (meta: { model?: string; updated_at?: string }) => void;
}

export async function apiStreamPost(
  url: string,
  payload: Record<string, any>,
  callbacks: StreamCallbacks,
): Promise<{ content: string; model: string; updated_at: string }> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.body) {
    let errMsg = `流式请求失败 (${res.status})`;
    try {
      const errJson = await res.json();
      if (errJson?.detail) {
        errMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // ignore
    }
    throw new Error(errMsg);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let accumulated = '';
  let model = '';
  let updatedAt = '';

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() || '';
    for (const block of parts) {
      const line = block.trim();
      if (!line.startsWith('data:')) continue;
      const rawJson = line.slice(5).trim();
      if (!rawJson) continue;
      let ev: any = null;
      try {
        ev = JSON.parse(rawJson);
      } catch {
        continue;
      }
      if (ev.type === 'meta') {
        model = ev.model || model;
        callbacks.onMeta?.(model);
      } else if (ev.type === 'delta') {
        const chunk = ev.text || '';
        accumulated += chunk;
        callbacks.onDelta(chunk, accumulated);
      } else if (ev.type === 'done') {
        model = ev.model || model;
        updatedAt = ev.updated_at || '';
        callbacks.onDone?.({ model, updated_at: updatedAt });
      } else if (ev.type === 'error') {
        throw new Error(ev.message || 'AI 流式生成中断');
      }
    }
  }

  return { content: accumulated, model, updated_at: updatedAt };
}

export const A_UP_COLOR = '#C92A2A';
export const A_DOWN_COLOR = '#18794E';
export const A_FLAT_COLOR = '#64748B';
export const A_UP_COLOR_DARK = '#F26363';
export const A_DOWN_COLOR_DARK = '#3DD68C';
export const A_UP_BAR = '#D9383A';
export const A_DOWN_BAR = '#1E9E63';

export function pctColor(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return A_FLAT_COLOR;
  if (val > 0) return A_UP_COLOR;
  if (val < 0) return A_DOWN_COLOR;
  return A_FLAT_COLOR;
}

export function fmtPct(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '--';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(digits)}%`;
}

export function fmtNum(val: number | null | undefined, digits = 2, suffix = ''): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '--';
  return `${val.toFixed(digits)}${suffix}`;
}

export function fmtAmount(yuan: number | null | undefined): string {
  if (yuan === null || yuan === undefined || Number.isNaN(yuan)) return '--';
  const abs = Math.abs(yuan);
  if (abs >= 1e8) return `${(yuan / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${(yuan / 1e4).toFixed(1)}万`;
  return `${yuan.toFixed(0)}`;
}
