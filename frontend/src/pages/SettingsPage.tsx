import React, { useEffect, useState } from 'react';
import {
  Alert,
  AutoComplete,
  Badge,
  Button,
  Card,
  Col,
  Divider,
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
} from '@ant-design/icons';
import { apiFetch } from '../api';

const { Title, Text } = Typography;

const MODEL_PRESETS: Record<string, { value: string; label: string; price_in?: number; price_out?: number }[]> = {
  deepseek: [
    { value: 'deepseek-flash', label: 'deepseek-flash（高速高性价比 · 推荐）', price_in: 2.1, price_out: 8.5 },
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

  const loadAll = async () => {
    setLoading(true);
    try {
      const [llmRes, sysRes, ckRes] = await Promise.all([
        apiFetch('/api/settings/llm'),
        apiFetch('/api/system/status'),
        apiFetch('/api/settings/cookies'),
      ]);
      setLlmConfig(llmRes.config);
      setUsage(llmRes.usage);
      setSysStatus(sysRes);
      setCookieInfo(ckRes);
    } catch (e: any) {
      message.error(e.message || '读取系统设置失败');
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

  const handleTestProvider = async (provKey: string) => {
    setTestingKey(provKey);
    try {
      // 先自动保存当前填写的 Key 再测试，避免用户忘记先点保存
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
  const ifaceEntries = Object.entries(sysStatus?.datasource?.interfaces || {}).map(([name, info]: [string, any]) => ({
    name,
    ...info,
  }));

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
                {/* 预算与全局路由卡片 */}
                <Card
                  title="全局默认模型与月度费用保护"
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
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        本月已调用 {usage?.month_calls ?? 0} 次（成功 {usage?.month_ok_calls ?? 0} 次），达上限自动熔断不超支。
                      </Text>
                    </Col>

                    <Col xs={24} md={16}>
                      <Form layout="vertical">
                        <Row gutter={16}>
                          <Col xs={24} sm={8}>
                            <Form.Item label="全局默认 AI 模型通道">
                              <Select
                                value={llmConfig.default_provider}
                                onChange={(v) => setLlmConfig({ ...llmConfig, default_provider: v })}
                                options={providerEntries.map(([k, v]) => ({
                                  value: k,
                                  label: `${v.label}${v.has_key ? ' (已填Key)' : ''}`,
                                }))}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="每月预算上限（人民币 元）">
                              <InputNumber
                                style={{ width: '100%' }}
                                min={1}
                                max={5000}
                                value={llmConfig.monthly_budget}
                                onChange={(v) => setLlmConfig({ ...llmConfig, monthly_budget: v || 150 })}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="盘后 15:35 自动生成 AI 复盘">
                              <Switch
                                checked={llmConfig.auto_review_ai}
                                onChange={(v) => setLlmConfig({ ...llmConfig, auto_review_ai: v })}
                                checkedChildren="开启"
                                unCheckedChildren="关闭"
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="盘后复盘专用模型（留空跟随默认）">
                              <Select
                                allowClear
                                placeholder="跟随全局默认"
                                value={llmConfig.scene_models?.market_review || undefined}
                                onChange={(v) =>
                                  setLlmConfig({
                                    ...llmConfig,
                                    scene_models: { ...llmConfig.scene_models, market_review: v || '' },
                                  })
                                }
                                options={providerEntries.map(([k, v]) => ({ value: k, label: v.label }))}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="个股五维专用模型（留空跟随默认）">
                              <Select
                                allowClear
                                placeholder="跟随全局默认"
                                value={llmConfig.scene_models?.stock_analysis || undefined}
                                onChange={(v) =>
                                  setLlmConfig({
                                    ...llmConfig,
                                    scene_models: { ...llmConfig.scene_models, stock_analysis: v || '' },
                                  })
                                }
                                options={providerEntries.map(([k, v]) => ({ value: k, label: v.label }))}
                              />
                            </Form.Item>
                          </Col>
                          <Col xs={24} sm={8}>
                            <Form.Item label="网络代理（仅直连海外 Claude/GPT/Gemini 时选填）">
                              <Input
                                placeholder="如 http://127.0.0.1:7890，DeepSeek 留空即可"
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

                {/* 各家大模型 Key 配置卡片 */}
                <Row gutter={[16, 16]}>
                  {providerEntries.map(([key, prov]) => (
                    <Col xs={24} lg={12} key={key}>
                      <Card
                        size="small"
                        title={
                          <Space>
                            <b>{prov.label}</b>
                            {prov.has_key ? <Badge status="success" text="已配置密钥" /> : <Badge status="default" text="未填写密钥" />}
                            {llmConfig.default_provider === key && <Tag color="blue">当前默认</Tag>}
                          </Space>
                        }
                        extra={
                          <Button
                            size="small"
                            icon={<ThunderboltOutlined />}
                            loading={testingKey === key}
                            onClick={() => handleTestProvider(key)}
                          >
                            保存并测试连接
                          </Button>
                        }
                      >
                        <Space direction="vertical" size={10} style={{ width: '100%' }}>
                          <div>
                            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>API Key（保存后自动脱敏展示）：</div>
                            <Input.Password
                              placeholder={`粘贴 ${prov.label} 的 API Key`}
                              value={prov.api_key}
                              onChange={(e) => updateProviderField(key, 'api_key', e.target.value)}
                            />
                          </div>
                          <Row gutter={10}>
                            <Col span={13}>
                              <div style={{ fontSize: 12, color: '#64748b', marginBottom: 3 }}>接口地址 (Base URL)：</div>
                              <Input
                                value={prov.base_url}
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
                  ))}
                </Row>

                {/* AI 调用计费明细 */}
                <Card title="近期 AI 调用与费用审计明细" size="small">
                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 8 }}
                    dataSource={usage?.recent_logs || []}
                    columns={[
                      { title: '时间', dataIndex: 'ts', width: 170 },
                      { title: '业务场景', dataIndex: 'scene' },
                      { title: '通道/模型', render: (_: any, r: any) => `${r.provider} / ${r.model}` },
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
