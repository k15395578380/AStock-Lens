import React, { useState } from 'react';
import { Button, Card, Checkbox, Divider, Input, Radio, Space, Tag, Typography, message } from 'antd';
import { FileTextOutlined, RobotOutlined, SearchOutlined } from '@ant-design/icons';
import { apiFetch } from '../../api';

const { Text } = Typography;

interface MorningNewsPoolProps {
  newsList: any[];
  selectedNewsIds: number[];
  onChangeSelectedIds: (ids: number[]) => void;
  customFocus: string;
  onChangeCustomFocus: (val: string) => void;
  aiLoading: boolean;
  onGenerateAI: () => void;
  onReloadNews: () => Promise<void>;
}

export const MorningNewsPool: React.FC<MorningNewsPoolProps> = ({
  newsList,
  selectedNewsIds,
  onChangeSelectedIds,
  customFocus,
  onChangeCustomFocus,
  aiLoading,
  onGenerateAI,
  onReloadNews,
}) => {
  const [searchKw, setSearchKw] = useState<string>('');
  const [searching, setSearching] = useState<boolean>(false);
  const [showCustomAdd, setShowCustomAdd] = useState<boolean>(false);
  const [addMode, setAddMode] = useState<'manual' | 'distill'>('distill');
  const [customHeadline, setCustomHeadline] = useState<string>('');
  const [customDetail, setCustomDetail] = useState<string>('');
  const [customSource, setCustomSource] = useState<string>('外媒快讯');
  const [longMemoText, setLongMemoText] = useState<string>('');
  const [memoSource, setMemoSource] = useState<string>('纪要/研报脱水');
  const [addingCustom, setAddingCustom] = useState<boolean>(false);

  const handleSearchAndPolish = async () => {
    const kw = searchKw.trim();
    if (!kw) {
      message.warning('请输入要联网搜索的新闻关键词（如：美联储、英伟达、以旧换新）');
      return;
    }
    setSearching(true);
    try {
      const res = await apiFetch('/api/morning-brief/search-news', {
        method: 'POST',
        body: JSON.stringify({ keyword: kw, add_to_card: true }),
      });
      if (!res?.ok) {
        message.warning(res?.message || `未检索到与「${kw}」相关的实时新闻`);
        return;
      }
      setSearchKw('');
      await onReloadNews();
      message.success(`已检索并由 ${res.model || 'AI'} 润色加入对客长卡`);
    } catch (e: any) {
      message.error(e.message || '实时联网搜索失败');
    } finally {
      setSearching(false);
    }
  };

  const handleAddCustomNews = async () => {
    if (!customHeadline.trim() && !customDetail.trim()) {
      message.warning('请填写自备线索标题或具体内容');
      return;
    }
    setAddingCustom(true);
    try {
      await apiFetch('/api/morning-brief/custom-news', {
        method: 'POST',
        body: JSON.stringify({
          headline: customHeadline.trim(),
          detail: customDetail.trim(),
          source: customSource.trim() || '手工补充线索',
        }),
      });
      setCustomHeadline('');
      setCustomDetail('');
      setShowCustomAdd(false);
      await onReloadNews();
      message.success('已补充自备线索并默认勾选，可直接生成话术或导出长图');
    } catch (e: any) {
      message.error(e.message || '补充线索失败');
    } finally {
      setAddingCustom(false);
    }
  };

  const handleDistillMemo = async () => {
    const raw = longMemoText.trim();
    if (raw.length < 25) {
      message.warning('请粘贴至少 25 字的电话会纪要、研报段落或微信长消息');
      return;
    }
    setAddingCustom(true);
    try {
      const res = await apiFetch('/api/morning-brief/distill-memo', {
        method: 'POST',
        body: JSON.stringify({
          raw_text: raw,
          source: memoSource.trim() || '纪要/研报脱水',
        }),
      });
      setLongMemoText('');
      setShowCustomAdd(false);
      if (res?.viewpoint_hint && !customFocus.trim()) {
        onChangeCustomFocus(res.viewpoint_hint);
      }
      await onReloadNews();
      const cnt = res?.added_count || 1;
      message.success(
        `已由 ${res?.model || 'AI'} 自动去噪并拆分入池 ${cnt} 条合规资讯` +
          (res?.viewpoint_hint ? '（已提取定调建议填入下方）' : '')
      );
    } catch (e: any) {
      message.error(e.message || '长文 AI 脱水失败');
    } finally {
      setAddingCustom(false);
    }
  };

  return (
    <Card
      size="small"
      title={`② 昨夜今晨核心资讯池（共 ${newsList.length} 条 · 可滚动勾选）`}
      extra={
        <Space size={6}>
          <Button size="small" type="link" style={{ padding: 0 }} onClick={() => onChangeSelectedIds(newsList.slice(0, 5).map((x) => x.id))}>
            仅前5条
          </Button>
          <Button size="small" type="link" style={{ padding: 0 }} onClick={() => onChangeSelectedIds([])}>
            清空
          </Button>
          <Button size="small" type="link" style={{ padding: 0 }} onClick={() => setShowCustomAdd(!showCustomAdd)}>
            {showCustomAdd ? '收起补充' : '+ 整篇早报/纪要脱水'}
          </Button>
          <Text type="secondary" style={{ fontSize: 12 }}>已选 {selectedNewsIds.length}</Text>
        </Space>
      }
    >
      {/* 关键词实时联网搜索 + AI 润色加入长卡 */}
      <div style={{ marginBottom: 10 }}>
        <Input.Search
          size="small"
          placeholder="输入关键词实时联网搜新闻，AI 润色后自动加入对客长卡..."
          value={searchKw}
          onChange={(e) => setSearchKw(e.target.value)}
          onSearch={handleSearchAndPolish}
          loading={searching}
          enterButton={
            <Button type="primary" size="small" icon={<SearchOutlined />} loading={searching}>
              联网搜并润色加入
            </Button>
          }
        />
      </div>

      {showCustomAdd && (
        <div style={{ background: '#f8fafc', border: '1px solid #cbd5e1', borderRadius: 6, padding: 10, marginBottom: 10 }}>
          <Space direction="vertical" size={8} style={{ width: '100%' }}>
            <Radio.Group
              size="small"
              value={addMode}
              onChange={(e) => setAddMode(e.target.value)}
              optionType="button"
              options={[
                { label: '📋 粘贴整篇早报/纪要 AI 拆条脱水', value: 'distill' },
                { label: '✍️ 手工录入短线索', value: 'manual' },
              ]}
            />
            {addMode === 'distill' ? (
              <>
                <Input.TextArea
                  rows={4}
                  size="small"
                  placeholder="直接粘贴整篇公众号早报（如老虎抢先报）、电话会纪要或研报长文，AI 自动去广告/个股代码/喊单口吻，智能拆分为多条合规资讯入池并提取盘前定调..."
                  value={longMemoText}
                  onChange={(e) => setLongMemoText(e.target.value)}
                />
                <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                  <Input
                    size="small"
                    addonBefore="署名来源"
                    value={memoSource}
                    onChange={(e) => setMemoSource(e.target.value)}
                    style={{ width: 195 }}
                  />
                  <Button size="small" type="primary" icon={<FileTextOutlined />} loading={addingCustom} onClick={handleDistillMemo}>
                    一键拆条脱水入池
                  </Button>
                </Space>
              </>
            ) : (
              <>
                <Input
                  size="small"
                  placeholder="线索标题（如：重要宏观会议或政策动向）"
                  value={customHeadline}
                  onChange={(e) => setCustomHeadline(e.target.value)}
                />
                <Input.TextArea
                  rows={2}
                  size="small"
                  placeholder="具体内容/数据（选填，不填则默认用标题）"
                  value={customDetail}
                  onChange={(e) => setCustomDetail(e.target.value)}
                />
                <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                  <Input
                    size="small"
                    addonBefore="来源"
                    value={customSource}
                    onChange={(e) => setCustomSource(e.target.value)}
                    style={{ width: 170 }}
                  />
                  <Button size="small" type="primary" loading={addingCustom} onClick={handleAddCustomNews}>
                    加入勾选列表
                  </Button>
                </Space>
              </>
            )}
          </Space>
        </div>
      )}

      {/* 30 条可滚动勾选区域 */}
      <div style={{ maxHeight: 440, overflowY: 'auto', paddingRight: 4, display: 'flex', flexDirection: 'column', gap: 7 }}>
        {newsList.map((n: any) => {
          const checked = selectedNewsIds.includes(n.id);
          return (
            <div
              key={n.id}
              style={{
                padding: '6px 10px',
                borderRadius: 6,
                background: checked ? '#f0f7ff' : '#fafafa',
                border: `1px solid ${checked ? '#91caff' : '#f0f0f0'}`,
                fontSize: 12.5,
              }}
            >
              <Checkbox
                checked={checked}
                onChange={(e) => {
                  if (e.target.checked) {
                    onChangeSelectedIds([...selectedNewsIds, n.id]);
                  } else {
                    onChangeSelectedIds(selectedNewsIds.filter((x) => x !== n.id));
                  }
                }}
              >
                <Tag color={n.level === 'P1' ? 'error' : n.level === 'P2' ? 'warning' : 'default'} style={{ fontSize: 11 }}>
                  {n.level}
                </Tag>
                {n.focus_category && (
                  <Tag color="geekblue" style={{ fontSize: 11 }}>
                    {n.focus_category}
                  </Tag>
                )}
                <Tag
                  bordered={false}
                  color={n.sentiment === '利好' ? 'red' : n.sentiment === '利空' ? 'green' : 'blue'}
                  style={{ fontSize: 11 }}
                >
                  {n.sentiment || '中性'}
                </Tag>
                <span>{n.headline}</span>
                {n.watchpoint && (
                  <div style={{ fontSize: 11.5, color: '#b45309', marginTop: 2 }}>
                    👀 盘前观察：{n.watchpoint}
                  </div>
                )}
                {(n.pub_time || n.source) && (
                  <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>
                    {n.pub_time ? n.pub_time.slice(0, 16) : ''}
                    {n.pub_time && n.source ? ' · ' : ''}
                    {n.source || ''}
                  </div>
                )}
              </Checkbox>
            </div>
          );
        })}
      </div>

      <Divider style={{ margin: '12px 0' }} />
      <Space direction="vertical" size={8} style={{ width: '100%' }}>
        <Input
          placeholder="今日一句话定调（选填，如：昨日中位数大跌但未出恐慌盘，今天先看早盘承接不急着追高）"
          value={customFocus}
          onChange={(e) => onChangeCustomFocus(e.target.value)}
        />
        <Button type="primary" block icon={<RobotOutlined />} loading={aiLoading} onClick={onGenerateAI}>
          基于勾选资讯与定调 · AI 同步生成晨报与盘面定调观察
        </Button>
      </Space>
    </Card>
  );
};
