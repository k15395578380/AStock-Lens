import React, { useState } from 'react';
import { Segmented } from 'antd';
import {
  A_DOWN_BAR,
  A_DOWN_COLOR,
  A_DOWN_COLOR_DARK,
  A_UP_BAR,
  A_UP_COLOR,
  A_UP_COLOR_DARK,
} from '../api';

export type ClientCardTemplateKey = 'classic' | 'blackgold' | 'wechat';

export const CLIENT_CARD_TEMPLATE_OPTIONS: Array<{ label: string; value: ClientCardTemplateKey }> = [
  { label: '研报经典白', value: 'classic' },
  { label: '私行黑金版', value: 'blackgold' },
  { label: '微信速览版', value: 'wechat' },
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
  cardBg: string;
  cardBorder: string;
  cardText: string;
  subText: string;
  mutedText: string;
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
}

export function getClientCardPalette(tpl: ClientCardTemplateKey): CardPalette {
  if (tpl === 'blackgold') {
    return {
      isDark: true,
      cardBg: '#090C12',
      cardBorder: '1px solid rgba(212,180,106,0.34)',
      cardText: '#F4F6FA',
      subText: '#CBD5E1',
      mutedText: '#8E9BAE',
      sectionTitle: '#E5C77A',
      sectionBadgeBg: 'rgba(212,180,106,0.16)',
      sectionBadgeText: '#E5C77A',
      hairline: 'rgba(212,180,106,0.18)',
      panelBg: '#111622',
      panelBorder: '1px solid rgba(212,180,106,0.20)',
      subtleBg: '#181F2E',
      upText: A_UP_COLOR_DARK,
      upPillBg: 'rgba(242,99,99,0.15)',
      upBarTrack: 'rgba(242,99,99,0.15)',
      upBarFill: A_UP_COLOR_DARK,
      downText: A_DOWN_COLOR_DARK,
      downPillBg: 'rgba(61,214,140,0.15)',
      downBarTrack: 'rgba(61,214,140,0.15)',
      downBarFill: A_DOWN_COLOR_DARK,
      highlightBoxBg: 'rgba(212,180,106,0.08)',
      highlightBoxBorder: '1px solid rgba(212,180,106,0.30)',
      highlightTitle: '#EAD296',
      highlightHint: '#CBD5E1',
      verifBg: 'rgba(56,189,248,0.08)',
      verifBorder: '1px solid rgba(56,189,248,0.24)',
      verifTitle: '#7DD3FC',
      verdictBg: '#111622',
      verdictBorder: '3px solid #D4B46A',
      verdictLabel: '#E5C77A',
      varBg: '#111622',
      varBorder: '3px solid #60A5FA',
      varLabel: '#93C5FD',
      watchBg: '#111622',
      watchBorder: '3px solid #2DD4BF',
      watchLabel: '#5EEAD4',
      pillNeutralBg: 'rgba(148,163,184,0.14)',
      pillNeutralText: '#CBD5E1',
      tagWarmBg: 'rgba(242,99,99,0.18)',
      tagWarmText: '#FCA5A5',
      tagColdBg: 'rgba(61,214,140,0.18)',
      tagColdText: '#86EFAC',
      tagKeyBg: 'rgba(212,180,106,0.22)',
      tagKeyText: '#FDE68A',
      footerBorder: '1px solid rgba(212,180,106,0.18)',
    };
  }

  if (tpl === 'wechat') {
    return {
      isDark: false,
      cardBg: '#F6F8FB',
      cardBorder: '1px solid #DDE5F0',
      cardText: '#0F172A',
      subText: '#334155',
      mutedText: '#64748B',
      sectionTitle: '#0F172A',
      sectionBadgeBg: '#E2E8F0',
      sectionBadgeText: '#1E293B',
      hairline: '#E2E8F0',
      panelBg: '#FFFFFF',
      panelBorder: '1px solid #E5EAF2',
      subtleBg: '#F1F5F9',
      upText: A_UP_COLOR,
      upPillBg: '#FFF5F5',
      upBarTrack: '#FDE8E8',
      upBarFill: A_UP_BAR,
      downText: A_DOWN_COLOR,
      downPillBg: '#F2FBF7',
      downBarTrack: '#DCFCE7',
      downBarFill: A_DOWN_BAR,
      highlightBoxBg: '#FFFBEB',
      highlightBoxBorder: '1px solid #FDE68A',
      highlightTitle: '#9A5B13',
      highlightHint: '#78350F',
      verifBg: '#EFF6FF',
      verifBorder: '1px solid #BFDBFE',
      verifTitle: '#1D4ED8',
      verdictBg: '#FFFBEB',
      verdictBorder: '3px solid #D97706',
      verdictLabel: '#9A5B13',
      varBg: '#F8FAFC',
      varBorder: '3px solid #2563EB',
      varLabel: '#1D4ED8',
      watchBg: '#F0FDF4',
      watchBorder: '3px solid #0D9488',
      watchLabel: '#0F766E',
      pillNeutralBg: '#EEF2FF',
      pillNeutralText: '#1E40AF',
      tagWarmBg: '#FEE2E2',
      tagWarmText: A_UP_COLOR,
      tagColdBg: '#DCFCE7',
      tagColdText: A_DOWN_COLOR,
      tagKeyBg: '#FEF3C7',
      tagKeyText: '#B45309',
      footerBorder: '1px solid #E2E8F0',
    };
  }

  // classic 研报经典白（Institutional Research）
  return {
    isDark: false,
    cardBg: '#FFFFFF',
    cardBorder: '1px solid #D5DCE6',
    cardText: '#0F172A',
    subText: '#334155',
    mutedText: '#64748B',
    sectionTitle: '#0F1D3A',
    sectionBadgeBg: '#0F1D3A',
    sectionBadgeText: '#FFFFFF',
    hairline: '#E2E8F0',
    panelBg: '#F8FAFC',
    panelBorder: '1px solid #E2E8F0',
    subtleBg: '#F1F5F9',
    upText: A_UP_COLOR,
    upPillBg: '#FFF5F5',
    upBarTrack: '#FDE8E8',
    upBarFill: A_UP_BAR,
    downText: A_DOWN_COLOR,
    downPillBg: '#F2FBF7',
    downBarTrack: '#DCFCE7',
    downBarFill: A_DOWN_BAR,
    highlightBoxBg: '#FDFBF7',
    highlightBoxBorder: '1px solid #E7D4AF',
    highlightTitle: '#9A5B13',
    highlightHint: '#6B4423',
    verifBg: '#F5F9FF',
    verifBorder: '1px solid #CBDFF7',
    verifTitle: '#1D4ED8',
    verdictBg: '#FDFBF7',
    verdictBorder: '3px solid #B45309',
    verdictLabel: '#92400E',
    varBg: '#F5F8FF',
    varBorder: '3px solid #1E40AF',
    varLabel: '#1E3A8A',
    watchBg: '#F4FAF8',
    watchBorder: '3px solid #0F766E',
    watchLabel: '#115E59',
    pillNeutralBg: '#E2E8F0',
    pillNeutralText: '#1E293B',
    tagWarmBg: '#FEE2E2',
    tagWarmText: A_UP_COLOR,
    tagColdBg: '#DCFCE7',
    tagColdText: A_DOWN_COLOR,
    tagKeyBg: '#FEF3C7',
    tagKeyText: '#B45309',
    footerBorder: '1px solid #E2E8F0',
  };
}
