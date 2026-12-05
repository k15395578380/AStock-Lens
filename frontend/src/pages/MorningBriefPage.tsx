import React, { useEffect, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Divider,
  Input,
  Row,
  Space,
  Spin,
  Switch,
  Tag,
  Typography,
  message,
} from 'antd';
import { MailOutlined, ReloadOutlined, SaveOutlined, SendOutlined, SoundOutlined } from '@ant-design/icons';
import { apiFetch } from '../api';
import { WatchdogBanner, WatchdogTag } from '../components/WatchdogBanner';
import { MorningClientCard } from './morning/MorningClientCard';
import { MorningNewsPool } from './morning/MorningNewsPool';
import { MorningOverseasPanel } from './morning/MorningOverseasPanel';

const { Title } = Typography;

export const MorningBriefPage: React.FC = () => {
  const [loading, setLoading] = useState<boolean>(true);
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
  const [viewInterpretation, setViewInterpretation] = useState<string>('');
  const [viewOptimistic, setViewOptimistic] = useState<string>('');
  const [viewBase, setViewBase] = useState<string>('');
  const [viewCautious, setViewCautious] = useState<string>('');
  const [polishingViewpoint, setPolishingViewpoint] = useState<boolean>(false);
  const pollTimerRef = React.useRef<number | null>(null);

  const syncViewpointToWechat = (interp: string, opt: string, base: string, caut: string) => {
    setWechatCopy((prev) => {
      if (!prev) return prev;
      let next = prev;
      if (interp && /📊 【市场传导解读】\n[^\n]*/.test(next)) {
        next = next.replace(/(📊 【市场传导解读】\n)[^\n]*/, `$1${interp}`);
      }
      if (opt && /🟢 乐观情形：[^\n]*/.test(next)) {
        next = next.replace(/🟢 乐观情形：[^\n]*/, `🟢 乐观情形：${opt}`);
      }
      if (base && /🟡 基准情形：[^\n]*/.test(next)) {
        next = next.replace(/🟡 基准情形：[^\n]*/, `🟡 基准情形：${base}`);
      }
      if (caut && /🔴 审慎情形：[^\n]*/.test(next)) {
        next = next.replace(/🔴 审慎情形：[^\n]*/, `🔴 审慎情形：${caut}`);
      }
      return next;
    });
  };

  const loadWorkspace = async (force = false, silent = false, pollAttempt = 0) => {
    if (pollTimerRef.current) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (!silent) setLoading(true);
    try {
      const res = await apiFetch(`/api/morning-brief?force=${force ? 'true' : 'false'}`);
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
        const scs: any[] = spec.scenarios || [];
        setViewInterpretation(spec.interpretation || '');
        setViewOptimistic(scs[0]?.desc || '');
        setViewBase(scs[1]?.desc || '');
        setViewCautious(scs[2]?.desc || '');
      }
      setAiCardNews(null);
      if (res?.ai_pending && pollAttempt < 2) {
        pollTimerRef.current = window.setTimeout(() => {
          loadWorkspace(false, true, pollAttempt + 1);
        }, 4500);
      }
    } catch (e: any) {
      if (!silent) message.error(e.message || '加载盘前对客工作台失败');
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
      message.success(`已由 ${res.model || 'AI'} 基于勾选资讯定制对客话术`);
    } catch (e: any) {
      message.warning(e.message || 'AI 润色生成失败');
    } finally {
      setAiLoading(false);
    }
  };

  const handleChangeViewpoint = (field: 'interpretation' | 'optimistic' | 'base' | 'cautious', val: string) => {
    const nextInterp = field === 'interpretation' ? val : viewInterpretation;
    const nextOpt = field === 'optimistic' ? val : viewOptimistic;
    const nextBase = field === 'base' ? val : viewBase;
    const nextCaut = field === 'cautious' ? val : viewCautious;
    if (field === 'interpretation') setViewInterpretation(val);
    if (field === 'optimistic') setViewOptimistic(val);
    if (field === 'base') setViewBase(val);
    if (field === 'cautious') setViewCautious(val);
    syncViewpointToWechat(nextInterp, nextOpt, nextBase, nextCaut);
  };

  const handlePolishViewpoint = async () => {
    setPolishingViewpoint(true);
    try {
      const res = await apiFetch('/api/morning-brief/polish-viewpoint', {
        method: 'POST',
        body: JSON.stringify({
          interpretation: viewInterpretation,
          optimistic: viewOptimistic,
          base: viewBase,
          cautious: viewCautious,
        }),
      });
      const nextInterp = res.interpretation ?? viewInterpretation;
      const nextOpt = res.optimistic ?? viewOptimistic;
      const nextBase = res.base ?? viewBase;
      const nextCaut = res.cautious ?? viewCautious;
      setViewInterpretation(nextInterp);
      setViewOptimistic(nextOpt);
      setViewBase(nextBase);
      setViewCautious(nextCaut);
      syncViewpointToWechat(nextInterp, nextOpt, nextBase, nextCaut);
      message.success(`已由 ${res.model || 'AI'} 完成观点与三态观察润色`);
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
            viewInterpretation={viewInterpretation}
            viewOptimistic={viewOptimistic}
            viewBase={viewBase}
            viewCautious={viewCautious}
            polishingViewpoint={polishingViewpoint}
            onChangeViewpoint={handleChangeViewpoint}
            onPolishViewpoint={handlePolishViewpoint}
          />
        </Col>
      </Row>
    </Space>
  );
};
