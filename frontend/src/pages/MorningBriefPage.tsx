import React, { useEffect, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Divider,
  Input,
  Result,
  Row,
  Space,
  Spin,
  Switch,
  Tag,
  Typography,
  message,
} from 'antd';
import { MailOutlined, ReloadOutlined, SaveOutlined, SendOutlined, SoundOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { apiFetch, getCachedApi } from '../api';
import { MultiChannelCopyDrawer } from '../components/MultiChannelCopyDrawer';
import { WatchdogBanner, WatchdogTag } from '../components/WatchdogBanner';
import { MorningClientCard } from './morning/MorningClientCard';
import { MorningNewsPool } from './morning/MorningNewsPool';
import { MorningOverseasPanel } from './morning/MorningOverseasPanel';

const { Title } = Typography;

export const MorningBriefPage: React.FC = () => {
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string>('');
  const [ws, setWs] = useState<any>(null);

  const [columnTitle, setColumnTitle] = useState<string>('盘前速递');
  const [authorTag, setAuthorTag] = useState<string>('投研服务专席');
  const [autoEmail, setAutoEmail] = useState<boolean>(false);
  const [complianceFooter, setComplianceFooter] = useState<string>('');
  const [savingCfg, setSavingCfg] = useState<boolean>(false);

  const [selectedNewsIds, setSelectedNewsIds] = useState<number[]>([]);
  const [customFocus, setCustomFocus] = useState<string>('');

  const [wechatCopy, setWechatCopy] = useState<string>('');
  const [dividendScript, setDividendScript] = useState<string>('');
  const [growthScript, setGrowthScript] = useState<string>('');
  const [aiCardNews, setAiCardNews] = useState<any[] | null>(null);
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [emailSending, setEmailSending] = useState<boolean>(false);
  const [stageVerdict, setStageVerdict] = useState<string>('');
  const [keyVariables, setKeyVariables] = useState<string>('');
  const [watchSignalsText, setWatchSignalsText] = useState<string>('');
  const [polishingViewpoint, setPolishingViewpoint] = useState<boolean>(false);
  const [multiChannelOpen, setMultiChannelOpen] = useState<boolean>(false);
  const pollTimerRef = React.useRef<number | null>(null);
  const scenarioSaveTimerRef = React.useRef<number | null>(null);

  const parseSignals = (txt: string): string[] =>
    txt
      .split('\n')
      .map((s) => s.replace(/^[\d①②③④•·.\s、]+/, '').trim())
      .filter(Boolean)
      .slice(0, 3);

  const syncVerdictToWechat = (verdict: string, vars: string, signalsTxt: string) => {
    setWechatCopy((prev) => {
      if (!prev) return prev;
      let next = prev;
      if (verdict && /🎯 【当前盘面定调】\n[\s\S]*?(?=\n\n⚡)/.test(next)) {
        next = next.replace(/(🎯 【当前盘面定调】\n)[\s\S]*?(?=\n\n⚡)/, `$1${verdict}`);
      }
      if (vars && /⚡ 【今日核心变量】\n[\s\S]*?(?=\n\n👀)/.test(next)) {
        next = next.replace(/(⚡ 【今日核心变量】\n)[\s\S]*?(?=\n\n👀)/, `$1${vars}`);
      }
      const sigs = parseSignals(signalsTxt);
      if (sigs.length > 0 && /👀 【关键观察与应对路标】\n[\s\S]*?(?=\n\n📰)/.test(next)) {
        const formatted = sigs.map((s, idx) => `${idx + 1}. ${s}`).join('\n');
        next = next.replace(/(👀 【关键观察与应对路标】\n)[\s\S]*?(?=\n\n📰)/, `$1${formatted}`);
      }
      return next;
    });
  };

  const applyWorkspaceData = (res: any, silent: boolean) => {
    setWs(res);
    const cfg = res.config || {};
    setColumnTitle(cfg.column_title || '盘前速递');
    setAuthorTag(cfg.author_tag || '投研服务专席');
    setAutoEmail(Boolean(cfg.auto_email_enabled));
    setComplianceFooter(cfg.compliance_footer || '');

    const allNews: any[] = res.overnight_news || [];
    const availableIds = new Set(allNews.map((n: any) => n.id));
    const keptIds = selectedNewsIds.filter((id) => availableIds.has(id));
    const defIds = allNews.filter((n: any) => n.default_selected).map((n: any) => n.id);
    setSelectedNewsIds(keptIds.length > 0 ? keptIds : defIds);

    setWechatCopy(res.drafts?.wechat_short || '');
    setDividendScript(res.drafts?.dividend_client_script || '');
    setGrowthScript(res.drafts?.growth_client_script || '');
    if (!silent) {
      const spec = res.drafts?.card_spec || {};
      setStageVerdict(spec.stage_verdict || '');
      setKeyVariables(spec.key_variables || '');
      setWatchSignalsText((spec.watch_signals || []).join('\n'));
    }
    setAiCardNews(null);
  };

  const loadWorkspace = async (force = false, silent = false, pollAttempt = 0) => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    const url = `/api/morning-brief?force=${force ? 'true' : 'false'}`;
    let hasSwrCache = false;
    if (!force && !silent) {
      const cached = getCachedApi(url);
      if (cached) {
        hasSwrCache = true;
        applyWorkspaceData(cached.data, false);
        setLoading(false);
        if (cached.ageMs < 60_000 && !cached.data?.ai_pending) {
          return;
        }
      }
    }
    if (!silent && !hasSwrCache) {
      setLoading(true);
      setLoadError('');
    }
    try {
      const res = await apiFetch(url);
      setLoadError('');
      applyWorkspaceData(res, silent || hasSwrCache);
      if (res?.ai_pending && pollAttempt < 1) {
        pollTimerRef.current = window.setTimeout(() => {
          if (document.visibilityState === 'visible') {
            loadWorkspace(false, true, pollAttempt + 1);
          }
        }, 8000);
      }
    } catch (e: any) {
      const msg = e?.message || '加载盘前对客工作台失败';
      if (!silent && !hasSwrCache) {
        setLoadError(msg);
        message.error(msg);
      }
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    loadWorkspace(false);
    return () => {
      if (pollTimerRef.current) window.clearTimeout(pollTimerRef.current);
    };
  }, []);

  const handleSaveConfig = async (nextAutoEmail?: boolean) => {
    const targetAuto = nextAutoEmail !== undefined ? nextAutoEmail : autoEmail;
    setSavingCfg(true);
    try {
      const res = await apiFetch('/api/morning-brief/config', {
        method: 'PUT',
        body: JSON.stringify({
          column_title: columnTitle.trim() || '盘前速递',
          author_tag: authorTag.trim() || '投研服务专席',
          auto_email_enabled: targetAuto,
          compliance_footer: complianceFooter,
        }),
      });
      const savedTitle = res.config?.column_title || '盘前速递';
      setColumnTitle(savedTitle);
      setAutoEmail(Boolean(res.config?.auto_email_enabled));
      setWechatCopy((prev) => prev.replace(/^【[^｜]+｜/, `【${savedTitle}｜`));
      message.success(
        nextAutoEmail !== undefined
          ? targetAuto
            ? '已开启：每个交易日 08:25 将自动生成盘前对客草稿发至你的邮箱'
            : '已关闭交易日 08:25 自动盘前邮件'
          : `栏目名称已保存为「${savedTitle}」`
      );
    } catch (e: any) {
      message.error(e.message || '保存配置失败');
    } finally {
      setSavingCfg(false);
    }
  };

  const handleGenerateAI = async () => {
    setAiLoading(true);
    try {
      const res = await apiFetch('/api/morning-brief/generate', {
        method: 'POST',
        body: JSON.stringify({
          column_title: columnTitle,
          selected_news_ids: selectedNewsIds,
          custom_focus: customFocus,
        }),
      });
      setWechatCopy(res.wechat_short || '');
      setDividendScript(res.dividend_client_script || '');
      setGrowthScript(res.drafts?.growth_client_script || res.growth_client_script || '');
      if (Array.isArray(res.card_news) && res.card_news.length > 0) {
        setAiCardNews(res.card_news);
      }
      if (res.stage_verdict) setStageVerdict(res.stage_verdict);
      if (res.key_variables) setKeyVariables(res.key_variables);
      if (Array.isArray(res.watch_signals) && res.watch_signals.length > 0) {
        setWatchSignalsText(res.watch_signals.join('\n'));
      }
      message.success(`已由 ${res.model || 'AI'} 同步生成对客晨报与长卡定调观察`);
    } catch (e: any) {
      message.warning(e.message || 'AI 润色生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const handleChangeViewpoint = (field: 'stage_verdict' | 'key_variables' | 'watch_signals', val: string) => {
    const nextVerdict = field === 'stage_verdict' ? val : stageVerdict;
    const nextVars = field === 'key_variables' ? val : keyVariables;
    const nextSignalsTxt = field === 'watch_signals' ? val : watchSignalsText;
    if (field === 'stage_verdict') setStageVerdict(val);
    if (field === 'key_variables') setKeyVariables(val);
    if (field === 'watch_signals') setWatchSignalsText(val);
    syncVerdictToWechat(nextVerdict, nextVars, nextSignalsTxt);
    if (scenarioSaveTimerRef.current) window.clearTimeout(scenarioSaveTimerRef.current);
    scenarioSaveTimerRef.current = window.setTimeout(() => {
      apiFetch('/api/morning-brief/scenarios', {
        method: 'PUT',
        body: JSON.stringify({
          date: ws?.today_date,
          stage_verdict: nextVerdict,
          key_variables: nextVars,
          watch_signals: parseSignals(nextSignalsTxt),
        }),
      }).catch(() => {});
    }, 900);
  };

  const handlePolishViewpoint = async () => {
    setPolishingViewpoint(true);
    try {
      const res = await apiFetch('/api/morning-brief/polish-viewpoint', {
        method: 'POST',
        body: JSON.stringify({
          stage_verdict: stageVerdict,
          key_variables: keyVariables,
          watch_signals: parseSignals(watchSignalsText),
        }),
      });
      const nextVerdict = res.stage_verdict ?? stageVerdict;
      const nextVars = res.key_variables ?? keyVariables;
      const nextSignalsTxt = Array.isArray(res.watch_signals) ? res.watch_signals.join('\n') : watchSignalsText;
      setStageVerdict(nextVerdict);
      setKeyVariables(nextVars);
      setWatchSignalsText(nextSignalsTxt);
      syncVerdictToWechat(nextVerdict, nextVars, nextSignalsTxt);
      message.success(`已由 ${res.model || 'AI'} 完成阶段定调与观察信号润色`);
    } catch (e: any) {
      message.warning(e.message || 'AI 润色失败');
    } finally {
      setPolishingViewpoint(false);
    }
  };

  const handleSendEmailNow = async () => {
    setEmailSending(true);
    try {
      await apiFetch('/api/morning-brief/send-email', {
        method: 'POST',
        body: JSON.stringify({ custom_text: wechatCopy }),
      });
      message.success('已将今日对客晨报发送至你的邮箱，手机端可直接复制转发！');
    } catch (e: any) {
      message.error(e.message || '发送邮件失败');
    } finally {
      setEmailSending(false);
    }
  };

  if (loading && !ws) {
    return (
      <div style={{ textAlign: 'center', padding: '90px 0' }}>
        <Spin size="large" tip="正在拉取隔夜美股/港股真实分时曲线、汇率利率与核心要闻..." />
      </div>
    );
  }

  if (!ws && !loading) {
    return (
      <Card style={{ marginTop: 12 }}>
        <Result
          status="warning"
          title="盘前对客工作台暂未加载成功"
          subTitle={loadError || '后端连接暂时中断或响应超时，请点击下方按钮重试。'}
          extra={
            <Button type="primary" icon={<ReloadOutlined />} onClick={() => loadWorkspace(false)}>
              重新加载
            </Button>
          }
        />
      </Card>
    );
  }

  const intradayList: any[] = ws?.overseas_intraday || [];
  const anchors: any[] = ws?.global_anchors || [];
  const rateAnchors = anchors.filter((a) => a.category === 'fx' || a.category === 'rate');
  const newsList: any[] = ws?.overnight_news || [];
  const pickedNewsItems = newsList.filter((n: any) => selectedNewsIds.includes(n.id));

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card bodyStyle={{ padding: '16px 20px' }}>
        <Row justify="space-between" align="middle" gutter={[12, 12]}>
          <Col>
            <Space align="center" wrap>
              <Title level={4} style={{ margin: 0 }}>
                <SoundOutlined style={{ color: '#0958d9', marginRight: 8 }} />
                📋 对客盘前图文工作台（外盘分时直览 · 核心重点高亮 · 一键导出长图）
              </Title>
              <Tag color="blue">零私人持仓泄露</Tag>
              <Tag color="gold">图文并茂对客交付</Tag>
              <WatchdogTag watchdog={ws?.watchdog} />
            </Space>
            <div style={{ marginTop: 8 }}>
              <Space wrap size={10}>
                <Input size="small" addonBefore="对客栏目名" value={columnTitle} onChange={(e) => setColumnTitle(e.target.value)} style={{ width: 215 }} />
                <Input size="small" addonBefore="署名抬头" value={authorTag} onChange={(e) => setAuthorTag(e.target.value)} style={{ width: 205 }} />
                <Button size="small" icon={<SaveOutlined />} loading={savingCfg} onClick={() => handleSaveConfig()}>
                  保存栏目名
                </Button>
                <Divider type="vertical" />
                <span style={{ fontSize: 12.5, fontWeight: 600, color: '#0f172a' }}>
                  <MailOutlined style={{ marginRight: 4, color: '#1677ff' }} />
                  交易日 08:25 自动发邮箱：
                </span>
                <Switch checked={autoEmail} loading={savingCfg} checkedChildren="已开启" unCheckedChildren="已关闭" onChange={(chk) => handleSaveConfig(chk)} />
              </Space>
            </div>
          </Col>
          <Col>
            <Space wrap>
              <Button icon={<ReloadOutlined />} loading={loading} onClick={() => loadWorkspace(true)}>
                刷新外盘分时与要闻
              </Button>
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                disabled={!wechatCopy}
                onClick={() => setMultiChannelOpen(true)}
              >
                三渠道去同质化改写
              </Button>
              <Button type="primary" ghost icon={<SendOutlined />} loading={emailSending} onClick={handleSendEmailNow}>
                立即发一份到我邮箱
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      <WatchdogBanner watchdog={ws?.watchdog} />

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={10}>
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <MorningOverseasPanel intradayList={intradayList} rateAnchors={rateAnchors} />
            <MorningNewsPool
              newsList={newsList}
              selectedNewsIds={selectedNewsIds}
              onChangeSelectedIds={setSelectedNewsIds}
              customFocus={customFocus}
              onChangeCustomFocus={setCustomFocus}
              aiLoading={aiLoading}
              onGenerateAI={handleGenerateAI}
              onReloadNews={() => loadWorkspace(false)}
            />
          </Space>
        </Col>

        <Col xs={24} lg={14}>
          <MorningClientCard
            ws={ws}
            columnTitle={columnTitle}
            authorTag={authorTag}
            complianceFooter={complianceFooter}
            pickedNewsItems={pickedNewsItems}
            aiCardNews={aiCardNews}
            wechatCopy={wechatCopy}
            onChangeWechatCopy={setWechatCopy}
            dividendScript={dividendScript}
            onChangeDividendScript={setDividendScript}
            growthScript={growthScript}
            onChangeGrowthScript={setGrowthScript}
            stageVerdict={stageVerdict}
            keyVariables={keyVariables}
            watchSignalsText={watchSignalsText}
            polishingViewpoint={polishingViewpoint}
            onChangeViewpoint={handleChangeViewpoint}
            onPolishViewpoint={handlePolishViewpoint}
          />
        </Col>
      </Row>
      <MultiChannelCopyDrawer
        open={multiChannelOpen}
        onClose={() => setMultiChannelOpen(false)}
        scene="morning"
        sourceText={wechatCopy}
        dateStr={ws?.today_date}
      />
    </Space>
  );
};
