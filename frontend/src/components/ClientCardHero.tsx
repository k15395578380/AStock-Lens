import React from 'react';
import { Button, Input, Segmented, Space, Tag, Typography } from 'antd';
import { CheckCircleOutlined, ExclamationCircleOutlined, UndoOutlined } from '@ant-design/icons';
import { CardHeroStat, HeadlineComplianceResult } from '../utils/complianceGuard';
import { CardPalette, ClientCardTemplateKey, getClientCardPalette } from './ClientCardTheme';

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
      { label: '标准长图', value: 'full' },
      { label: '封面速览卡', value: 'cover' },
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
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: 6,
          flexWrap: 'wrap',
          gap: 6,
        }}
      >
        <Space size={8}>
          <Text strong style={{ fontSize: 12.5, color: '#0F172A' }}>
            首屏核心观点标题（投顾人工确认）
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
            恢复默认标题
          </Button>
        )}
      </div>
      <Input
        size="small"
        value={value}
        maxLength={44}
        status={compliance.passed ? undefined : 'warning'}
        onChange={(e) => onChange(e.target.value)}
        placeholder={templateHeadline || '输入一句话核心观点或客观事实摘要（14~26字）'}
      />
      {!compliance.passed && (
        <div style={{ marginTop: 6, fontSize: 12, color: '#B45309', lineHeight: 1.45 }}>
          含投顾合规禁用词：{compliance.hits.join('、')}，请调整后再导出图片
        </div>
      )}
    </div>
  );
};

function resolveToneColor(tone: CardHeroStat['tone'], pal: CardPalette): string {
  if (tone === 'up') return pal.upText;
  if (tone === 'down') return pal.downText;
  return pal.cardText;
}

export const CardHeroHeader: React.FC<{
  template: ClientCardTemplateKey;
  eyebrow: string;
  metaRight: string;
  headline: string;
  subtitle?: string;
  leadVerdict?: string;
  heroStats: CardHeroStat[];
  compact?: boolean;
}> = ({
  template,
  eyebrow,
  metaRight,
  headline,
  subtitle,
  leadVerdict,
  heroStats,
  compact = false,
}) => {
  const pal = getClientCardPalette(template);
  const stats = (heroStats || []).slice(0, 4);

  // 1) 晨光暖白版（Editorial Warm Ivory — 双细线刊头 + 宋体大标题 + 砖红竖线定调 + 无框排版指标条）
  if (template === 'blackgold') {
    const editorialLead = leadVerdict || subtitle;
    return (
      <div
        style={{
          backgroundColor: pal.cardBg,
          padding: compact ? '16px 24px 0' : '20px 28px 0',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            borderTop: '2px solid #1C1917',
            borderBottom: '1px solid #D6D3CD',
            padding: '7px 0',
          }}
        >
          <span
            style={{
              fontFamily: pal.serifFont,
              fontSize: 12,
              fontWeight: 700,
              color: '#1C1917',
              letterSpacing: 1.6,
            }}
          >
            {eyebrow}
          </span>
          <span
            style={{
              fontSize: 11.5,
              color: pal.mutedText,
              fontWeight: 500,
              whiteSpace: 'nowrap',
            }}
          >
            {metaRight}
          </span>
        </div>

        <div style={{ padding: compact ? '14px 0 12px' : '18px 0 14px' }}>
          <div
            style={{
              fontFamily: pal.serifFont,
              fontSize: compact ? 22 : 26,
              fontWeight: 800,
              color: '#1C1917',
              lineHeight: 1.32,
              letterSpacing: -0.2,
            }}
          >
            {headline}
          </div>

          {editorialLead && (
            <div
              style={{
                marginTop: compact ? 8 : 11,
                paddingLeft: 12,
                borderLeft: `2.5px solid ${pal.accentColor}`,
                fontSize: compact ? 12.2 : 13,
                color: pal.subText,
                lineHeight: 1.6,
                fontWeight: 500,
              }}
            >
              {editorialLead}
            </div>
          )}
        </div>

        {stats.length > 0 && (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`,
              borderTop: `1px solid ${pal.hairline}`,
              borderBottom: `1px solid ${pal.hairline}`,
              padding: compact ? '9px 0' : '11px 0',
            }}
          >
            {stats.map((st, idx) => {
              const valStr = String(st.value || '');
              const valSize =
                valStr.length >= 13 ? 13 : valStr.length >= 10 ? 14.5 : compact ? 15.5 : 17;
              return (
                <div
                  key={idx}
                  style={{
                    paddingLeft: idx === 0 ? 0 : 12,
                    paddingRight: idx === stats.length - 1 ? 0 : 12,
                    borderRight: idx < stats.length - 1 ? `1px solid ${pal.hairline}` : 'none',
                    minWidth: 0,
                  }}
                >
                  <div style={{ fontSize: 11, color: pal.mutedText, fontWeight: 500 }}>
                    {st.label}
                  </div>
                  <div
                    style={{
                      fontSize: valSize,
                      fontWeight: 800,
                      color: resolveToneColor(st.tone, pal),
                      marginTop: 2,
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
                      letterSpacing: valStr.length >= 11 ? -0.3 : 0,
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

  // 2) 极速一屏版（3 秒速览快卡 — 极简亮白灰底 + 紧凑单行指标条）
  if (template === 'wechat') {
    const wechatStats = stats.slice(0, 3);
    return (
      <div
        style={{
          marginBottom: compact ? 11 : 13,
          paddingBottom: compact ? 11 : 13,
          borderBottom: `1px solid ${pal.hairline}`,
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: 9,
            gap: 8,
          }}
        >
          <span
            style={{
              backgroundColor: '#0F172A',
              color: '#FFFFFF',
              padding: '2px 9px',
              borderRadius: 99,
              fontSize: 11,
              fontWeight: 700,
              letterSpacing: 0.4,
            }}
          >
            {eyebrow}
          </span>
          <span style={{ fontSize: 11.5, color: pal.mutedText, fontWeight: 500, whiteSpace: 'nowrap' }}>
            {metaRight}
          </span>
        </div>

        <div
          style={{
            fontSize: compact ? 19.5 : 21.5,
            fontWeight: 800,
            color: pal.cardText,
            lineHeight: 1.32,
            letterSpacing: -0.3,
          }}
        >
          {headline}
        </div>
        {subtitle && !compact && (
          <div style={{ fontSize: 12, color: pal.mutedText, marginTop: 5, lineHeight: 1.5 }}>
            {subtitle}
          </div>
        )}

        {wechatStats.length > 0 && (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${wechatStats.length}, minmax(0, 1fr))`,
              marginTop: 11,
              backgroundColor: '#FFFFFF',
              border: `1px solid ${pal.hairline}`,
              borderRadius: 9,
              padding: '8px 0',
            }}
          >
            {wechatStats.map((st, idx) => {
              const valStr = String(st.value || '');
              const valSize = valStr.length >= 13 ? 13 : valStr.length >= 10 ? 14 : 15.5;
              return (
                <div
                  key={idx}
                  style={{
                    padding: '0 11px',
                    borderRight: idx < wechatStats.length - 1 ? `1px solid ${pal.hairline}` : 'none',
                    minWidth: 0,
                  }}
                >
                  <div style={{ fontSize: 10.8, color: pal.mutedText, fontWeight: 500 }}>
                    {st.label}
                  </div>
                  <div
                    style={{
                      fontSize: valSize,
                      fontWeight: 800,
                      color: resolveToneColor(st.tone, pal),
                      marginTop: 2,
                      fontVariantNumeric: 'tabular-nums',
                      whiteSpace: 'nowrap',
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

  // 3) classic 纯白现代版（GitHub 单行浅灰行情条 + 纯白留白观点大标题）
  return (
    <div style={{ backgroundColor: '#FFFFFF' }}>
      <div
        style={{
          backgroundColor: pal.subtleBg,
          borderBottom: `1px solid ${pal.hairline}`,
          padding: compact ? '8px 22px' : '9px 26px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 10,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
          <span
            style={{
              display: 'inline-block',
              width: 7,
              height: 7,
              borderRadius: 99,
              backgroundColor: pal.accentColor,
              flexShrink: 0,
            }}
          />
          <span style={{ fontSize: 11.8, fontWeight: 800, color: pal.cardText, letterSpacing: 0.2 }}>
            {eyebrow}
          </span>
          <span style={{ fontSize: 11.2, color: pal.mutedText, whiteSpace: 'nowrap' }}>
            {metaRight}
          </span>
        </div>

        {stats.length > 0 && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: 12,
              fontSize: 11.8,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            {stats.map((st, idx) => (
              <span key={idx} style={{ display: 'inline-flex', alignItems: 'baseline', gap: 4, whiteSpace: 'nowrap' }}>
                <span style={{ color: pal.mutedText, fontWeight: 500 }}>{st.label}</span>
                <b style={{ color: resolveToneColor(st.tone, pal), fontWeight: 800 }}>{st.value}</b>
              </span>
            ))}
          </div>
        )}
      </div>

      <div
        style={{
          padding: compact ? '16px 22px 13px' : '22px 26px 16px',
          borderBottom: `1px solid ${pal.hairline}`,
        }}
      >
        <div
          style={{
            fontSize: compact ? 21 : 25,
            fontWeight: 800,
            color: pal.cardText,
            lineHeight: 1.3,
            letterSpacing: -0.4,
          }}
        >
          {headline}
        </div>
        {subtitle && (
          <div
            style={{
              fontSize: 12.4,
              color: pal.mutedText,
              marginTop: 7,
              lineHeight: 1.55,
              fontWeight: 500,
            }}
          >
            {subtitle}
          </div>
        )}
      </div>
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
  const isEditorial = pal.isEditorial;
  const signals = (watchSignals || []).filter(Boolean).slice(0, 2);

  return (
    <div
      id={elementId}
      style={{
        width: '100%',
        maxWidth: 750,
        margin: '0 auto',
        borderRadius: isEditorial ? 6 : isWechat ? 14 : 12,
        overflow: 'hidden',
        border: pal.cardBorder,
        backgroundColor: pal.cardBg,
        color: pal.cardText,
        fontFamily: pal.sansFont,
        fontVariantNumeric: 'tabular-nums',
        boxShadow: '0 8px 24px rgba(15,23,42,0.06)',
        padding: isWechat ? '18px 22px' : 0,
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
          padding: isWechat ? 0 : isEditorial ? '14px 28px 18px' : '16px 26px 18px',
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
              borderRadius: isEditorial ? 4 : 8,
              padding: '12px 15px',
            }}
          >
            <div style={{ fontSize: 11.8, fontWeight: 800, color: pal.verdictLabel, marginBottom: 4 }}>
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
              borderRadius: isEditorial ? 4 : 8,
              padding: '12px 15px',
            }}
          >
            <div style={{ fontSize: 11.8, fontWeight: 800, color: pal.sectionTitle, marginBottom: 7 }}>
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
