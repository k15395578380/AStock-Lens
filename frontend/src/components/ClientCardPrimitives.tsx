import React from 'react';
import { fmtPct } from '../api';
import { ClientCardTemplateKey, getClientCardPalette } from './ClientCardTheme';

/**
 * 现代浅色章节标题：极简细分割线 + 序号点睛（无厚重色块堆叠）
 */
export const CardSectionHeader: React.FC<{
  template: ClientCardTemplateKey;
  index?: string;
  title: string;
  rightMeta?: React.ReactNode;
}> = ({ template, index, title, rightMeta }) => {
  const pal = getClientCardPalette(template);
  const isEditorial = pal.isEditorial;

  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'baseline',
        gap: 10,
        paddingBottom: 6,
        marginBottom: 10,
        borderBottom: `1px solid ${pal.hairline}`,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 7, minWidth: 0 }}>
        {index && (
          <span
            style={
              isEditorial
                ? {
                    fontFamily: pal.serifFont,
                    color: pal.accentColor,
                    fontSize: 12.5,
                    fontWeight: 800,
                    letterSpacing: 0.4,
                    flexShrink: 0,
                    fontVariantNumeric: 'tabular-nums',
                  }
                : {
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    backgroundColor: pal.accentSoftBg,
                    color: pal.accentColor,
                    fontSize: 10.8,
                    fontWeight: 800,
                    letterSpacing: 0.4,
                    padding: '1px 6px',
                    borderRadius: 4,
                    flexShrink: 0,
                    fontVariantNumeric: 'tabular-nums',
                  }
            }
          >
            {index}
          </span>
        )}
        <span
          style={{
            fontFamily: isEditorial ? pal.serifFont : pal.sansFont,
            fontSize: isEditorial ? 14.5 : 13.5,
            fontWeight: 800,
            color: pal.sectionTitle,
            letterSpacing: 0.1,
            lineHeight: 1.35,
          }}
        >
          {title}
        </span>
      </div>
      {rightMeta && (
        <div
          style={{
            fontSize: 11.5,
            color: pal.mutedText,
            flexShrink: 0,
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          {rightMeta}
        </div>
      )}
    </div>
  );
};

/**
 * 零轴蝴蝶红绿反差图（纯 CSS，零图表库开销）
 * 左翼绿色（承压板块，普涨日自动切中性灰）、中轴 0.0%、右翼红色（领涨主线）
 */
export interface ButterflyRankItem {
  name: string;
  pct: number | null | undefined;
  persistence_tag?: string;
  zt_count?: number;
  dt_count?: number;
  zb_count?: number;
  leader?: string;
}

function compactPersistenceTag(tag?: string): string {
  const s = String(tag || '').trim();
  if (!s || s === '--') return '';
  return s.replace(/\([^)]*\)/g, '').trim();
}

export const CardButterflyRank: React.FC<{
  template: ClientCardTemplateKey;
  topItems: ButterflyRankItem[];
  bottomItems: ButterflyRankItem[];
  maxRows?: number;
}> = ({ template, topItems, bottomItems, maxRows = 4 }) => {
  const pal = getClientCardPalette(template);
  const tops = (topItems || []).slice(0, maxRows);
  const bots = (bottomItems || []).slice(0, maxRows);
  const rowCount = Math.max(tops.length, bots.length);
  if (rowCount === 0) return null;

  const allBotNonNeg = bots.length > 0 && bots.every((it) => (it.pct ?? 0) >= 0);
  const maxAbs = Math.max(
    1.5,
    ...tops.map((it) => Math.abs(it.pct ?? 0)),
    ...bots.map((it) => Math.abs(it.pct ?? 0)),
  );

  const buildMetaCaption = (it: ButterflyRankItem | undefined, isRight: boolean): string => {
    if (!it) return '';
    const parts: string[] = [];
    const pTag = compactPersistenceTag(it.persistence_tag);
    if (pTag) parts.push(pTag);
    if (isRight && (it.zt_count ?? 0) > 0) parts.push(`${it.zt_count}涨停`);
    if (!isRight && (it.dt_count ?? 0) > 0) parts.push(`${it.dt_count}跌停`);
    if (!isRight && (it.zb_count ?? 0) > 0 && (it.dt_count ?? 0) === 0) parts.push(`${it.zb_count}炸板`);
    if (it.leader) parts.push(it.leader);
    return parts.slice(0, 3).join(' · ');
  };

  return (
    <div style={{ padding: '4px 0' }}>
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: '1fr 44px 1fr',
          alignItems: 'center',
          fontSize: 11.2,
          fontWeight: 700,
          marginBottom: 8,
        }}
      >
        <span style={{ color: allBotNonNeg ? pal.mutedText : pal.downText }}>
          {allBotNonNeg ? '涨幅靠后板块' : '承压退潮板块'}
        </span>
        <span style={{ textAlign: 'center', color: pal.mutedText, fontSize: 10.5, fontWeight: 600 }}>
          0.0%
        </span>
        <span style={{ textAlign: 'right', color: pal.upText }}>领涨主线风向标</span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 9 }}>
        {Array.from({ length: rowCount }).map((_, idx) => {
          const left = bots[idx];
          const right = tops[idx];
          const leftIsNeg = (left?.pct ?? 0) < 0;
          const leftWidth = left
            ? Math.min(100, Math.max(12, (Math.abs(left.pct ?? 0) / maxAbs) * 100))
            : 0;
          const rightWidth = right
            ? Math.min(100, Math.max(12, (Math.abs(right.pct ?? 0) / maxAbs) * 100))
            : 0;
          const leftMeta = buildMetaCaption(left, false);
          const rightMeta = buildMetaCaption(right, true);
          const hasMeta = Boolean(leftMeta || rightMeta);

          return (
            <div key={idx} style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'minmax(0,1fr) 1px minmax(0,1fr)',
                  alignItems: 'center',
                  gap: 0,
                }}
              >
                {/* 左翼：承压板块（条向右贴近零轴） */}
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'minmax(0, 70px) 47px minmax(8px, 1fr)',
                    alignItems: 'center',
                    gap: 6,
                    paddingRight: 10,
                  }}
                >
                  <span
                    style={{
                      fontSize: 12.4,
                      fontWeight: 600,
                      color: pal.cardText,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {left?.name || ''}
                  </span>
                  <span
                    style={{
                      fontSize: 12.2,
                      fontWeight: 800,
                      textAlign: 'right',
                      color: left ? (leftIsNeg ? pal.downText : pal.mutedText) : 'transparent',
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {left ? fmtPct(left.pct) : ''}
                  </span>
                  <div
                    style={{
                      height: 9,
                      backgroundColor: left ? (leftIsNeg ? pal.downBarTrack : pal.subtleBg) : 'transparent',
                      borderRadius: '4px 0 0 4px',
                      display: 'flex',
                      justifyContent: 'flex-end',
                      overflow: 'hidden',
                    }}
                  >
                    {left && (
                      <div
                        style={{
                          width: `${leftWidth}%`,
                          height: '100%',
                          backgroundColor: leftIsNeg ? pal.downBarFill : '#94A3B8',
                          borderRadius: '4px 0 0 4px',
                        }}
                      />
                    )}
                  </div>
                </div>

                {/* 零轴细线 */}
                <div style={{ width: 1, height: 22, backgroundColor: '#CBD5E1' }} />

                {/* 右翼：领涨主线（条从零轴向右延展） */}
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'minmax(8px, 1fr) 47px minmax(0, 70px)',
                    alignItems: 'center',
                    gap: 6,
                    paddingLeft: 10,
                  }}
                >
                  <div
                    style={{
                      height: 9,
                      backgroundColor: right ? pal.upBarTrack : 'transparent',
                      borderRadius: '0 4px 4px 0',
                      overflow: 'hidden',
                    }}
                  >
                    {right && (
                      <div
                        style={{
                          width: `${rightWidth}%`,
                          height: '100%',
                          backgroundColor: pal.upBarFill,
                          borderRadius: '0 4px 4px 0',
                        }}
                      />
                    )}
                  </div>
                  <span
                    style={{
                      fontSize: 12.2,
                      fontWeight: 800,
                      textAlign: 'left',
                      color: right ? pal.upText : 'transparent',
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {right ? fmtPct(right.pct) : ''}
                  </span>
                  <span
                    style={{
                      fontSize: 12.4,
                      fontWeight: 600,
                      color: pal.cardText,
                      textAlign: 'right',
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {right?.name || ''}
                  </span>
                </div>
              </div>

              {hasMeta && (
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'minmax(0,1fr) 1px minmax(0,1fr)',
                    fontSize: 10.4,
                    color: pal.mutedText,
                    lineHeight: 1.35,
                  }}
                >
                  <div
                    style={{
                      paddingRight: 10,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {leftMeta}
                  </div>
                  <div style={{ width: 1, backgroundColor: 'transparent' }} />
                  <div
                    style={{
                      paddingLeft: 10,
                      textAlign: 'right',
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {rightMeta}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

/**
 * Telegram 风格三步横向因果链（触发源 → 盘面传导 → 资金切换）
 */
export interface CausalStep {
  label: string;
  title: string;
  detail?: string;
  tone?: 'cold' | 'neutral' | 'warm';
}

export const CardCausalChain: React.FC<{
  template: ClientCardTemplateKey;
  steps: CausalStep[];
}> = ({ template, steps }) => {
  const pal = getClientCardPalette(template);
  const validSteps = (steps || []).filter((s) => s.title).slice(0, 3);
  if (validSteps.length === 0) return null;

  const toneColor = (tone?: CausalStep['tone']) => {
    if (tone === 'warm') return pal.upText;
    if (tone === 'cold') return pal.downText;
    return pal.accentColor;
  };

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns:
          validSteps.length === 3
            ? '1fr 18px 1fr 18px 1fr'
            : validSteps.length === 2
              ? '1fr 18px 1fr'
              : '1fr',
        alignItems: 'stretch',
        gap: 6,
      }}
    >
      {validSteps.map((step, idx) => (
        <React.Fragment key={idx}>
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: pal.isEditorial ? 4 : 8,
              padding: '10px 12px',
              display: 'flex',
              flexDirection: 'column',
              gap: 4,
              minWidth: 0,
            }}
          >
            <div
              style={{
                fontSize: 10.8,
                fontWeight: 800,
                color: toneColor(step.tone),
                letterSpacing: 0.3,
              }}
            >
              {step.label}
            </div>
            <div
              style={{
                fontSize: 12.4,
                fontWeight: 700,
                color: pal.cardText,
                lineHeight: 1.45,
              }}
            >
              {step.title}
            </div>
            {step.detail && (
              <div style={{ fontSize: 11.4, color: pal.mutedText, lineHeight: 1.45 }}>
                {step.detail}
              </div>
            )}
          </div>
          {idx < validSteps.length - 1 && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: '#94A3B8',
                fontSize: 14,
                fontWeight: 700,
              }}
            >
              →
            </div>
          )}
        </React.Fragment>
      ))}
    </div>
  );
};

/**
 * 次日硬防线 / 观察路标（纯白现代冰蓝左杠 vs 晨光暖白大号砖红序号）
 */
export const CardDefenseLines: React.FC<{
  template: ClientCardTemplateKey;
  title?: string;
  items: string[];
  variant?: 'modern' | 'editorial';
  renderText?: (txt: string) => React.ReactNode;
}> = ({ template, title = '次日硬防线与观察路标', items, variant, renderText }) => {
  const pal = getClientCardPalette(template);
  const lines = (items || []).filter(Boolean).slice(0, 3);
  if (lines.length === 0) return null;

  const isEditorial = variant ? variant === 'editorial' : pal.isEditorial;
  const fmt = (txt: string) => (renderText ? renderText(txt) : txt);

  if (isEditorial) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {title && (
          <div
            style={{
              fontFamily: pal.serifFont,
              fontSize: 13.5,
              fontWeight: 800,
              color: pal.sectionTitle,
              paddingBottom: 6,
              borderBottom: `1px solid ${pal.hairline}`,
            }}
          >
            {title}
          </div>
        )}
        {lines.map((line, idx) => (
          <div
            key={idx}
            style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: 10,
              paddingBottom: idx < lines.length - 1 ? 10 : 0,
              borderBottom: idx < lines.length - 1 ? `1px solid ${pal.hairline}` : 'none',
            }}
          >
            <span
              style={{
                fontFamily: pal.serifFont,
                fontSize: 18,
                fontWeight: 800,
                color: pal.accentColor,
                lineHeight: 1.15,
                flexShrink: 0,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {String(idx + 1).padStart(2, '0')}
            </span>
            <span style={{ fontSize: 12.6, color: pal.cardText, lineHeight: 1.6, fontWeight: 500 }}>
              {fmt(line)}
            </span>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div
      style={{
        backgroundColor: pal.accentSoftBg,
        borderLeft: `3px solid ${pal.accentColor}`,
        borderRadius: '0 8px 8px 0',
        padding: '12px 15px',
      }}
    >
      {title && (
        <div
          style={{
            fontSize: 12,
            fontWeight: 800,
            color: pal.accentColor,
            marginBottom: 8,
            letterSpacing: 0.2,
          }}
        >
          {title}
        </div>
      )}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
        {lines.map((line, idx) => (
          <div
            key={idx}
            style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: 9,
              fontSize: 12.6,
              color: pal.cardText,
              lineHeight: 1.58,
            }}
          >
            <span
              style={{
                fontSize: 11.2,
                fontWeight: 800,
                color: pal.accentColor,
                flexShrink: 0,
                marginTop: 2,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {String(idx + 1).padStart(2, '0')}
            </span>
            <span style={{ flex: 1 }}>{fmt(line)}</span>
          </div>
        ))}
      </div>
    </div>
  );
};

/**
 * 统一三段式定调面板：核心定调 + 核心变量 + 编号路标（全浅色扁平化升级）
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
    <div style={{ display: 'flex', flexDirection: 'column', gap: 9 }}>
      {stageVerdict && (
        <div
          style={{
            padding: '11px 15px',
            borderRadius: pal.isEditorial ? '0 4px 4px 0' : '0 8px 8px 0',
            borderLeft: pal.verdictBorder,
            backgroundColor: pal.verdictBg,
            fontSize: 13,
            lineHeight: 1.65,
          }}
        >
          <div
            style={{
              fontSize: 11.5,
              fontWeight: 800,
              color: pal.verdictLabel,
              marginBottom: 3,
              letterSpacing: 0.25,
            }}
          >
            {verdictLabel}
          </div>
          <div style={{ color: pal.cardText, fontWeight: 600 }}>{fmt(stageVerdict)}</div>
        </div>
      )}

      {keyVariables && (
        <div
          style={{
            padding: '9px 15px',
            borderRadius: pal.isEditorial ? '0 4px 4px 0' : '0 8px 8px 0',
            borderLeft: pal.varBorder,
            backgroundColor: pal.varBg,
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
        <CardDefenseLines
          template={template}
          title={watchLabel}
          items={signals}
          renderText={renderText}
        />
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
}> = ({
  template,
  tag,
  tone = 'neutral',
  title,
  detail,
  hint,
  metaLeft,
  metaRight,
  isLast = false,
}) => {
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
        borderBottom: isLast ? 'none' : `1px solid ${pal.hairline}`,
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
          borderRadius: 4,
          flexShrink: 0,
          marginTop: 1,
          lineHeight: 1.35,
        }}
      >
        {tag}
      </span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 12.8, fontWeight: 700, color: pal.cardText, lineHeight: 1.5 }}>
          {title}
        </div>
        {detail && (
          <div style={{ fontSize: 11.8, color: pal.subText, marginTop: 3, lineHeight: 1.55 }}>
            {detail}
          </div>
        )}
        {hint && (
          <div
            style={{
              fontSize: 11.6,
              color: pal.subText,
              marginTop: 3,
              lineHeight: 1.5,
              fontWeight: 500,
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
        gap: 16,
        backgroundColor: pal.panelBg,
        padding: '12px 14px',
        borderRadius: pal.isEditorial ? 4 : 9,
        border: pal.panelBorder,
      }}
    >
      <div>
        <div style={{ fontSize: 11.5, fontWeight: 800, color: pal.upText, marginBottom: 7 }}>
          {topTitle}
        </div>
        {(topItems || []).slice(0, 4).map((it, i) => {
          const barW = Math.min(100, Math.max(10, Math.abs(it.pct || 0) * 18));
          return (
            <div key={i} style={{ marginBottom: i < 3 ? 6 : 0, fontSize: 12.2 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ color: pal.subText, fontWeight: 500 }}>{it.name}</span>
                <b style={{ color: pal.upText, fontVariantNumeric: 'tabular-nums' }}>
                  {fmtPct(it.pct)}
                </b>
              </div>
              <div
                style={{
                  height: 5,
                  backgroundColor: pal.upBarTrack,
                  borderRadius: 3,
                  overflow: 'hidden',
                  marginTop: 3,
                }}
              >
                <div
                  style={{
                    width: `${barW}%`,
                    height: '100%',
                    backgroundColor: pal.upBarFill,
                    borderRadius: 3,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
      <div>
        <div style={{ fontSize: 11.5, fontWeight: 800, color: botHeaderColor, marginBottom: 7 }}>
          {resolvedBotTitle}
        </div>
        {botSlice.map((it, i) => {
          const isNeg = (it.pct ?? 0) < 0;
          const barW = Math.min(100, Math.max(10, Math.abs(it.pct || 0) * 18));
          const valColor = isNeg ? pal.downText : pal.subText;
          const trackColor = isNeg ? pal.downBarTrack : '#E5E7EB';
          const fillColor = isNeg ? pal.downBarFill : '#94A3B8';
          return (
            <div key={i} style={{ marginBottom: i < 3 ? 6 : 0, fontSize: 12.2 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ color: pal.subText, fontWeight: 500 }}>{it.name}</span>
                <b style={{ color: valColor, fontVariantNumeric: 'tabular-nums' }}>
                  {fmtPct(it.pct)}
                </b>
              </div>
              <div
                style={{
                  height: 5,
                  backgroundColor: trackColor,
                  borderRadius: 3,
                  overflow: 'hidden',
                  marginTop: 3,
                }}
              >
                <div
                  style={{
                    width: `${barW}%`,
                    height: '100%',
                    backgroundColor: fillColor,
                    borderRadius: 3,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
