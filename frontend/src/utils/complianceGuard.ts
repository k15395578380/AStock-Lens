export interface CardHeroStat {
  label: string;
  value: string;
  tone?: 'up' | 'down' | 'neutral';
}

export interface CardHeroSpec {
  headline: string;
  template_headline: string;
  hero_stats: CardHeroStat[];
  compliance?: {
    passed: boolean;
    hits: string[];
    source: string;
  };
}

/**
 * 持牌证券投顾四大类禁用词库（与后端 backend/app/services/compliance_guard.py 同源对齐）
 */
export const ADVISOR_FORBIDDEN_WORDS: string[] = [
  // ① 荐股与买卖指令
  '买入',
  '卖出',
  '抄底',
  '逃顶',
  '满仓',
  '空仓',
  '加仓',
  '减仓',
  '建仓',
  '清仓',
  '梭哈',
  '追涨',
  '杀跌',
  '必买',
  '目标价',
  '止盈位',
  '止损位',
  '推荐代码',
  // ② 收益承诺与确定性夸大
  '必涨',
  '暴涨',
  '翻倍',
  '稳赚',
  '保本',
  '无风险',
  '躺赚',
  '捡钱',
  '确定性机会',
  '铁底',
  '黄金坑',
  '主升浪开启',
  '闭眼买',
  // ③ 恐慌渲染与极端情绪
  '崩盘',
  '暴跌预警',
  '股灾',
  '血洗',
  '踩踏',
  '赶紧跑',
  '割肉',
  '全线溃败',
  // ④ 违规诱导营销
  '私信领',
  '回复关键词',
  '免费诊股',
  '加群',
  '带单',
  '内幕',
  '主力建仓',
  '庄家',
];

export interface HeadlineComplianceResult {
  passed: boolean;
  hits: string[];
}

export function scanComplianceWords(text: string): string[] {
  const normalized = (text || '').trim();
  if (!normalized) return [];
  const hits = ADVISOR_FORBIDDEN_WORDS.filter((w) => normalized.includes(w));
  return Array.from(new Set(hits));
}

export function checkHeadlineCompliance(text: string): HeadlineComplianceResult {
  const uniqueHits = scanComplianceWords(text);
  return {
    passed: uniqueHits.length === 0,
    hits: uniqueHits,
  };
}
