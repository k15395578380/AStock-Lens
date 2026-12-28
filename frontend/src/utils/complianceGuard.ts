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

const NEGATION_EXEMPT_WORDS = new Set([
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
]);
const OBJECTIVE_FLOW_WORDS = new Set(['买入', '卖出']);
const NEGATION_PREFIX_RE =
  /(?:不急着|别急着|切忌|切勿|不要|不宜|不必|不用|无需|避免|警惕|谨防|防止|拒绝|暂不|先不|并非|不是|没有|严禁|忌|勿|别|不|莫|慎|少|未)[\u4e00-\u9fa5]{0,3}$/;
const OBJECTIVE_FLOW_PREFIX_RE =
  /(?:净|北向|南向|外资|机构|主力|游资|融资|融券|大宗|回购|增持|席位|资金|陆股通|沪股通|深股通)$/;

function isExemptComplianceMatch(text: string, index: number, word: string): boolean {
  const before = text.slice(Math.max(0, index - 6), index);
  if (OBJECTIVE_FLOW_WORDS.has(word) && OBJECTIVE_FLOW_PREFIX_RE.test(before)) return true;
  if (NEGATION_EXEMPT_WORDS.has(word) && NEGATION_PREFIX_RE.test(before)) return true;
  return false;
}

export function scanComplianceWords(text: string): string[] {
  const normalized = (text || '').trim();
  if (!normalized) return [];
  const hits: string[] = [];
  for (const w of ADVISOR_FORBIDDEN_WORDS) {
    let pos = normalized.indexOf(w);
    while (pos !== -1) {
      if (!isExemptComplianceMatch(normalized, pos, w)) {
        hits.push(w);
        break;
      }
      pos = normalized.indexOf(w, pos + w.length);
    }
  }
  return Array.from(new Set(hits));
}

export function checkHeadlineCompliance(text: string): HeadlineComplianceResult {
  const uniqueHits = scanComplianceWords(text);
  return {
    passed: uniqueHits.length === 0,
    hits: uniqueHits,
  };
}
