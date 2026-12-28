import AIChannels from "../components/AIChannels";
import React, { useEffect, useState } from 'react';
import {
  Alert,
  AutoComplete,
  Badge,
  Button,
  Card,
  Col,
  Collapse,
  Form,
  Input,
  InputNumber,
  Progress,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import {
  ApiOutlined,
  ClearOutlined,
  CloudSyncOutlined,
  DatabaseOutlined,
  SaveOutlined,
  ThunderboltOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';

const { Title, Text } = Typography;

const MODEL_PRESETS: Record<string, { value: string; label: string; price_in?: number; price_out?: number }[]> = {
  deepseek: [
    { value: 'workbuddy/deepseek-v4.1-flash', label: 'WorkBuddy · DeepSeek V4.1 Flash（Magpie）', price_in: 0, price_out: 0 },
    { value: 'workbuddy/deepseek-v4-pro', label: 'WorkBuddy · DeepSeek V4 Pro（Magpie）', price_in: 0, price_out: 0 },
    { value: 'deepseek-flash', label: 'deepseek-flash（官方 API）', price_in: 2.1, price_out: 8.5 },
    { value: 'deepseek-v4-pro', label: 'deepseek-v4-pro（V4 Pro 旗舰深度推理）', price_in: 9.5, price_out: 28.5 },
  ],
  claude: [
    { value: 'claude-sonnet-4-5', label: 'claude-sonnet-4-5' },
    { value: 'claude-opus-5-5', label: 'claude-opus-5-5' },
  ],
  openai: [
    { value: 'gpt-4o-mini', label: 'gpt-4o-mini' },
    { value: 'gpt-6.2-astra', label: 'gpt-6.2-astra' },
  ],
  gemini: [
    { value: 'gemini-4-neon', label: 'gemini-4-neon（高速均衡）' },
    { value: 'gemini-4-carbon', label: 'gemini-4-carbon（旗舰推理）' },
    { value: 'gemini-2.5-flash', label: 'gemini-2.5-flash' },
  ],
};

const WORKBENCH_MODULES: { key: string; title: string; tip: string; badge: string }[] = [
  {
    key: 'morning_brief',
    title: '盘前速递',
    tip: '早盘资讯精选、情绪校准与对客话术，建议走 DeepSeek 或稳定主力通道',
    badge: '中频',
  },
  {
    key: 'intraday_cockpit',
    title: '盘中看盘',
    tip: '单次直出快评与催化归因，建议走 DeepSeek 直连以提速并避开中转限流',
    badge: '高频·快',
  },
  {
    key: 'market_review',
    title: '盘后复盘与催化',
    tip: '盘后深度复盘长文与因果归因，建议走旗舰/包月中转通道保证文笔深度',
    badge: '重深度',
  },
  {
    key: 'sector_lens',
    title: '行业与主题透视',
    tip: '多行业强弱对比与主线提炼，建议走旗舰通道或跟随全局默认',
    badge: '低频',
  },
];

export const SettingsPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testingKey, setTestingKey] = useState<string | null>(null);
  const [llmConfig, setLlmConfig] = useState<any>(null);
  const [usage, setUsage] = useState<any>(null);
  const [sysStatus, setSysStatus] = useState<any>(null);
  const [cookieInfo, setCookieInfo] = useState<any>(null);
  const [thsCookieInput, setThsCookieInput] = useState('');
  const [xqCookieInput, setXqCookieInput] = useState('');
  const [savingCookie, setSavingCookie] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [llmOut, sysOut, ckOut] = await Promise.allSettled([
        apiFetch('/api/settings/llm'),
        apiFetch('/api/system/status'),
        apiFetch('/api/settings/cookies'),
      ]);
      const errs: string[] = [];
      if (llmOut.status === 'fulfilled') {
        setLlmConfig(llmOut.value.config);
        setUsage(llmOut.value.usage);
      } else {
        errs.push(`AI配置: ${llmOut.reason?.message || '加载失败'}`);
      }
      if (sysOut.status === 'fulfilled') {
        setSysStatus(sysOut.value);
      } else {
        errs.push(`系统状态: ${sysOut.reason?.message || '加载失败'}`);
      }
      if (ckOut.status === 'fulfilled') {
        setCookieInfo(ckOut.value);
      } else {
        errs.push(`Cookie状态: ${ckOut.reason?.message || '加载失败'}`);
      }
      if (errs.length > 0) {
        const errText = errs.join('；');
        setLoadError(errText);
        message.error(errText);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const updateProviderField = (provKey: string, field: string, val: any) => {
    setLlmConfig((prev: any) => ({
      ...prev,
      providers: {
        ...prev.providers,
        [provKey]: {
          ...prev.providers[provKey],
          [field]: val,
        },
      },
    }));
  };

  const handleSaveLLM = async () => {
    setSaving(true);
    try {
      const res = await apiFetch('/api/settings/llm', {
        method: 'PUT',
        body: JSON.stringify(llmConfig),
      });
      setLlmConfig(res.config);
      message.success('模型配置与预算设置已保存生效！');
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleApplyHotColdSplit = () => {
    const provs = llmConfig?.providers || {};
    const hasDeepSeek = Boolean(provs.deepseek?.has_key);
    const hasCustom = Boolean(provs.custom?.has_key);
    if (!hasDeepSeek || !hasCustom) {
      message.warning('需要同时配置 DeepSeek 与自定义中转通道的密钥，才能一键应用冷热分流方案');
      return;
    }
    setLlmConfig((prev: any) => ({
      ...prev,
      default_provider: 'deepseek',
      fallback_provider: 'auto',
      auto_fallback_on_free: true,
      scene_models: {
        ...prev.scene_models,
        morning_brief: 'deepseek',
        intraday_cockpit: 'deepseek',
        market_review: 'custom',
        sector_lens: 'custom',
      },
    }));
    message.info('已填入推荐冷热分流方案（盘前/盘中走 DeepSeek，盘后/行业走自定义旗舰），请点击「保存全部 AI 配置」生效');
  };

  const handleTestProvider = async (provKey: string) => {
    setTestingKey(provKey);
    try {
      await apiFetch('/api/settings/llm', {
        method: 'PUT',
        body: JSON.stringify(llmConfig),
      });
      const res = await apiFetch('/api/settings/llm/test', {
        method: 'POST',
        body: JSON.stringify({ provider: provKey }),
      });
      message.success(`连通成功：${res.message}`);
      loadAll();
    } catch (e: any) {
      message.error(e.message || '连接测试失败');
    } finally {
      setTestingKey(null);
    }
  };

  const handleManualSync = async () => {
    try {
      const res = await apiFetch('/api/system/sync', { method: 'POST' });
      message.success(res.message);
      setTimeout(loadAll, 2000);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleClearCache = async () => {
    try {
      const res = await apiFetch('/api/system/cache/clear', { method: 'POST' });
      message.success(`已清理临时行情缓存文件 ${res.removed_files} 个（自选股与历史研报不受影响）`);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSaveCookie = async () => {
    const payload: Record<string, string> = {};
    if (thsCookieInput.trim()) payload.ths_hot_cookie = thsCookieInput.trim();
    if (xqCookieInput.trim()) payload.xq_hot_cookie = xqCookieInput.trim();
    if (Object.keys(payload).length === 0) {
      message.warning('请先粘贴新的同花顺或雪球 Cookie');
      return;
    }
    setSavingCookie(true);
    try {
      const res = await apiFetch('/api/settings/cookies', {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
      setCookieInfo(res);
      setThsCookieInput('');
      setXqCookieInput('');
      message.success('平台热榜 Cookie 已更新并立即生效');
    } catch (e: any) {
      message.error(e.message || '保存 Cookie 失败');
    } finally {
      setSavingCookie(false);
    }
  };

  const providerEntries = Object.entries(llmConfig?.providers || {}) as [string, any][];
  const configuredProviders = providerEntries.filter(([, p]) => Boolean(p.has_key));
  const unconfiguredProviders = providerEntries.filter(([, p]) => !p.has_key);

  const providerSelectOptions = providerEntries.map(([k, v]) => ({
    value: k,
    label: `${v.label}${v.has_key ? ' (已配密钥)' : ' (未配密钥)'}`,
  }));

  const ifaceEntries = Object.entries(sysStatus?.datasource?.interfaces || {}).map(([name, info]: [string, any]) => ({
    name,
    ...info,
  }));

  const renderProviderCard = ([key, prov]: [string, any]) => {
    const wb = key === "deepseek" && prov.model?.startsWith("workbuddy/");
    const cbInfo = usage?.circuit_breakers?.[key];
    return (
    <Col xs={24} lg={12} key={key}>
      <Card
        size="small"
        title={
          <Space wrap size={6}>
            <b>{prov.label}</b>
            {wb ? <Tag color="green">WorkBuddy 订阅</Tag> : prov.has_key ? <Badge status="success" text="已配密钥" /> : <Badge status="default" text="未填密钥" />}
            {llmConfig.default_provider === key && <Tag color="blue">全局默认</Tag>}
            {prov.prefer_stream && <Tag color="cyan">流式拼装</Tag>}
            {cbInfo && (
              <Tag color="error" icon={<WarningOutlined />}>
                熔断冷却中({cbInfo.remaining_sec}s)
              </Tag>
            )}
          </Space>
        }
        extra={
          <Button
            size="small"
            icon={<ThunderboltOutlined />}
            loading={testingKey === key}
            onClick={() => handleTestProvider(key)}
          >
            保存并测试
          </Button>
        }
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Row gutter={10} align="middle">
            <Col span={10}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>通道展示简称：</div>
              <Input
                value={prov.label}
                placeholder="如 Monk 中转 / DeepSeek"
                onChange={(e) => updateProviderField(key, 'label', e.target.value)}
              />
            </Col>
            <Col span={8}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>
                <Tooltip title="直连模式会强制忽略系统代理（防 Clash/Surge 导致 DeepSeek 报 503/Errno 54）；自动模式优先直连，建连失败时自动尝试系统代理。">
                  <span>网络代理模式：</span>
                </Tooltip>
              </div>
              <Select
                style={{ width: '100%' }}
                value={prov.proxy_mode || (key === 'deepseek' ? 'direct' : key === 'custom' ? 'auto' : 'system')}
                onChange={(v) => updateProviderField(key, 'proxy_mode', v)}
                options={[
                  { value: 'direct', label: '强制直连（国内推荐）' },
                  { value: 'auto', label: '自动（直连优先）' },
                  { value: 'system', label: '跟随系统代理' },
                  { value: 'custom_proxy', label: '仅走全局代理' },
                ]}
              />
            </Col>
            <Col span={6}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>
                <Tooltip title="Monk 默认强制流式。中转站仍可分入批量线，检测到已知免费或批量模型时拒绝该结果。">
                  <span>流式请求</span>
                </Tooltip>
              </div>
              <Switch
                disabled={/(^|\/)monk(?!-batch)(-|$)/i.test(prov.model || '')}
                checked={Boolean(prov.prefer_stream) || /(^|\/)monk(?!-batch)(-|$)/i.test(prov.model || '')}
                onChange={(v) => updateProviderField(key, 'prefer_stream', v)}
                checkedChildren="开启"
                unCheckedChildren="关闭"
              />
            </Col>
          </Row>

          <div>
            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>API Key（保存后自动脱敏展示）：</div>
            <Input.Password
              placeholder={wb ? "使用本机订阅，无需密钥" : `粘贴 ${prov.label} 的 API Key`}
              disabled={wb}
              value={wb ? "" : prov.api_key}
              onChange={(e) => updateProviderField(key, 'api_key', e.target.value)}
            />
          </div>

          <Row gutter={10}>
            <Col span={13}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>接口地址 (Base URL)：</div>
              <Input
                disabled={wb}
                value={wb ? "本机 Magpie 自动发现" : prov.base_url}
                onChange={(e) => updateProviderField(key, 'base_url', e.target.value)}
              />
            </Col>
            <Col span={11}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>模型名称 (Model，可下拉选或手填)：</div>
              <AutoComplete
                style={{ width: '100%' }}
                value={prov.model}
                options={MODEL_PRESETS[key] || []}
                onChange={(val) => updateProviderField(key, 'model', val)}
                onSelect={(val: string) => {
                  const hit = (MODEL_PRESETS[key] || []).find((m) => m.value === val);
                  updateProviderField(key, 'model', val);
                  if (hit?.price_in !== undefined) updateProviderField(key, 'price_in', hit.price_in);
                  if (hit?.price_out !== undefined) updateProviderField(key, 'price_out', hit.price_out);
                }}
                placeholder="选择或输入官方模型 ID"
              />
            </Col>
          </Row>

          <Row gutter={10}>
            <Col span={12}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>输入单价 (元/百万Token)：</div>
              <InputNumber
                style={{ width: '100%' }}
                step={0.5}
                value={prov.price_in}
                onChange={(v) => updateProviderField(key, 'price_in', v ?? 0)}
              />
            </Col>
            <Col span={12}>
              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>输出单价 (元/百万Token)：</div>
              <InputNumber
                style={{ width: '100%' }}
                step={0.5}
                value={prov.price_out}
                onChange={(v) => updateProviderField(key, 'price_out', v ?? 0)}
              />
            </Col>
          </Row>
        </Space>
      </Card>
    </Col>
    );
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card bodyStyle={{ padding: '16px 20px' }}>
        <Row justify="space-between" align="middle">
          <Col>
            <Title level={4} style={{ margin: 0 }}>
              系统设置与运行状态中心
            </Title>
            <Text type="secondary" style={{ fontSize: 13 }}>
              所有模型密钥、预算与同步控制均在此网页完成，保存在本机 SQLite 数据库中，绝不上传第三方。
            </Text>
          </Col>
          <Col>
            <Space>
              <Button icon={<CloudSyncOutlined />} type="primary" ghost onClick={handleManualSync}>
                立即执行盘后同步
              </Button>
              <Button onClick={loadAll} loading={loading}>
                刷新状态
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      {loadError && (
        <Alert
          type="warning"
          showIcon
          message="部分系统设置接口加载波动"
          description={loadError}
          action={
            <Button size="small" type="primary" onClick={loadAll} loading={loading}>
              重试加载
            </Button>
          }
        />
      )}

      <Tabs
        defaultActiveKey="llm"
        items={[
          {
            key: 'llm',
            label: (
              <span>
                <ApiOutlined /> AI 模型与月度预算配置
              </span>
            ),
            children: llmConfig && (
              <Space direction="vertical" size={16} style={{ width: '100%' }}>
                {/(^|\/)monk(?!-batch)(-|$)/i.test(llmConfig.providers?.custom?.model || '') && (
                  <div style={{padding:12,background:'#fff8e7',color:'#714500'}}>Monk 中转站可能将自动任务分到批量线。智能模式下，未单独保存规则的盘中催化、晨间资讯等轻任务优先走本机 Gemini 订阅。已保存的任务规则仍生效，请以调度表为准。</div>
                )}
                <AIChannels providers={llmConfig.providers} />
                {/* 卡片 1：全局模型策略与月度预算保护 */}
                <Card
                  title="全局模型策略与月度费用保护"
                  extra={
                    <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSaveLLM}>
                      保存全部 AI 配置
                    </Button>
                  }
                >
                  <Row gutter={[24, 16]} align="middle">
                    <Col xs={24} md={8}>
                      <Statistic
                        title={`${usage?.month || '本月'} AI 累计花费 / 月度上限`}
                        value={usage?.month_cost_cny ?? 0}
                        precision={3}
                        prefix="¥"
                        suffix={`/ ¥${llmConfig.monthly_budget}`}
                      />
                      <Progress
                        percent={usage?.budget_used_pct ?? 0}
                        status={(usage?.budget_used_pct || 0) >= 95 ? 'exception' : 'active'}
                      />
                      <Space wrap size={6}>
                        <Text type="secondary" style={{ fontSize: 12 }}>
                          本月已调用 {usage?.month_calls ?? 0} 次（成功 {usage?.month_ok_calls ?? 0} 次），达上限自动熔断。
                        </Text>
                        {(usage?.prompt_cache?.saved_calls || 0) > 0 && (
                          <Tag color="success">
                            本地 Prompt 缓存省 {usage.prompt_cache.saved_calls} 次（约 ¥{usage.prompt_cache.saved_cost_cny}）
                          </Tag>
                        )}
                        {(usage?.month_downgraded_calls || 0) > 0 && (
                          <Tag color="warning" icon={<WarningOutlined />}>
                            本月检测到 {usage.month_downgraded_calls} 次免费模型降级
                          </Tag>
                        )}
                      </Space>
                    </Col>

                    <Col xs={24} md={16}>
                      <Form layout="vertical">
                        <Row gutter={16}>
                          <Col xs={24} sm={8}>
                            <Form.Item label="全局默认 AI 模型通道" style={{ marginBottom: 12 }}>
                              <Select
                                value={llmConfig.default_provider}
                                onChange={(v) => setLlmConfig({ ...llmConfig, default_provider: v })}
                                options={providerSelectOptions}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="繁忙 / 故障 / 降级自动兜底通道" style={{ marginBottom: 12 }}>
                              <Select
                                value={llmConfig.fallback_provider || 'auto'}
                                onChange={(v) => setLlmConfig({ ...llmConfig, fallback_provider: v })}
                                options={[
                                  { value: 'auto', label: '自动切换（推荐 · 切其他已配通道）' },
                                  { value: 'none', label: '关闭兜底（仅重试主通道）' },
                                  ...providerSelectOptions,
                                ]}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="每月预算上限（人民币 元）" style={{ marginBottom: 12 }}>
                              <InputNumber
                                style={{ width: '100%' }}
                                min={1}
                                max={5000}
                                value={llmConfig.monthly_budget}
                                onChange={(v) => setLlmConfig({ ...llmConfig, monthly_budget: v || 150 })}
                              />
                            </Form.Item>
                          </Col>

                          <Col xs={12} sm={8}>
                            <Form.Item
                              label={
                                <Tooltip title="当自定义中转站返回 :free / monk-batch / muse-ember 等免费降级模型时，自动丢弃该次弱模型输出并切换至备用通道。">
                                  <span>遇 :free 降级自动切备用</span>
                                </Tooltip>
                              }
                              style={{ marginBottom: 0 }}
                            >
                              <Switch
                                checked={llmConfig.auto_fallback_on_free !== false}
                                onChange={(v) => setLlmConfig({ ...llmConfig, auto_fallback_on_free: v })}
                                checkedChildren="开启"
                                unCheckedChildren="关闭"
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={12} sm={6}>
                            <Form.Item label="盘后 15:35 自动复盘" style={{ marginBottom: 0 }}>
                              <Switch
                                checked={llmConfig.auto_review_ai}
                                onChange={(v) => setLlmConfig({ ...llmConfig, auto_review_ai: v })}
                                checkedChildren="开启"
                                unCheckedChildren="关闭"
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={10}>
                            <Form.Item label="网络代理（直连海外模型时选填）" style={{ marginBottom: 0 }}>
                              <Input
                                placeholder="如 http://127.0.0.1:7890，直连国内留空"
                                value={llmConfig.proxy}
                                onChange={(e) => setLlmConfig({ ...llmConfig, proxy: e.target.value })}
                              />
                            </Form.Item>
                          </Col>
                        </Row>
                      </Form>
                    </Col>
                  </Row>
                </Card>

                {/* 卡片 2：四大工作台模块路由（冷热分流） */}
                <Card
                  size="small"
                  title="四大工作台模块专用路由（与左侧导航一一对应）"
                  extra={
                    <Button size="small" onClick={handleApplyHotColdSplit}>
                      一键填入推荐冷热分流
                    </Button>
                  }
                >
                  <Row gutter={[14, 14]}>
                    {WORKBENCH_MODULES.map((mod) => (
                      <Col xs={24} sm={12} lg={6} key={mod.key}>
                        <div
                          style={{
                            border: '1px solid #f0f0f0',
                            borderRadius: 8,
                            padding: '12px 14px',
                            background: '#fafafa',
                            height: '100%',
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                            <Text strong>{mod.title}</Text>
                            <Tag color="geekblue" style={{ marginRight: 0 }}>
                              {mod.badge}
                            </Tag>
                          </div>
                          <div style={{ fontSize: 12, color: '#64748b', minHeight: 36, marginBottom: 8 }}>
                            {mod.tip}
                          </div>
                          <Select
                            style={{ width: '100%' }}
                            allowClear
                            placeholder="跟随全局默认"
                            value={llmConfig.scene_models?.[mod.key] || undefined}
                            onChange={(v) =>
                              setLlmConfig({
                                ...llmConfig,
                                scene_models: { ...llmConfig.scene_models, [mod.key]: v || '' },
                              })
                            }
                            options={providerSelectOptions}
                          />
                        </div>
                      </Col>
                    ))}
                  </Row>
                </Card>

                {/* 卡片 3：模型通道配置（已配置置顶，未配置折叠） */}
                <Card size="small" title={`已配置模型通道（${configuredProviders.length} 个可用）`}>
                  {configuredProviders.length > 0 ? (
                    <Row gutter={[16, 16]}>{configuredProviders.map(renderProviderCard)}</Row>
                  ) : (
                    <Alert
                      type="warning"
                      showIcon
                      message="尚未配置任何模型的 API Key，请展开下方通道填写密钥并测试连通性。"
                    />
                  )}

                  {unconfiguredProviders.length > 0 && (
                    <Collapse
                      style={{ marginTop: 16 }}
                      items={[
                        {
                          key: 'unconfigured',
                          label: `展开配置其他备用模型通道（${unconfiguredProviders.length} 个未填写密钥）`,
                          children: <Row gutter={[16, 16]}>{unconfiguredProviders.map(renderProviderCard)}</Row>,
                        },
                      ]}
                    />
                  )}
                </Card>

                {/* 卡片 4：AI 调用与费用审计明细（含四模块汇总 + 降级标黄） */}
                <Card title="近期 AI 调用与费用审计明细" size="small">
                  {Array.isArray(usage?.by_module) && usage.by_module.length > 0 && (
                    <Row gutter={[10, 10]} style={{ marginBottom: 14 }}>
                      {usage.by_module.map((m: any) => (
                        <Col xs={12} sm={8} md={6} lg={4} key={m.module}>
                          <div
                            style={{
                              border: '1px solid #f0f0f0',
                              borderRadius: 6,
                              padding: '8px 10px',
                              background: '#fafafa',
                            }}
                          >
                            <div style={{ fontSize: 12, color: '#64748b' }}>{m.label}</div>
                            <div style={{ fontWeight: 600, fontSize: 14, marginTop: 2 }}>
                              {m.calls} 次 · ¥{m.cost_cny}
                            </div>
                            {m.downgraded_calls > 0 && (
                              <Tag color="warning" style={{ marginTop: 4, fontSize: 11 }}>
                                降级 {m.downgraded_calls} 次
                              </Tag>
                            )}
                          </div>
                        </Col>
                      ))}
                    </Row>
                  )}

                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 8 }}
                    dataSource={usage?.recent_logs || []}
                    columns={[
                      { title: '时间', dataIndex: 'ts', width: 170 },
                      { title: '业务场景', dataIndex: 'scene' },
                      {
                        title: '通道 / 实际返回模型',
                        render: (_: any, r: any) => (
                          <Space size={4} wrap>
                            <span>{`${r.provider} / ${r.model}`}</span>
                            {r.is_downgraded && (
                              <Tag color="warning" icon={<WarningOutlined />}>
                                免费降级
                              </Tag>
                            )}
                          </Space>
                        ),
                      },
                      { title: '输入/输出 Token', render: (_: any, r: any) => `${r.prompt_tokens} / ${r.completion_tokens}` },
                      { title: '估算费用(元)', dataIndex: 'cost_cny', render: (v: number) => `¥${v}` },
                      {
                        title: '状态',
                        dataIndex: 'ok',
                        render: (ok: boolean, r: any) =>
                          ok ? <Tag color="success">成功</Tag> : <Tag color="error" title={r.error}>失败：{r.error?.slice(0, 28)}</Tag>,
                      },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
          {
            key: 'system',
            label: (
              <span>
                <DatabaseOutlined /> 数据源健康、定时任务与磁盘空间
              </span>
            ),
            children: sysStatus && (
              <Space direction="vertical" size={16} style={{ width: '100%' }}>
                {/* 数据平台 Cookie 配置 */}
                <Card
                  size="small"
                  title={
                    <Space wrap>
                      <span>平台热榜 Cookie 配置（同花顺 / 雪球）</span>
                      {cookieInfo?.ths_hot_configured ? (
                        <Tag color="success">同花顺已配置（{cookieInfo.ths_hot_preview}）</Tag>
                      ) : (
                        <Tag color="default">同花顺未配置</Tag>
                      )}
                      {cookieInfo?.xq_hot_configured ? (
                        <Tag color="success">雪球已配置（{cookieInfo.xq_hot_preview}）</Tag>
                      ) : (
                        <Tag color="default">雪球未配置</Tag>
                      )}
                    </Space>
                  }
                  extra={
                    <Button size="small" type="primary" icon={<SaveOutlined />} loading={savingCookie} onClick={handleSaveCookie}>
                      保存 Cookie
                    </Button>
                  }
                >
                  <Space direction="vertical" size={8} style={{ width: '100%' }}>
                    <Input.Password
                      placeholder="粘贴新的同花顺 Cookie（已保存于本地 SQLite，仅需更换时填写）"
                      value={thsCookieInput}
                      onChange={(e) => setThsCookieInput(e.target.value)}
                    />
                    <Input.Password
                      placeholder="粘贴新的雪球 Cookie（已保存于本地 SQLite，仅需更换时填写）"
                      value={xqCookieInput}
                      onChange={(e) => setXqCookieInput(e.target.value)}
                    />
                  </Space>
                </Card>

                {/* 存储空间监控 */}
                <Card
                  title="本地轻量存储占用监控（SQLite + DuckDB）"
                  extra={
                    <Button icon={<ClearOutlined />} onClick={handleClearCache}>
                      清理临时行情缓存
                    </Button>
                  }
                >
                  <Row gutter={[16, 16]}>
                    <Col xs={12} sm={6}>
                      <Statistic title="数据总目录占用" value={sysStatus.storage?.total_data_mb ?? 0} suffix="MB" />
                    </Col>
                    <Col xs={12} sm={6}>
                      <Statistic title="DuckDB 时序库" value={sysStatus.storage?.duckdb_mb ?? 0} suffix="MB" />
                    </Col>
                    <Col xs={12} sm={6}>
                      <Statistic title="已入库 K 线记录" value={sysStatus.storage?.daily_bars_count ?? 0} suffix="条" />
                    </Col>
                    <Col xs={12} sm={6}>
                      <Statistic title="股票拼音索引库" value={sysStatus.storage?.stocks_count ?? 0} suffix="只" />
                    </Col>
                  </Row>
                </Card>

                {/* 定时调度与任务日志 */}
                <Card
                  title={
                    <Space>
                      <span>盘后自动同步任务（交易日 15:35 自动执行，非交易日跳过）</span>
                      {sysStatus.scheduler?.scheduler_running ? (
                        <Tag color="success">调度器运行中</Tag>
                      ) : (
                        <Tag color="error">未运行</Tag>
                      )}
                    </Space>
                  }
                  extra={
                    <Button
                      type="primary"
                      icon={<CloudSyncOutlined />}
                      loading={sysStatus.scheduler?.sync_in_progress}
                      onClick={handleManualSync}
                    >
                      手动立即同步
                    </Button>
                  }
                >
                  {(sysStatus.scheduler?.jobs || []).map((j: any) => (
                    <Alert
                      key={j.id}
                      type="info"
                      showIcon
                      style={{ marginBottom: 12 }}
                      message={`下次自动盘后同步计划时间：${j.next_run_time || '--'}`}
                    />
                  ))}
                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 8 }}
                    dataSource={sysStatus.scheduler?.logs || []}
                    columns={[
                      { title: '任务名称', dataIndex: 'task', width: 170 },
                      { title: '开始时间', dataIndex: 'started_at', width: 170 },
                      { title: '完成时间', dataIndex: 'finished_at', width: 170 },
                      {
                        title: '状态',
                        dataIndex: 'status',
                        width: 100,
                        render: (st: string) => {
                          const cmap: Record<string, string> = {
                            success: 'success',
                            running: 'processing',
                            skipped: 'default',
                            failed: 'error',
                          };
                          return <Tag color={cmap[st] || 'default'}>{st}</Tag>;
                        },
                      },
                      { title: '执行摘要', dataIndex: 'message' },
                    ]}
                  />
                </Card>

                {/* AKShare 子接口健康表 */}
                <Card
                  title={
                    <Space>
                      <span>数据源各子接口实时健康度</span>
                      {sysStatus.datasource?.push2_cooldown_seconds > 0 && (
                        <Tag color="warning">
                          东财 push2 限流保护中（剩余 {sysStatus.datasource.push2_cooldown_seconds} 秒，已自动切换腾讯/新浪备用源）
                        </Tag>
                      )}
                    </Space>
                  }
                >
                  <Table
                    size="small"
                    rowKey="name"
                    pagination={false}
                    dataSource={ifaceEntries}
                    locale={{ emptyText: '启动后访问任意页面即会自动记录数据源调用状态' }}
                    columns={[
                      { title: '数据子接口', dataIndex: 'name' },
                      {
                        title: '最近状态',
                        dataIndex: 'last_ok',
                        render: (ok: boolean) => (ok ? <Tag color="success">正常</Tag> : <Tag color="warning">已降级备用源</Tag>),
                      },
                      { title: '成功次数', dataIndex: 'ok' },
                      { title: '失败次数', dataIndex: 'fail' },
                      { title: '最近耗时(秒)', dataIndex: 'last_cost' },
                      { title: '最近调用时间', dataIndex: 'last_time' },
                      { title: '错误摘要', dataIndex: 'last_error', ellipsis: true },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
        ]}
      />
    </Space>
  );
};
