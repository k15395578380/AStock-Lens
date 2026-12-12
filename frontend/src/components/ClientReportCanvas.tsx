import React from 'react';
import { CardHeroStat } from '../utils/complianceGuard';
import { CardCoverSummary, CardHeroHeader, CardViewMode } from './ClientCardHero';
import { ClientCardTemplateKey, getClientCardPalette } from './ClientCardTheme';

export interface ClientReportCanvasProps {
  elementId: string;
  template: ClientCardTemplateKey;
  viewMode: CardViewMode;
  eyebrow: string;
  wechatEyebrow?: string;
  metaRight: string;
  headline: string;
  subtitle?: string;
  leadVerdict?: string;
  heroStats: CardHeroStat[];
  coverVerdictLabel?: string;
  stageVerdict?: string;
  keyVariables?: string;
  coverWatchTitle?: string;
  watchSignals?: string[];
  complianceFooter?: string;
  bodyGap?: number;
  children: React.ReactNode;
}

const DEFAULT_FOOTER =
  '只做客观数据复盘与风险观察锚点，不荐股、不喊单；以上基于公开市场数据整理，市场有风险，决策需独立。';

export const ClientReportCanvas: React.FC<ClientReportCanvasProps> = ({
  elementId,
  template,
  viewMode,
  eyebrow,
  wechatEyebrow,
  metaRight,
  headline,
  subtitle,
  leadVerdict,
  heroStats,
  coverVerdictLabel = '01 · 核心阶段定调',
  stageVerdict,
  keyVariables,
  coverWatchTitle = '02 · 关键观察路标',
  watchSignals = [],
  complianceFooter,
  bodyGap = 15,
  children,
}) => {
  const footerText = complianceFooter || DEFAULT_FOOTER;

  if (viewMode === 'cover') {
    return (
      <CardCoverSummary
        elementId={elementId}
        template={template}
        eyebrow={eyebrow}
        metaRight={metaRight}
        headline={headline}
        heroStats={heroStats}
        verdictLabel={coverVerdictLabel}
        stageVerdict={stageVerdict}
        keyVariables={keyVariables}
        watchTitle={coverWatchTitle}
        watchSignals={watchSignals}
        complianceFooter={footerText}
      />
    );
  }

  const pal = getClientCardPalette(template);
  const isWechat = template === 'wechat';
  const isEditorial = pal.isEditorial;

  const renderFooter = () => (
    <div
      style={{
        marginTop: 4,
        paddingTop: 11,
        borderTop: pal.footerBorder,
        display: 'flex',
        flexDirection: 'column',
        gap: 4,
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          fontSize: 10.8,
          color: pal.sectionTitle,
          fontWeight: 700,
          letterSpacing: 0.3,
        }}
      >
        <span style={{ fontFamily: isEditorial ? pal.serifFont : pal.sansFont }}>{eyebrow}</span>
        <span style={{ color: pal.mutedText, fontWeight: 500 }}>{metaRight}</span>
      </div>
      <div
        style={{
          fontSize: 10.6,
          color: pal.mutedText,
          lineHeight: 1.5,
        }}
      >
        {footerText}
      </div>
    </div>
  );

  if (isWechat) {
    return (
      <div
        id={elementId}
        style={{
          width: '100%',
          maxWidth: 750,
          margin: '0 auto',
          borderRadius: 14,
          padding: '18px 22px',
          border: pal.cardBorder,
          backgroundColor: pal.cardBg,
          color: pal.cardText,
          fontFamily: pal.sansFont,
          fontVariantNumeric: 'tabular-nums',
          boxShadow: '0 8px 24px rgba(15,23,42,0.05)',
          boxSizing: 'border-box',
        }}
      >
        <CardHeroHeader
          template="wechat"
          eyebrow={wechatEyebrow || `${eyebrow} · 极速一屏`}
          metaRight={metaRight}
          headline={headline}
          subtitle={subtitle}
          heroStats={heroStats}
        />

        <div style={{ display: 'flex', flexDirection: 'column', gap: bodyGap }}>
          {children}
          {renderFooter()}
        </div>
      </div>
    );
  }

  return (
    <div
      id={elementId}
      style={{
        width: '100%',
        maxWidth: 750,
        margin: '0 auto',
        borderRadius: isEditorial ? 6 : 12,
        overflow: 'hidden',
        border: pal.cardBorder,
        backgroundColor: pal.cardBg,
        color: pal.cardText,
        fontFamily: pal.sansFont,
        fontVariantNumeric: 'tabular-nums',
        boxShadow: '0 8px 26px rgba(15,23,42,0.06)',
        boxSizing: 'border-box',
      }}
    >
      <CardHeroHeader
        template={template}
        eyebrow={eyebrow}
        metaRight={metaRight}
        headline={headline}
        subtitle={subtitle}
        leadVerdict={leadVerdict}
        heroStats={heroStats}
      />

      <div
        style={{
          padding: isEditorial ? '16px 28px 20px' : '18px 26px 20px',
          display: 'flex',
          flexDirection: 'column',
          gap: bodyGap,
        }}
      >
        {children}
        {renderFooter()}
      </div>
    </div>
  );
};
