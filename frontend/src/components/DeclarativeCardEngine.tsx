import React, { useMemo, useState } from 'react';
import { Button, Segmented, Space, Tag } from 'antd';
import {
  CheckCircleOutlined,
  CopyOutlined,
  DownloadOutlined,
  PictureOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { CardHeroStat, scanComplianceWords } from '../utils/complianceGuard';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../utils/cardExport';
import { CardViewMode } from './ClientCardHero';
import {
  CLIENT_CARD_TEMPLATE_OPTIONS,
  ClientCardTemplateKey,
  getClientCardPalette,
} from './ClientCardTheme';
import { ClientReportCanvas } from './ClientReportCanvas';

export type DeclarativeBlock =
  | {
      type: 'kpi_grid';
      title?: string;
      columns?: 2 | 3 | 4;
      items: Array<{ label: string; value: string; sub?: string; tone?: 'up' | 'down' | 'neutral' }>;
    }
  | {
      type: 'bullet_list';
      title: string;
      badge?: string;
      items: Array<{ title: string; detail?: string; tag?: string }>;
      emptyText?: string;
    }
  | {
      type: 'verdict_box';
      title?: string;
      verdict?: string;
      keyVariables?: string;
      watchSignals?: string[];
    }
  | {
      type: 'metric_table';
      title: string;
      headers: string[];
      rows: Array<Array<string | number>>;
    }
  | {
      type: 'tag_strip';
      title?: string;
      tags: Array<{ text: string; tone?: 'up' | 'down' | 'neutral' }>;
    }
  | {
      type: 'callout';
      title?: string;
      content: string;
    };

export interface DeclarativeCardSpec {
  elementId: string;
  filename: string;
  cardLabel?: string;
  eyebrow: string;
  wechatEyebrow?: string;
  metaRight: string;
  headline: string;
  subtitle?: string;
  heroStats: CardHeroStat[];
  stageVerdict?: string;
  keyVariables?: string;
  watchSignals?: string[];
  complianceFooter?: string;
  wechatCopyText?: string;
  blocks: DeclarativeBlock[];
}

export interface DeclarativeCardEngineProps {
  spec: DeclarativeCardSpec;
  facts: unknown;
  defaultTemplate?: ClientCardTemplateKey;
  defaultViewMode?: CardViewMode;
  showToolbar?: boolean;
  extraToolbarActions?: React.ReactNode;
}

const VIEW_OPTIONS: Array<{ label: string; value: CardViewMode }> = [
  { label: '完整长图', value: 'full' },
  { label: '一屏封面', value: 'cover' },
];

export const DeclarativeCardEngine: React.FC<DeclarativeCardEngineProps> = ({
  spec,
  facts,
  defaultTemplate = 'classic',
  defaultViewMode = 'full',
  showToolbar = true,
  extraToolbarActions,
}) => {
  const [template, setTemplate] = useState<ClientCardTemplateKey>(defaultTemplate);
  const [viewMode, setViewMode] = useState<CardViewMode>(defaultViewMode);
  const [exporting, setExporting] = useState(false);

  const pal = useMemo(() => getClientCardPalette(template), [template]);

  const complianceHits = useMemo(() => {
    const corpus = [
      spec.headline,
      spec.subtitle || '',
      spec.stageVerdict || '',
      spec.keyVariables || '',
      ...(spec.watchSignals || []),
      spec.wechatCopyText || '',
    ].join('\n');
    return scanComplianceWords(corpus);
  }, [spec]);

  const handleExport = async (copyToClipboard: boolean) => {
    setExporting(true);
    try {
      await exportCardElementToPng({
        facts: facts,
        elementId: spec.elementId,
        filename: spec.filename,
        copyToClipboard,
        cardLabel: spec.cardLabel || '对客长图',
      });
    } finally {
      setExporting(false);
    }
  };

  const renderBlock = (block: DeclarativeBlock, idx: number) => {
    const toneColor = (tone?: 'up' | 'down' | 'neutral') =>
      tone === 'up' ? pal.upText : tone === 'down' ? pal.downText : pal.cardText;

    if (block.type === 'kpi_grid') {
      const cols = block.columns || Math.min(4, Math.max(2, block.items.length));
      return (
        <div key={idx}>
          {block.title && (
            <div style={{ fontSize: 12.5, fontWeight: 700, color: pal.sectionTitle, marginBottom: 8 }}>
              {block.title}
            </div>
          )}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
              gap: 10,
            }}
          >
            {block.items.map((it, i) => (
              <div
                key={i}
                style={{
                  background: pal.panelBg,
                  border: pal.panelBorder,
                  borderRadius: 8,
                  padding: '10px 12px',
                }}
              >
                <div style={{ fontSize: 11.5, color: pal.mutedText }}>{it.label}</div>
                <div style={{ fontSize: 17, fontWeight: 700, color: toneColor(it.tone), marginTop: 3 }}>
                  {it.value}
                </div>
                {it.sub && <div style={{ fontSize: 11, color: pal.mutedText, marginTop: 2 }}>{it.sub}</div>}
              </div>
            ))}
          </div>
        </div>
      );
    }

    if (block.type === 'bullet_list') {
      return (
        <div
          key={idx}
          style={{
            background: pal.panelBg,
            border: pal.panelBorder,
            borderRadius: 10,
            padding: '12px 14px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span style={{ fontSize: 13, fontWeight: 700, color: pal.sectionTitle }}>{block.title}</span>
            {block.badge && <span style={{ fontSize: 11, color: pal.mutedText }}>{block.badge}</span>}
          </div>
          {block.items.length === 0 ? (
            <div style={{ fontSize: 12.5, color: pal.mutedText }}>{block.emptyText || '暂无条目'}</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {block.items.map((it, i) => (
                <div key={i} style={{ fontSize: 12.8, lineHeight: 1.55, color: pal.cardText }}>
                  <span style={{ fontWeight: 600 }}>
                    {i + 1}. {it.title}
                  </span>
                  {it.tag && (
                    <span
                      style={{
                        marginLeft: 6,
                        fontSize: 10.5,
                        padding: '1px 6px',
                        borderRadius: 4,
                        background: pal.sectionBadgeBg,
                        color: pal.sectionBadgeText,
                      }}
                    >
                      {it.tag}
                    </span>
                  )}
                  {it.detail && (
                    <div style={{ fontSize: 12, color: pal.mutedText, marginTop: 2 }}>{it.detail}</div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    if (block.type === 'verdict_box') {
      return (
        <div
          key={idx}
          style={{
            background: pal.verdictBg,
            border: pal.panelBorder,
            borderLeft: pal.verdictBorder,
            borderRadius: 8,
            padding: '12px 14px',
            display: 'flex',
            flexDirection: 'column',
            gap: 6,
          }}
        >
          {block.title && (
            <div style={{ fontSize: 12.5, fontWeight: 700, color: pal.verdictLabel }}>{block.title}</div>
          )}
          {block.verdict && (
            <div style={{ fontSize: 13.2, fontWeight: 600, color: pal.cardText, lineHeight: 1.55 }}>
              {block.verdict}
            </div>
          )}
          {block.keyVariables && (
            <div style={{ fontSize: 12.3, color: pal.subText, lineHeight: 1.5 }}>
              核心变量：{block.keyVariables}
            </div>
          )}
          {block.watchSignals && block.watchSignals.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3, marginTop: 2 }}>
              {block.watchSignals.map((sig, i) => (
                <div key={i} style={{ fontSize: 12.2, color: pal.cardText, lineHeight: 1.5 }}>
                  • {sig}
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    if (block.type === 'metric_table') {
      return (
        <div key={idx}>
          <div style={{ fontSize: 12.5, fontWeight: 700, color: pal.sectionTitle, marginBottom: 6 }}>
            {block.title}
          </div>
          <table
            style={{
              width: '100%',
              borderCollapse: 'collapse',
              fontSize: 12,
              background: pal.panelBg,
              borderRadius: 8,
              overflow: 'hidden',
            }}
          >
            <thead>
              <tr style={{ borderBottom: pal.footerBorder }}>
                {block.headers.map((h, i) => (
                  <th
                    key={i}
                    style={{
                      textAlign: i === 0 ? 'left' : 'right',
                      padding: '7px 10px',
                      color: pal.mutedText,
                      fontWeight: 600,
                    }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, ri) => (
                <tr key={ri} style={{ borderBottom: ri < block.rows.length - 1 ? pal.footerBorder : 'none' }}>
                  {row.map((cell, ci) => (
                    <td
                      key={ci}
                      style={{
                        textAlign: ci === 0 ? 'left' : 'right',
                        padding: '7px 10px',
                        color: pal.cardText,
                        fontWeight: ci === 0 ? 600 : 400,
                      }}
                    >
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    if (block.type === 'tag_strip') {
      return (
        <div key={idx} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
          {block.title && (
            <span style={{ fontSize: 12, fontWeight: 700, color: pal.sectionTitle, marginRight: 4 }}>
              {block.title}
            </span>
          )}
          {block.tags.map((tg, i) => (
            <span
              key={i}
              style={{
                fontSize: 11.5,
                padding: '2px 8px',
                borderRadius: 999,
                border: pal.panelBorder,
                background: pal.panelBg,
                color: toneColor(tg.tone),
                fontWeight: 500,
              }}
            >
              {tg.text}
            </span>
          ))}
        </div>
      );
    }

    return (
      <div
        key={idx}
        style={{
          background: pal.highlightBoxBg,
          border: pal.highlightBoxBorder,
          borderRadius: 8,
          padding: '10px 12px',
          fontSize: 12.4,
          color: pal.cardText,
          lineHeight: 1.55,
        }}
      >
        {block.title && (
          <div style={{ fontWeight: 700, color: pal.highlightTitle, marginBottom: 4 }}>{block.title}</div>
        )}
        {block.content}
      </div>
    );
  };

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      {showToolbar && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
            padding: '8px 12px',
            background: '#FFFFFF',
            borderRadius: 10,
            border: '1px solid rgba(15,23,42,0.08)',
          }}
        >
          <Space wrap size={8}>
            <Segmented
              size="small"
              value={template}
              options={CLIENT_CARD_TEMPLATE_OPTIONS}
              onChange={(v) => setTemplate(v as ClientCardTemplateKey)}
            />
            <Segmented
              size="small"
              value={viewMode}
              options={VIEW_OPTIONS}
              onChange={(v) => setViewMode(v as CardViewMode)}
            />
            {complianceHits.length === 0 ? (
              <Tag icon={<CheckCircleOutlined />} color="success" bordered={false} style={{ marginInlineEnd: 0 }}>
                合规通过
              </Tag>
            ) : (
              <Tag icon={<WarningOutlined />} color="warning" bordered={false} style={{ marginInlineEnd: 0 }}>
                敏感词提示：{complianceHits.slice(0, 3).join('、')}
              </Tag>
            )}
          </Space>

          <Space wrap size={8}>
            {extraToolbarActions}
            {spec.wechatCopyText && (
              <Button
                size="small"
                icon={<CopyOutlined />}
                onClick={() => copyTextWithComplianceCheck(spec.wechatCopyText || '', spec.cardLabel || '微信话术', facts)}
              >
                复制微信文字
              </Button>
            )}
            <Button size="small" icon={<PictureOutlined />} loading={exporting} onClick={() => handleExport(true)}>
              复制高清图
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<DownloadOutlined />}
              loading={exporting}
              onClick={() => handleExport(false)}
            >
              下载 PNG
            </Button>
          </Space>
        </div>
      )}

      <ClientReportCanvas
        elementId={spec.elementId}
        template={template}
        viewMode={viewMode}
        eyebrow={spec.eyebrow}
        wechatEyebrow={spec.wechatEyebrow}
        metaRight={spec.metaRight}
        headline={spec.headline}
        subtitle={spec.subtitle}
        heroStats={spec.heroStats}
        stageVerdict={spec.stageVerdict}
        keyVariables={spec.keyVariables}
        watchSignals={spec.watchSignals}
        complianceFooter={spec.complianceFooter}
      >
        {spec.blocks.map(renderBlock)}
      </ClientReportCanvas>
    </Space>
  );
};
