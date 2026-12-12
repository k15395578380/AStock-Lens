import React, { useState } from 'react';
import { Segmented } from 'antd';
import {
  A_DOWN_BAR,
  A_DOWN_COLOR,
  A_UP_BAR,
  A_UP_COLOR,
} from '../api';

/**
 * 保持 100% 路由与 localStorage 键向后兼容：
 * - classic   -> 纯白现代版（GitHub 单行行情条 + 零轴蝴蝶反差图 + TG 三步因果链）
 * - blackgold -> 晨光暖白版（轻杂志双栏排版 + 衬线观点大标题 + 砖红竖线定调）
 * - wechat    -> 极速一屏版（手机一屏 3 秒速览快卡）
 */
export type ClientCardTemplateKey = 'classic' | 'blackgold' | 'wechat';

export const CLIENT_CARD_TEMPLATE_OPTIONS: Array<{ label: string; value: ClientCardTemplateKey }> = [
  { label: '纯白现代版', value: 'classic' },
  { label: '晨光暖白版', value: 'blackgold' },
  { label: '极速一屏版', value: 'wechat' },
];

export function useClientCardTemplate(storageKey: string, defaultTpl: ClientCardTemplateKey = 'classic') {
  const [template, setTemplateState] = useState<ClientCardTemplateKey>(() => {
    try {
      const saved = window.localStorage.getItem(`astock_card_tpl:${storageKey}`);
      if (saved === 'classic' || saved === 'blackgold' || saved === 'wechat') {
        return saved;
      }
    } catch {
      // ignore storage errors
    }
    return defaultTpl;
  });

  const setTemplate = (next: ClientCardTemplateKey) => {
    setTemplateState(next);
    try {
      window.localStorage.setItem(`astock_card_tpl:${storageKey}`, next);
    } catch {
      // ignore storage errors
    }
  };

  return [template, setTemplate] as const;
}

export const ClientCardTemplateSegmented: React.FC<{
  value: ClientCardTemplateKey;
  onChange: (val: ClientCardTemplateKey) => void;
}> = ({ value, onChange }) => (
  <Segmented
    size="small"
    value={value}
    onChange={(v) => onChange(v as ClientCardTemplateKey)}
    options={CLIENT_CARD_TEMPLATE_OPTIONS}
  />
);

export interface CardPalette {
  isDark: boolean;
  isEditorial: boolean;
  cardBg: string;
  cardBorder: string;
  cardText: string;
  subText: string;
  mutedText: string;
  accentColor: string;
  accentSoftBg: string;
  sectionTitle: string;
  sectionBadgeBg: string;
  sectionBadgeText: string;
  hairline: string;
  panelBg: string;
  panelBorder: string;
  subtleBg: string;
  upText: string;
  upPillBg: string;
  upBarTrack: string;
  upBarFill: string;
  downText: string;
  downPillBg: string;
  downBarTrack: string;
  downBarFill: string;
  highlightBoxBg: string;
  highlightBoxBorder: string;
  highlightTitle: string;
  highlightHint: string;
  verifBg: string;
  verifBorder: string;
  verifTitle: string;
  verdictBg: string;
  verdictBorder: string;
  verdictLabel: string;
  varBg: string;
  varBorder: string;
  varLabel: string;
  watchBg: string;
  watchBorder: string;
  watchLabel: string;
  pillNeutralBg: string;
  pillNeutralText: string;
  tagWarmBg: string;
  tagWarmText: string;
  tagColdBg: string;
  tagColdText: string;
  tagKeyBg: string;
  tagKeyText: string;
  footerBorder: string;
  serifFont: string;
  sansFont: string;
}

const SANS_FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", "Microsoft YaHei", sans-serif';
const SERIF_FONT = '"Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", Georgia, serif';

export function getClientCardPalette(tpl: ClientCardTemplateKey): CardPalette {
  if (tpl === 'blackgold') {
    // 晨光暖白版（Editorial Warm Ivory — 轻杂志双栏，零深黑/土豪金）
    return {
      isDark: false,
      isEditorial: true,
      cardBg: '#FAF8F4',
      cardBorder: '1px solid #E6E1D6',
      cardText: '#1C1917',
      subText: '#44403C',
      mutedText: '#78716C',
      accentColor: '#B91C1C',
      accentSoftBg: '#F4F0E8',
      sectionTitle: '#1C1917',
      sectionBadgeBg: '#B91C1C',
      sectionBadgeText: '#FFFFFF',
      hairline: '#E5E0D5',
      panelBg: '#FFFFFF',
      panelBorder: '1px solid #EAE5DA',
      subtleBg: '#F3EFE6',
      upText: '#C81E1E',
      upPillBg: '#FEF2F2',
      upBarTrack: '#EFEAE0',
      upBarFill: '#C81E1E',
      downText: '#15803D',
      downPillBg: '#F0FDF4',
      downBarTrack: '#EFEAE0',
      downBarFill: '#15803D',
      highlightBoxBg: '#F4F0E8',
      highlightBoxBorder: '1px solid #E5DEC9',
      highlightTitle: '#991B1B',
      highlightHint: '#57534E',
      verifBg: '#F5F2EB',
      verifBorder: '1px solid #E5DEC9',
      verifTitle: '#991B1B',
      verdictBg: '#F4F0E8',
      verdictBorder: '3px solid #B91C1C',
      verdictLabel: '#991B1B',
      varBg: '#FAF8F4',
      varBorder: '2px solid #A8A29E',
      varLabel: '#44403C',
      watchBg: '#FFFFFF',
      watchBorder: '2px solid #B91C1C',
      watchLabel: '#991B1B',
      pillNeutralBg: '#EFEAE0',
      pillNeutralText: '#44403C',
      tagWarmBg: '#FEE2E2',
      tagWarmText: '#B91C1C',
      tagColdBg: '#DCFCE7',
      tagColdText: '#15803D',
      tagKeyBg: '#FEF3C7',
      tagKeyText: '#92400E',
      footerBorder: '1px solid #E5E0D5',
      serifFont: SERIF_FONT,
      sansFont: SANS_FONT,
    };
  }

  if (tpl === 'wechat') {
    // 极速一屏版（3 秒快卡）
    return {
      isDark: false,
      isEditorial: false,
      cardBg: '#F8FAFC',
      cardBorder: '1px solid #E2E8F0',
      cardText: '#0F172A',
      subText: '#334155',
      mutedText: '#64748B',
      accentColor: '#1D4ED8',
      accentSoftBg: '#EFF6FF',
      sectionTitle: '#0F172A',
      sectionBadgeBg: '#0F172A',
      sectionBadgeText: '#FFFFFF',
      hairline: '#E2E8F0',
      panelBg: '#FFFFFF',
      panelBorder: '1px solid #E5EAF2',
      subtleBg: '#F1F5F9',
      upText: A_UP_COLOR,
      upPillBg: '#FFF5F5',
      upBarTrack: '#FEE2E2',
      upBarFill: A_UP_BAR,
      downText: A_DOWN_COLOR,
      downPillBg: '#F0FDF4',
      downBarTrack: '#DCFCE7',
      downBarFill: A_DOWN_BAR,
      highlightBoxBg: '#FFFFFF',
      highlightBoxBorder: '1px solid #E2E8F0',
      highlightTitle: '#1D4ED8',
      highlightHint: '#475569',
      verifBg: '#EFF6FF',
      verifBorder: '1px solid #BFDBFE',
      verifTitle: '#1D4ED8',
      verdictBg: '#FFFFFF',
      verdictBorder: '3px solid #1D4ED8',
      verdictLabel: '#1D4ED8',
      varBg: '#FFFFFF',
      varBorder: '3px solid #64748B',
      varLabel: '#334155',
      watchBg: '#F5F8FF',
      watchBorder: '3px solid #1D4ED8',
      watchLabel: '#1D4ED8',
      pillNeutralBg: '#EEF2FF',
      pillNeutralText: '#1E40AF',
      tagWarmBg: '#FEE2E2',
      tagWarmText: A_UP_COLOR,
      tagColdBg: '#DCFCE7',
      tagColdText: A_DOWN_COLOR,
      tagKeyBg: '#EFF6FF',
      tagKeyText: '#1D4ED8',
      footerBorder: '1px solid #E2E8F0',
      serifFont: SERIF_FONT,
      sansFont: SANS_FONT,
    };
  }

  // classic 纯白现代版（Modern Clarity — 纯白底 + 瑞士冰灰行情条 + 钴蓝点睛）
  return {
    isDark: false,
    isEditorial: false,
    cardBg: '#FFFFFF',
    cardBorder: '1px solid #E5E7EB',
    cardText: '#111827',
    subText: '#374151',
    mutedText: '#6B7280',
    accentColor: '#1D4ED8',
    accentSoftBg: '#F5F8FF',
    sectionTitle: '#111827',
    sectionBadgeBg: '#1D4ED8',
    sectionBadgeText: '#FFFFFF',
    hairline: '#EBEEF2',
    panelBg: '#F9FAFB',
    panelBorder: '1px solid #EBEEF2',
    subtleBg: '#F4F6F9',
    upText: '#DC2626',
    upPillBg: '#FEF2F2',
    upBarTrack: '#FEE2E2',
    upBarFill: '#EF4444',
    downText: '#16A34A',
    downPillBg: '#F0FDF4',
    downBarTrack: '#DCFCE7',
    downBarFill: '#22C55E',
    highlightBoxBg: '#F5F8FF',
    highlightBoxBorder: '1px solid #DBEAFE',
    highlightTitle: '#1D4ED8',
    highlightHint: '#4B5563',
    verifBg: '#F8FAFC',
    verifBorder: '1px solid #E2E8F0',
    verifTitle: '#1D4ED8',
    verdictBg: '#F5F8FF',
    verdictBorder: '3px solid #1D4ED8',
    verdictLabel: '#1D4ED8',
    varBg: '#F9FAFB',
    varBorder: '3px solid #64748B',
    varLabel: '#374151',
    watchBg: '#F5F8FF',
    watchBorder: '3px solid #1D4ED8',
    watchLabel: '#1D4ED8',
    pillNeutralBg: '#F3F4F6',
    pillNeutralText: '#374151',
    tagWarmBg: '#FEF2F2',
    tagWarmText: '#DC2626',
    tagColdBg: '#F0FDF4',
    tagColdText: '#16A34A',
    tagKeyBg: '#EFF6FF',
    tagKeyText: '#1D4ED8',
    footerBorder: '1px solid #EBEEF2',
    serifFont: SERIF_FONT,
    sansFont: SANS_FONT,
  };
}
