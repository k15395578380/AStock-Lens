// 统一后端 API 请求封装与 A 股红涨绿跌格式化工具

export async function apiFetch<T = any>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers || {}),
    },
    ...options,
  });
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
  return res.json();
}

export const A_UP_COLOR = '#cf1322';
export const A_DOWN_COLOR = '#1f8f4e';
export const A_FLAT_COLOR = '#64748b';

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
