import React from 'react';
import { fmtPct } from '../api';
import { ClientCardTemplateKey, getClientCardPalette } from './ClientCardTheme';

/**
 * 机构研报级章节标题：左侧序号徽章 + 标题 + 右侧可选摘要标签 + 细分割线
 */
export const CardSectionHeader: React.FC<{
  template: ClientCardTemplateKey;
  index?: string;
  title: string;
  rightMeta?: React.ReactNode;
}> = ({ template, index, title, rightMeta }) => {
  const pal = getClientCardPalette(template);
  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        gap: 10,
        paddingBottom: 7,
        marginBottom: 9,
        borderBottom: `1px solid ${pal.hairline}`,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
        {index && (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: pal.sectionBadgeBg,
              color: pal.sectionBadgeText,
              fontSize: 11,
              fontWeight: 800,
              letterSpacing: 0.5,
              padding: '2px 7px',
              borderRadius: 5,
              flexShrink: 0,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            {index}
          </span>
        )}
        <span
          style={{
            fontSize: 13.5,
            fontWeight: 800,
            color: pal.sectionTitle,
            letterSpacing: 0.15,
            lineHeight: 1.35,
          }}
        >
          {title}
        </span>
      </div>
      {rightMeta && (
        <div style={{ fontSize: 11.5, color: pal.mutedText, flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
          {rightMeta}
        </div>
      )}
    </div>
  );
};

/**
 * 统一三段式定调面板：核心定调 + 核心变量 + 编号路标
 */
export const CardVerdictPanel: React.FC<{
  template: ClientCardTemplateKey;
  verdictLabel?: string;
  stageVerdict?: string;
  varsLabel?: string;
  keyVariables?: string;
  watchLabel?: string;
  watchSignals?: string[];
  renderText?: (txt: string) => React.ReactNode;
}> = ({
  template,
  verdictLabel = '当前盘面定调',
  stageVerdict,
  varsLabel = '核心变量',
  keyVariables,
  watchLabel = '关键观察与应对路标',
  watchSignals = [],
  renderText,
}) => {
  const pal = getClientCardPalette(template);
  const fmt = (txt: string) => (renderText ? renderText(txt) : txt);
  const signals = (watchSignals || []).filter(Boolean);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {stageVerdict && (
        <div
          style={{
            padding: '10px 14px',
            borderRadius: 8,
            borderLeft: pal.verdictBorder,
            backgroundColor: pal.verdictBg,
            borderTop: pal.panelBorder,
            borderRight: pal.panelBorder,
            borderBottom: pal.panelBorder,
            fontSize: 13,
            lineHeight: 1.65,
          }}
        >
          <div style={{ fontSize: 11.5, fontWeight: 800, color: pal.verdictLabel, marginBottom: 3, letterSpacing: 0.3 }}>
            {verdictLabel}
          </div>
          <div style={{ color: pal.cardText, fontWeight: 600 }}>{fmt(stageVerdict)}</div>
        </div>
      )}

      {keyVariables && (
        <div
          style={{
            padding: '9px 14px',
            borderRadius: 8,
            borderLeft: pal.varBorder,
            backgroundColor: pal.varBg,
            borderTop: pal.panelBorder,
            borderRight: pal.panelBorder,
            borderBottom: pal.panelBorder,
            fontSize: 12.5,
            lineHeight: 1.6,
            color: pal.subText,
          }}
        >
          <span style={{ fontWeight: 800, color: pal.varLabel }}>{varsLabel}：</span>
          {fmt(keyVariables)}
        </div>
      )}

      {signals.length > 0 && (
        <div
          style={{
            padding: '10px 14px',
            borderRadius: 8,
            borderLeft: pal.watchBorder,
            backgroundColor: pal.watchBg,
            borderTop: pal.panelBorder,
            borderRight: pal.panelBorder,
            borderBottom: pal.panelBorder,
            fontSize: 12.5,
            lineHeight: 1.6,
          }}
        >
          <div style={{ fontWeight: 800, color: pal.watchLabel, fontSize: 12, marginBottom: 6 }}>
            {watchLabel}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {signals.map((sig, idx) => (
              <div key={idx} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, color: pal.subText }}>
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: 18,
                    height: 18,
                    borderRadius: 99,
                    backgroundColor: pal.isDark ? 'rgba(45,212,191,0.16)' : 'rgba(15,118,110,0.12)',
                    color: pal.watchLabel,
                    fontSize: 11,
                    fontWeight: 800,
                    flexShrink: 0,
                    marginTop: 2,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {idx + 1}
                </span>
                <span style={{ flex: 1 }}>{fmt(sig)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

/**
 * 对齐无错位的新闻/催化条目：弹性左徽章 + 右侧内容区
 */
export const CardNewsRow: React.FC<{
  template: ClientCardTemplateKey;
  tag: string;
  tone?: 'warm' | 'cold' | 'key' | 'neutral';
  title: React.ReactNode;
  detail?: React.ReactNode;
  hint?: React.ReactNode;
  metaLeft?: React.ReactNode;
  metaRight?: React.ReactNode;
  isLast?: boolean;
}> = ({ template, tag, tone = 'neutral', title, detail, hint, metaLeft, metaRight, isLast = false }) => {
  const pal = getClientCardPalette(template);
  const badgeBg =
    tone === 'warm'
      ? pal.tagWarmBg
      : tone === 'cold'
        ? pal.tagColdBg
        : tone === 'key'
          ? pal.tagKeyBg
          : pal.pillNeutralBg;
  const badgeColor =
    tone === 'warm'
      ? pal.tagWarmText
      : tone === 'cold'
        ? pal.tagColdText
        : tone === 'key'
          ? pal.tagKeyText
          : pal.pillNeutralText;

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: 9,
        paddingBottom: isLast ? 0 : 9,
        marginBottom: isLast ? 0 : 9,
        borderBottom: isLast ? 'none' : `1px dashed ${pal.hairline}`,
      }}
    >
      <span
        style={{
          display: 'inline-block',
          backgroundColor: badgeBg,
          color: badgeColor,
          fontWeight: 700,
          fontSize: 11,
          padding: '2px 7px',
          borderRadius: 5,
          flexShrink: 0,
          marginTop: 1,
          lineHeight: 1.35,
        }}
      >
        {tag}
      </span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 12.8, fontWeight: 700, color: pal.cardText, lineHeight: 1.5 }}>{title}</div>
        {detail && (
          <div style={{ fontSize: 11.8, color: pal.subText, marginTop: 3, lineHeight: 1.55 }}>{detail}</div>
        )}
        {hint && (
          <div
            style={{
              fontSize: 11.6,
              color: pal.isDark ? '#E5C77A' : '#9A5B13',
              marginTop: 3,
              lineHeight: 1.5,
              fontWeight: 600,
            }}
          >
            {hint}
          </div>
        )}
        {(metaLeft || metaRight) && (
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'baseline',
              rowGap: 2,
              columnGap: 12,
              fontSize: 11,
              color: pal.mutedText,
              marginTop: 4,
            }}
          >
            {metaLeft && <span style={{ flex: '1 1 auto', minWidth: 0 }}>{metaLeft}</span>}
            {metaRight && <span style={{ flexShrink: 0, whiteSpace: 'nowrap' }}>{metaRight}</span>}
          </div>
        )}
      </div>
    </div>
  );
};

/**
 * 领涨/回调行业双栏横向对比条（普涨日自动识别“涨幅靠后”且不误标绿色）
 */
export const CardSectorRankGrid: React.FC<{
  template: ClientCardTemplateKey;
  topTitle?: string;
  bottomTitle?: string;
  topItems: Array<{ name: string; pct: number | null | undefined }>;
  bottomItems: Array<{ name: string; pct: number | null | undefined }>;
}> = ({
  template,
  topTitle = '领涨前四行业板块',
  bottomTitle = '回调前四行业板块',
  topItems,
  bottomItems,
}) => {
  const pal = getClientCardPalette(template);
  const botSlice = (bottomItems || []).slice(0, 4);
  const allBotNonNeg = botSlice.length > 0 && botSlice.every((it) => (it.pct ?? 0) >= 0);
  const resolvedBotTitle =
    bottomTitle === '回调前四行业板块' && allBotNonNeg ? '涨幅靠后四行业板块' : bottomTitle;
  const botHeaderColor = allBotNonNeg ? pal.mutedText : pal.downText;

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: '1fr 1fr',
        gap: 14,
        backgroundColor: pal.panelBg,
        padding: '12px 14px',
        borderRadius: 10,
        border: pal.panelBorder,
      }}
    >
      <div>
        <div style={{ fontSize: 11.5, fontWeight: 800, color: pal.upText, marginBottom: 7 }}>{topTitle}</div>
        {(topItems || []).slice(0, 4).map((it, i) => {
          const barW = Math.min(100, Math.max(10, Math.abs(it.pct || 0) * 18));
          return (
            <div key={i} style={{ marginBottom: i < 3 ? 6 : 0, fontSize: 12.2 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ color: pal.subText, fontWeight: 500 }}>{it.name}</span>
                <b style={{ color: pal.upText, fontVariantNumeric: 'tabular-nums' }}>{fmtPct(it.pct)}</b>
              </div>
              <div style={{ height: 5, backgroundColor: pal.upBarTrack, borderRadius: 3, overflow: 'hidden', marginTop: 3 }}>
                <div style={{ width: `${barW}%`, height: '100%', backgroundColor: pal.upBarFill, borderRadius: 3 }} />
              </div>
            </div>
          );
        })}
      </div>
      <div>
        <div style={{ fontSize: 11.5, fontWeight: 800, color: botHeaderColor, marginBottom: 7 }}>{resolvedBotTitle}</div>
        {botSlice.map((it, i) => {
          const isNeg = (it.pct ?? 0) < 0;
          const barW = Math.min(100, Math.max(10, Math.abs(it.pct || 0) * 18));
          const valColor = isNeg ? pal.downText : pal.subText;
          const trackColor = isNeg ? pal.downBarTrack : pal.isDark ? 'rgba(148,163,184,0.14)' : '#E2E8F0';
          const fillColor = isNeg ? pal.downBarFill : pal.isDark ? '#64748B' : '#94A3B8';
          return (
            <div key={i} style={{ marginBottom: i < 3 ? 6 : 0, fontSize: 12.2 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ color: pal.subText, fontWeight: 500 }}>{it.name}</span>
                <b style={{ color: valColor, fontVariantNumeric: 'tabular-nums' }}>{fmtPct(it.pct)}</b>
              </div>
              <div style={{ height: 5, backgroundColor: trackColor, borderRadius: 3, overflow: 'hidden', marginTop: 3 }}>
                <div style={{ width: `${barW}%`, height: '100%', backgroundColor: fillColor, borderRadius: 3 }} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
