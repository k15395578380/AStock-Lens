import React, { useEffect, useState } from 'react';
import { Button, Card, Col, Radio, Row, Segmented, Select, Space, Spin, Tag, Typography, message } from 'antd';
import { ReloadOutlined, SettingOutlined } from '@ant-design/icons';
import { apiFetch, fmtPct, getCachedApi } from '../api';
import { useAccessMode } from '../utils/accessMode';
import { copyTextWithComplianceCheck, exportCardElementToPng } from '../utils/cardExport';
import { SectorBasketEditorModal } from './sector/SectorBasketEditorModal';
import { SectorChartsAndFundamentals } from './sector/SectorChartsAndFundamentals';
import { CardTemplateKey, SectorClientCard } from './sector/SectorClientCard';

const { Title, Text } = Typography;

const QUICK_INDUSTRIES = ['食品饮料', '白酒', '饮料制造', '半导体', '银行', '通信设备', '消费电子', '电力'];

export const SectorLensPage: React.FC = () => {
  const { isClientView } = useAccessMode();
  const [mode, setMode] = useState<'pk' | 'industry'>('pk');
  const [groupId, setGroupId] = useState<string>('tech_chains');
  const [industryName, setIndustryName] = useState<string>('食品饮料');
  const [period, setPeriod] = useState<string>('60d');

  const [loading, setLoading] = useState<boolean>(true);
  const [data, setData] = useState<any>(null);
  const [presetGroups, setPresetGroups] = useState<any[]>([]);
  const [catalog, setCatalog] = useState<any>({ l1: [], l2: [] });

  const [template, setTemplate] = useState<CardTemplateKey>('classic');
  const [cardTitle, setCardTitle] = useState<string>('行业与主题深度透视');
  const [authorTag, setAuthorTag] = useState<string>('投研服务专席');
  const [savingCfg, setSavingCfg] = useState<boolean>(false);

  const [stageVerdict, setStageVerdict] = useState<string>('');
  const [keyVariables, setKeyVariables] = useState<string>('');
  const [watchSignals, setWatchSignals] = useState<string[]>([]);
  const [wechatText, setWechatText] = useState<string>('');
  const [customFocus, setCustomFocus] = useState<string>('');
  const [insightSource, setInsightSource] = useState<string>('rule_draft');
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [exportingImg, setExportingImg] = useState<boolean>(false);
  const [editorOpen, setEditorOpen] = useState<boolean>(false);
  const cfgInitialized = React.useRef<boolean>(false);
  const activeReqSeq = React.useRef<number>(0);
  const saveTimerRef = React.useRef<number | null>(null);

  const buildWechatCopyText = (
    baseData: any,
    titleStr: string,
    verdictStr: string,
    varsStr: string,
    sigsArr: string[],
  ) => {
    const footer = baseData?.config?.compliance_footer || '';
    const headline = baseData?.client_card?.headline || '';
    const bList: any[] = baseData?.baskets || [];
    const metricLines =
      baseData?.mode === 'pk'
        ? [
            '',
            '📊 核心指标横向对比（篮子中位数）：',
            ...bList.map((b) => {
              const fn = b.fundamentals || {};
              return `• ${b.name}：当日 ${fmtPct(b.today_avg_pct)}｜区间 ${fmtPct(b.period_return_pct)}｜PE ${fn.median_pe ?? '--'}x｜净利同比 ${fmtPct(fn.median_profit_yoy, 1)}｜ROE ${fmtPct(fn.median_roe, 1)}`;
            }),
          ]
        : [];
    return [
      `【${titleStr}｜${headline}】`,
      `📅 统计区间：${baseData?.period_label || ''}（截至 ${baseData?.benchmark_date || ''}）`,
      '',
      `🎯 阶段表现定调：\n${verdictStr}`,
      '',
      `⚡ 核心驱动与资金分歧：\n${varsStr}`,
      ...metricLines,
      '',
      '👀 关键观察与应对路标：',
      ...sigsArr.map((s, idx) => `${idx + 1}. ${s}`),
      '',
      footer,
    ].join('\n');
  };

  const runAiInsight = async (targetData: any, focusStr: string, silent = false, reqSeq?: number) => {
    if (!targetData) return;
    setAiLoading(true);
    try {
      const res = await apiFetch('/api/sector-lens/ai-summary', {
        method: 'POST',
        body: JSON.stringify({
          mode: targetData.mode,
          group_id: targetData.group_id,
          industry: targetData.industry,
          target_key: targetData.target_key,
          benchmark_date: targetData.benchmark_date,
          period: targetData.period,
          period_label: targetData.period_label,
          headline: targetData.client_card?.headline,
          subtitle: targetData.subtitle || targetData.client_card?.subtitle,
          baskets: targetData.baskets,
          scissors: targetData.chart?.scissors,
          market_total_yi: targetData.market_total_yi,
          custom_focus: focusStr,
        }),
      });
      if (reqSeq !== undefined && reqSeq !== activeReqSeq.current) return;
      const nextV = res.stage_verdict || targetData.client_card?.stage_verdict || '';
      const nextK = res.key_variables || targetData.client_card?.key_variables || '';
      const nextS = res.watch_signals?.length ? res.watch_signals : targetData.client_card?.watch_signals || [];
      setStageVerdict(nextV);
      setKeyVariables(nextK);
      setWatchSignals(nextS);
      setInsightSource('ai');
      setWechatText(buildWechatCopyText(targetData, cardTitle, nextV, nextK, nextS));
      if (!silent) {
        const newsNote = typeof res.matched_news_count === 'number' ? `（结合 ${res.matched_news_count} 条关联快讯）` : '';
        message.success(`已由 ${res.model || 'AI'} 完成因果归因并归档${newsNote}`);
      }
    } catch (e: any) {
      if (!silent) {
        message.warning(e.message || 'AI 归因提炼失败，请检查系统设置中的 API Key');
      }
    } finally {
      if (reqSeq === undefined || reqSeq === activeReqSeq.current) {
        setAiLoading(false);
      }
    }
  };

  const applyResponse = (res: any, seq: number) => {
    setData(res);
    if (res.preset_groups) setPresetGroups(res.preset_groups);
    if (res.catalog) setCatalog(res.catalog);
    let resolvedTitle = cardTitle;
    if (!cfgInitialized.current && res.config) {
      resolvedTitle = res.config.card_title || '行业与主题深度透视';
      setCardTitle(resolvedTitle);
      setAuthorTag(res.config.author_tag || '投研服务专席');
      if (['classic', 'blackgold', 'wechat'].includes(res.config.template)) {
        setTemplate(res.config.template);
      }
      cfgInitialized.current = true;
    }
    const cc = res.client_card || {};
    const srcMode = cc.source_mode || 'rule_draft';
    setStageVerdict(cc.stage_verdict || '');
    setKeyVariables(cc.key_variables || '');
    setWatchSignals(cc.watch_signals || []);
    setCustomFocus(cc.custom_focus || '');
    setInsightSource(srcMode);
    setWechatText(
      cc.wechat_text ||
        buildWechatCopyText(res, resolvedTitle, cc.stage_verdict || '', cc.key_variables || '', cc.watch_signals || []),
    );
    if (!isClientView && res.ai_available && srcMode === 'rule_draft') {
      runAiInsight(res, cc.custom_focus || '', true, seq);
    }
  };

  const loadData = async (
    nextMode: 'pk' | 'industry' = mode,
    nextGroup: string = groupId,
    nextInd: string = industryName,
    nextPeriod: string = period,
    force = false,
  ) => {
    const seq = ++activeReqSeq.current;
    const url =
      nextMode === 'pk'
        ? `/api/sector-lens/compare?group_id=${encodeURIComponent(nextGroup)}&period=${nextPeriod}&force=${force}`
        : `/api/sector-lens/industry?industry=${encodeURIComponent(nextInd)}&period=${nextPeriod}&force=${force}`;
    let hasSwrCache = false;
    if (!force) {
      const cached = getCachedApi(url, 3 * 60_000);
      if (cached) {
        hasSwrCache = true;
        applyResponse(cached.data, seq);
        setLoading(false);
        if (cached.ageMs < 90_000) {
          return;
        }
      }
    }
    if (!hasSwrCache) setLoading(true);
    try {
      const res = await apiFetch(url);
      if (seq !== activeReqSeq.current) return;
      applyResponse(res, seq);
      if (nextMode === 'pk' && (!catalog.l2 || catalog.l2.length === 0)) {
        apiFetch('/api/sector-lens/catalog')
          .then((cat) => {
            if (cat.industries) setCatalog(cat.industries);
            if (cat.preset_groups) setPresetGroups(cat.preset_groups);
          })
          .catch(() => {});
      }
    } catch (e: any) {
      if (!hasSwrCache) message.error(e.message || '加载行业与主题透视数据失败');
    } finally {
      if (seq === activeReqSeq.current) setLoading(false);
    }
  };

  useEffect(() => {
    loadData(mode, groupId, industryName, period, false);
  }, []);

  const handleSaveConfig = async (nextTpl?: CardTemplateKey) => {
    setSavingCfg(true);
    try {
      const res = await apiFetch('/api/sector-lens/config', {
        method: 'PUT',
        body: JSON.stringify({
          card_title: cardTitle,
          author_tag: authorTag,
          template: nextTpl || template,
        }),
      });
      if (!nextTpl) {
        message.success(`已保存卡片抬头「${res.config?.card_title}」与署名`);
      }
    } catch (e: any) {
      message.error(e.message || '保存卡片配置失败');
    } finally {
      setSavingCfg(false);
    }
  };

  const handleChangeVerdictField = (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => {
    let nextVerdict = stageVerdict;
    let nextVars = keyVariables;
    let nextSigs = watchSignals;
    if (field === 'stage_verdict') {
      nextVerdict = val;
      setStageVerdict(val);
    } else if (field === 'key_variables') {
      nextVars = val;
      setKeyVariables(val);
    } else {
      nextSigs = val
        .split('\n')
        .map((s) => s.replace(/^[\d①②③•·.\s、]+/, '').trim())
        .filter(Boolean)
        .slice(0, 3);
      setWatchSignals(nextSigs);
    }
    setInsightSource('custom');
    setWechatText(buildWechatCopyText(data, cardTitle, nextVerdict, nextVars, nextSigs));

    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    if (data) {
      saveTimerRef.current = window.setTimeout(() => {
        apiFetch('/api/sector-lens/scenarios', {
          method: 'PUT',
          body: JSON.stringify({
            mode: data.mode,
            group_id: data.group_id,
            industry: data.industry,
            target_key: data.target_key,
            benchmark_date: data.benchmark_date,
            period: data.period,
            baskets: data.baskets,
            stage_verdict: nextVerdict,
            key_variables: nextVars,
            watch_signals: nextSigs,
            custom_focus: customFocus,
          }),
        }).catch(() => {});
      }, 800);
    }
  };

  const handleGenerateAi = async () => {
    if (!data) return;
    await runAiInsight(data, customFocus, false, activeReqSeq.current);
  };

  const handleExportPng = async (copyToClipboard: boolean) => {
    setExportingImg(true);
    try {
      const tagName = mode === 'pk' ? groupId : industryName;
      await exportCardElementToPng({
        elementId: 'sector-lens-client-card',
        filename: `AStockLens_${tagName}_${template}_${data?.benchmark_date || 'card'}.png`,
        copyToClipboard,
        cardLabel: '行业透视对客长图',
      });
    } finally {
      setExportingImg(false);
    }
  };

  const industryOptions = React.useMemo(() => {
    const l1Opts = (catalog.l1 || []).map((x: any) => ({
      value: x.name,
      label: `【一级大类】${x.name} (${x.stock_count}股｜${fmtPct(x.pct)})`,
    }));
    const l2Opts = (catalog.l2 || []).map((x: any) => ({
      value: x.name,
      label: `${x.name} (${x.stock_count}股｜${fmtPct(x.pct)})`,
    }));
    return [...l1Opts, ...l2Opts];
  }, [catalog]);

  return (
    <Space direction="vertical" size={14} style={{ width: '100%', paddingBottom: 28 }}>
      <Card size="small">
        <Row justify="space-between" align="middle" gutter={[12, 10]}>
          <Col>
            <Space wrap size={10}>
              <Title level={5} style={{ margin: 0 }}>🔍 行业与主题透视镜</Title>
              <Segmented
                value={mode}
                onChange={(v) => {
                  const nextM = v as 'pk' | 'industry';
                  setMode(nextM);
                  loadData(nextM, groupId, industryName, period, false);
                }}
                options={[
                  { label: '⚔️ 多篮子横向 PK', value: 'pk' },
                  { label: '🏭 单行业深潜（同花顺）', value: 'industry' },
                ]}
              />
            </Space>
          </Col>
          <Col>
            <Space wrap>
              <Radio.Group
                size="small"
                optionType="button"
                buttonStyle="solid"
                value={period}
                onChange={(e) => {
                  const nextP = e.target.value;
                  setPeriod(nextP);
                  loadData(mode, groupId, industryName, nextP, false);
                }}
                options={[
                  { label: '近5日', value: '5d' },
                  { label: '近20日', value: '20d' },
                  { label: '近60日', value: '60d' },
                  { label: '今年以来', value: 'ytd' },
                ]}
              />
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={loading}
                onClick={() => loadData(mode, groupId, industryName, period, true)}
              >
                刷新
              </Button>
            </Space>
          </Col>
        </Row>

        <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid #f1f5f9' }}>
          {mode === 'pk' ? (
            <Space wrap>
              <Text type="secondary" style={{ fontSize: 12.5 }}>主题 PK 组：</Text>
              {(presetGroups || []).map((g) => (
                <Tag.CheckableTag
                  key={g.id}
                  checked={groupId === g.id}
                  onChange={() => {
                    setGroupId(g.id);
                    loadData('pk', g.id, industryName, period, false);
                  }}
                >
                  {g.name}
                </Tag.CheckableTag>
              ))}
              {!isClientView && (
                <Button size="small" type="dashed" icon={<SettingOutlined />} onClick={() => setEditorOpen(true)}>
                  自定义/管理篮子
                </Button>
              )}
            </Space>
          ) : (
            <Space wrap>
              <Text type="secondary" style={{ fontSize: 12.5 }}>选择同花顺行业：</Text>
              <Select
                showSearch
                size="small"
                style={{ width: 270 }}
                value={industryName}
                options={industryOptions}
                optionFilterProp="label"
                onChange={(val) => {
                  setIndustryName(val);
                  loadData('industry', groupId, val, period, false);
                }}
              />
              <Text type="secondary" style={{ fontSize: 12, marginLeft: 4 }}>快捷查看：</Text>
              {QUICK_INDUSTRIES.map((nm) => (
                <Tag.CheckableTag
                  key={nm}
                  checked={industryName === nm}
                  onChange={() => {
                    setIndustryName(nm);
                    loadData('industry', groupId, nm, period, false);
                  }}
                >
                  {nm}
                </Tag.CheckableTag>
              ))}
            </Space>
          )}
        </div>
      </Card>

      <Spin spinning={loading} tip="正在聚合走势剪刀差与同花顺基本面数据...">
        {data && (
          <Row gutter={[14, 14]} align="top">
            <Col xs={24} xl={isClientView ? 24 : 14}>
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <SectorChartsAndFundamentals
                  data={data}
                  onSelectSubIndustry={(subName) => {
                    setMode('industry');
                    setIndustryName(subName);
                    loadData('industry', groupId, subName, period, false);
                  }}
                />
              </Space>
            </Col>
            {!isClientView && (
              <Col xs={24} xl={10}>
                <SectorClientCard
                  data={data}
                  template={template}
                  onChangeTemplate={setTemplate}
                  cardTitle={cardTitle}
                  onChangeCardTitle={setCardTitle}
                  authorTag={authorTag}
                  onChangeAuthorTag={setAuthorTag}
                  savingCfg={savingCfg}
                  onSaveConfig={handleSaveConfig}
                  stageVerdict={stageVerdict}
                  keyVariables={keyVariables}
                  watchSignals={watchSignals}
                  onChangeVerdictField={handleChangeVerdictField}
                  customFocus={customFocus}
                  onChangeCustomFocus={setCustomFocus}
                  insightSource={insightSource}
                  aiLoading={aiLoading}
                  onGenerateAi={handleGenerateAi}
                  exportingImg={exportingImg}
                  onExportPng={handleExportPng}
                  onCopyWechatText={() => copyTextWithComplianceCheck(wechatText, '行业透视微信文字版')}
                />
              </Col>
            )}
          </Row>
        )}
      </Spin>

      {!isClientView && (
        <SectorBasketEditorModal
          open={editorOpen}
          onClose={() => setEditorOpen(false)}
          presetGroups={presetGroups}
          activeGroupId={groupId}
          onSaved={(groups, nextGid) => {
            setPresetGroups(groups);
            setGroupId(nextGid);
            loadData('pk', nextGid, industryName, period, true);
          }}
        />
      )}
    </Space>
  );
};
