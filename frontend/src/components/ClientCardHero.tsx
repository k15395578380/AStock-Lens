import React from 'react';
import { Button, Input, Segmented, Space, Tag, Typography } from 'antd';
import { CheckCircleOutlined, ExclamationCircleOutlined, UndoOutlined } from '@ant-design/icons';
import { A_DOWN_COLOR, A_DOWN_COLOR_DARK, A_UP_COLOR, A_UP_COLOR_DARK } from '../api';
import { CardHeroStat, HeadlineComplianceResult } from '../utils/complianceGuard';
import { ClientCardTemplateKey, getClientCardPalette } from './ClientCardTheme';

const { Text } = Typography;

export type CardViewMode = 'full' | 'cover';

export const CardViewModeSegmented: React.FC<{
  value: CardViewMode;
  onChange: (val: CardViewMode) => void;
}> = ({ value, onChange }) => (
  <Segmented
    size="small"
    value={value}
    onChange={(v) => onChange(v as CardViewMode)}
    options={[
      { label: '完整长图', value: 'full' },
      { label: '封面速览卡 (≤750px)', value: 'cover' },
    ]}
  />
);

export const CardHeadlineEditorBar: React.FC<{
  value: string;
  templateHeadline: string;
  onChange: (val: string) => void;
  compliance: HeadlineComplianceResult;
}> = ({ value, templateHeadline, onChange, compliance }) => {
  const isCustom = value.trim() !== templateHeadline.trim();
  return (
    <div
      style={{
        backgroundColor: '#F8FAFC',
        border: compliance.passed ? '1px solid #E2E8F0' : '1px solid #F59E0B',
        borderRadius: 8,
        padding: '10px 12px',
        marginBottom: 12,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, flexWrap: 'wrap', gap: 6 }}>
        <Space size={8}>
          <Text strong style={{ fontSize: 12.5, color: '#0F172A' }}>
            首屏主标题（投顾人工确认）
          </Text>
          {compliance.passed ? (
            <Tag color="success" icon={<CheckCircleOutlined />} style={{ margin: 0, fontSize: 11 }}>
              合规校验通过
            </Tag>
          ) : (
            <Tag color="warning" icon={<ExclamationCircleOutlined />} style={{ margin: 0, fontSize: 11 }}>
              触发合规拦截
            </Tag>
          )}
        </Space>
        {isCustom && templateHeadline && (
          <Button
            size="small"
            type="link"
            icon={<UndoOutlined />}
            style={{ padding: 0, height: 'auto', fontSize: 12 }}
            onClick={() => onChange(templateHeadline)}
          >
            恢复模板标题
          </Button>
        )}
      </div>
      <Input
        size="small"
        value={value}
        maxLength={42}
        status={compliance.passed ? undefined : 'warning'}
        onChange={(e) => onChange(e.target.value)}
        placeholder={templateHeadline || '输入客观事实摘要标题（14~26字）'}
      />
      {!compliance.passed && (
        <div style={{ marginTop: 6, fontSize: 12, color: '#B45309', lineHeight: 1.45 }}>
          含投顾合规禁用词：{compliance.hits.join('、')}，请调整后再导出图片
        </div>
      )}
    </div>
  );
};

function resolveToneColor(tone: CardHeroStat['tone'], isDarkSurface: boolean): string {
  if (tone === 'up') return isDarkSurface ? A_UP_COLOR_DARK : A_UP_COLOR;
  if (tone === 'down') return isDarkSurface ? A_DOWN_COLOR_DARK : A_DOWN_COLOR;
  return isDarkSurface ? '#F8FAFC' : '#0F172A';
}

function resolveToneAccent(tone: CardHeroStat['tone'], isDarkSurface: boolean): string {
  if (tone === 'up') return isDarkSurface ? A_UP_COLOR_DARK : A_UP_COLOR;
  if (tone === 'down') return isDarkSurface ? A_DOWN_COLOR_DARK : A_DOWN_COLOR;
  return isDarkSurface ? 'rgba(212,180,106,0.55)' : '#94A3B8';
}

export const CardHeroHeader: React.FC<{
  template: ClientCardTemplateKey;
  eyebrow: string;
  metaRight: string;
  headline: string;
  subtitle?: string;
  heroStats: CardHeroStat[];
  compact?: boolean;
}> = ({ template, eyebrow, metaRight, headline, subtitle, heroStats, compact = false }) => {
  const stats = (heroStats || []).slice(0, 3);

  if (template === 'blackgold') {
    return (
      <div
        style={{
          padding: compact ? '18px 22px 14px' : '22px 24px 18px',
          borderBottom: '1px solid rgba(212,180,106,0.28)',
          background: 'linear-gradient(155deg, #0D111A 0%, #141B29 65%, #0B0F17 100%)',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 10,
            paddingBottom: 9,
            borderBottom: '1px solid rgba(212,180,106,0.18)',
          }}
        >
          <span
            style={{
              color: '#E5C77A',
              fontSize: 11,
              letterSpacing: 1.4,
              fontWeight: 700,
              textTransform: 'uppercase',
            }}
          >
            {eyebrow}
          </span>
          <span
            style={{
              color: '#CBD5E1',
              fontSize: 11.5,
              backgroundColor: 'rgba(212,180,106,0.10)',
              border: '1px solid rgba(212,180,106,0.22)',
              padding: '2px 8px',
              borderRadius: 99,
            }}
          >
            {metaRight}
          </span>
        </div>

        <div
          style={{
            fontSize: compact ? 20 : 22,
            fontWeight: 800,
            color: '#FBF6E8',
            lineHeight: 1.34,
            letterSpacing: -0.2,
            marginTop: 11,
          }}
        >
          {headline}
        </div>
        {subtitle && !compact && (
          <div style={{ fontSize: 12, color: '#94A3B8', marginTop: 5, letterSpacing: 0.2 }}>{subtitle}</div>
        )}

        {stats.length > 0 && (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`,
              gap: 10,
              marginTop: compact ? 12 : 14,
            }}
          >
            {stats.map((st, idx) => {
              const valStr = String(st.value || '');
              const valFontSize = valStr.length >= 13 ? (compact ? 13 : 14) : valStr.length >= 10 ? (compact ? 14 : 15) : compact ? 15 : 16.5;
              return (
                <div
                  key={idx}
                  style={{
                    backgroundColor: 'rgba(17,22,34,0.92)',
                    border: '1px solid rgba(212,180,106,0.22)',
                    borderTop: `2px solid ${resolveToneAccent(st.tone, true)}`,
                    borderRadius: 8,
                    padding: compact ? '8px 10px' : '9px 11px',
                    minWidth: 0,
                  }}
                >
                  <div style={{ fontSize: 11, color: '#94A3B8', fontWeight: 500 }}>{st.label}</div>
                  <div
                    style={{
                      fontSize: valFontSize,
                      fontWeight: 800,
                      color: resolveToneColor(st.tone, true),
                      marginTop: 3,
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
                      letterSpacing: valStr.length >= 12 ? -0.3 : 0,
                    }}
                  >
                    {st.value}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  if (template === 'wechat') {
    return (
      <div
        style={{
          marginBottom: compact ? 12 : 14,
          paddingBottom: compact ? 12 : 14,
          borderBottom: '1px solid #E2E8F0',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 9, gap: 8 }}>
          <span
            style={{
              backgroundColor: '#0F172A',
              color: '#F8FAFC',
              padding: '3px 10px',
              borderRadius: 99,
              fontSize: 11,
              fontWeight: 700,
              letterSpacing: 0.4,
            }}
          >
            {eyebrow}
          </span>
          <span style={{ fontSize: 11.5, color: '#64748B', fontWeight: 500, whiteSpace: 'nowrap' }}>{metaRight}</span>
        </div>
        <div
          style={{
            fontSize: compact ? 19.5 : 21.5,
            fontWeight: 800,
            color: '#0F172A',
            lineHeight: 1.35,
            letterSpacing: -0.2,
          }}
        >
          {headline}
        </div>
        {stats.length > 0 && (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`,
              gap: 10,
              marginTop: 12,
            }}
          >
            {stats.map((st, idx) => {
              const valStr = String(st.value || '');
              const valFontSize = valStr.length >= 13 ? 13.5 : valStr.length >= 10 ? 14.5 : 15.5;
              return (
                <div
                  key={idx}
                  style={{
                    backgroundColor: '#FFFFFF',
                    border: '1px solid #E2E8F0',
                    borderTop: `2.5px solid ${resolveToneAccent(st.tone, false)}`,
                    borderRadius: 9,
                    padding: '8px 10px',
                    boxShadow: '0 1px 3px rgba(15,23,42,0.04)',
                    minWidth: 0,
                  }}
                >
                  <div style={{ fontSize: 11, color: '#64748B', fontWeight: 500 }}>{st.label}</div>
                  <div
                    style={{
                      fontSize: valFontSize,
                      fontWeight: 800,
                      color: resolveToneColor(st.tone, false),
                      marginTop: 3,
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
                      letterSpacing: valStr.length >= 12 ? -0.3 : 0,
                    }}
                  >
                    {st.value}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  // classic 研报经典白（Institutional Navy-Slate Masthead）
  return (
    <div
      style={{
        background: 'linear-gradient(135deg, #0B132B 0%, #162A5A 60%, #1E3A8A 100%)',
        color: '#FFFFFF',
        padding: compact ? '18px 22px 15px' : '22px 24px 18px',
        borderBottom: '2px solid #D4B46A',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 10,
          paddingBottom: 9,
          borderBottom: '1px solid rgba(255,255,255,0.14)',
        }}
      >
        <span style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: 1.2, color: '#E2E8F0' }}>
          {eyebrow}
        </span>
        <span
          style={{
            fontSize: 11.5,
            color: '#F1F5F9',
            backgroundColor: 'rgba(255,255,255,0.10)',
            border: '1px solid rgba(255,255,255,0.16)',
            padding: '2px 8px',
            borderRadius: 99,
            whiteSpace: 'nowrap',
          }}
        >
          {metaRight}
        </span>
      </div>

      <div
        style={{
          fontSize: compact ? 20 : 22,
          fontWeight: 800,
          color: '#FFFFFF',
          lineHeight: 1.34,
          letterSpacing: -0.2,
          marginTop: 11,
        }}
      >
        {headline}
      </div>
      {subtitle && !compact && (
        <div style={{ fontSize: 12, color: 'rgba(226,232,240,0.82)', marginTop: 5, letterSpacing: 0.2 }}>
          {subtitle}
        </div>
      )}

      {stats.length > 0 && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`,
            gap: 10,
            marginTop: compact ? 12 : 14,
          }}
        >
          {stats.map((st, idx) => {
            const valStr = String(st.value || '');
            const valFontSize = valStr.length >= 13 ? (compact ? 13 : 14) : valStr.length >= 10 ? (compact ? 14 : 15) : compact ? 15 : 16.5;
            return (
              <div
                key={idx}
                style={{
                  backgroundColor: 'rgba(255,255,255,0.09)',
                  border: '1px solid rgba(255,255,255,0.16)',
                  borderTop: `2px solid ${resolveToneAccent(st.tone, true)}`,
                  borderRadius: 8,
                  padding: compact ? '8px 10px' : '9px 11px',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: 11, color: 'rgba(226,232,240,0.82)', fontWeight: 500 }}>{st.label}</div>
                <div
                  style={{
                    fontSize: valFontSize,
                    fontWeight: 800,
                    color: resolveToneColor(st.tone, true),
                    marginTop: 3,
                    fontVariantNumeric: 'tabular-nums',
                    whiteSpace: 'nowrap',
                    letterSpacing: valStr.length >= 12 ? -0.3 : 0,
                  }}
                >
                  {st.value}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export const CardCoverSummary: React.FC<{
  elementId: string;
  template: ClientCardTemplateKey;
  eyebrow: string;
  metaRight: string;
  headline: string;
  heroStats: CardHeroStat[];
  verdictLabel?: string;
  stageVerdict?: string;
  keyVariables?: string;
  watchTitle?: string;
  watchSignals?: string[];
  complianceFooter?: string;
}> = ({
  elementId,
  template,
  eyebrow,
  metaRight,
  headline,
  heroStats,
  verdictLabel = '01 · 核心阶段定调',
  stageVerdict,
  keyVariables,
  watchTitle = '02 · 关键观察路标',
  watchSignals = [],
  complianceFooter,
}) => {
  const pal = getClientCardPalette(template);
  const isWechat = template === 'wechat';
  const signals = (watchSignals || []).filter(Boolean).slice(0, 2);

  return (
    <div
      id={elementId}
      style={{
        width: '100%',
        maxWidth: 750,
        margin: '0 auto',
        borderRadius: isWechat ? 14 : 12,
        overflow: 'hidden',
        border: pal.cardBorder,
        backgroundColor: pal.cardBg,
        color: pal.cardText,
        fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
        fontVariantNumeric: 'tabular-nums',
        boxShadow: '0 10px 28px rgba(15,23,42,0.08)',
        padding: isWechat ? '20px 22px' : 0,
        boxSizing: 'border-box',
      }}
    >
      <CardHeroHeader
        template={template}
        eyebrow={eyebrow}
        metaRight={metaRight}
        headline={headline}
        heroStats={heroStats}
        compact
      />

      <div
        style={{
          padding: isWechat ? 0 : '16px 24px 18px',
          display: 'flex',
          flexDirection: 'column',
          gap: 12,
        }}
      >
        {(stageVerdict || keyVariables) && (
          <div
            style={{
              backgroundColor: pal.verdictBg,
              borderLeft: pal.verdictBorder,
              borderTop: pal.panelBorder,
              borderRight: pal.panelBorder,
              borderBottom: pal.panelBorder,
              borderRadius: 9,
              padding: '12px 15px',
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 800, color: pal.verdictLabel, marginBottom: 4 }}>
              {verdictLabel}
            </div>
            {stageVerdict && (
              <div
                style={{
                  fontSize: 13.5,
                  fontWeight: 600,
                  color: pal.cardText,
                  lineHeight: 1.6,
                }}
              >
                {stageVerdict}
              </div>
            )}
            {keyVariables && (
              <div
                style={{
                  marginTop: 8,
                  paddingTop: 8,
                  borderTop: `1px dashed ${pal.hairline}`,
                  fontSize: 12.2,
                  color: pal.subText,
                  lineHeight: 1.55,
                }}
              >
                <b style={{ color: pal.varLabel }}>核心变量：</b>
                {keyVariables}
              </div>
            )}
          </div>
        )}

        {signals.length > 0 && (
          <div
            style={{
              backgroundColor: pal.panelBg,
              border: pal.panelBorder,
              borderRadius: 9,
              padding: '12px 15px',
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 800, color: pal.sectionTitle, marginBottom: 7 }}>
              {watchTitle}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {signals.map((sig, i) => (
                <div
                  key={i}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 8,
                    fontSize: 12.5,
                    color: pal.subText,
                    lineHeight: 1.55,
                  }}
                >
                  <span
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      width: 18,
                      height: 18,
                      borderRadius: 99,
                      backgroundColor: pal.sectionBadgeBg,
                      color: pal.sectionBadgeText,
                      fontSize: 10.5,
                      fontWeight: 800,
                      flexShrink: 0,
                      marginTop: 2,
                    }}
                  >
                    {i + 1}
                  </span>
                  <span style={{ flex: 1 }}>{sig}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div
          style={{
            paddingTop: 10,
            borderTop: pal.footerBorder,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            fontSize: 10.5,
            color: pal.mutedText,
            lineHeight: 1.45,
          }}
        >
          <span>{complianceFooter || '风险提示：以上客观市场数据与信息整理仅供交流参考，不构成任何证券投资建议。'}</span>
        </div>
      </div>
    </div>
  );
};
