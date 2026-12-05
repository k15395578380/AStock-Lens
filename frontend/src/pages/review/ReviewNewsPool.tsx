import React, { useEffect, useState } from 'react';
import { Button, Card, Select, Space, Spin, Table, Tag, Typography, message } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { apiFetch } from '../../api';

const { Text } = Typography;

export const ReviewNewsPool: React.FC = () => {
  const [newsLoading, setNewsLoading] = useState(false);
  const [newsPolling, setNewsPolling] = useState(false);
  const [newsData, setNewsData] = useState<any>(null);
  const [newsSource, setNewsSource] = useState<string>('');
  const [newsLevel, setNewsLevel] = useState<string>('all');

  const loadNews = async (src = newsSource, lvl = newsLevel) => {
    setNewsLoading(true);
    try {
      const qs = new URLSearchParams({ limit: '60' });
      if (src) qs.set('source_name', src);
      if (lvl && lvl !== 'all') qs.set('level', lvl);
      const res = await apiFetch(`/api/news?${qs.toString()}`);
      setNewsData(res);
    } catch (e: any) {
      message.warning(e.message || '加载快讯池失败');
    } finally {
      setNewsLoading(false);
    }
  };

  const handlePollNews = async () => {
    setNewsPolling(true);
    try {
      const res = await apiFetch('/api/news/poll', { method: 'POST' });
      message.success(`已同步最新快讯，新增 ${res.telegraph_inserted || 0} 条`);
      await loadNews(newsSource, newsLevel);
    } catch (e: any) {
      message.warning(e.message || '拉取快讯失败');
    } finally {
      setNewsPolling(false);
    }
  };

  useEffect(() => {
    loadNews();
  }, []);

  return (
    <Card
      size="small"
      title="多源快讯与政策催化池"
      extra={
        <Space wrap>
          <Select
            size="small"
            style={{ width: 130 }}
            value={newsSource}
            onChange={(v) => {
              setNewsSource(v);
              loadNews(v, newsLevel);
            }}
            options={[
              { value: '', label: '全部消息源' },
              { value: '财联社电报', label: '财联社电报' },
              { value: '东方财富快讯', label: '东方财富快讯' },
              { value: '同花顺快讯', label: '同花顺快讯' },
              { value: '央视要闻(官方)', label: '央视要闻(官方)' },
            ]}
          />
          <Select
            size="small"
            style={{ width: 110 }}
            value={newsLevel}
            onChange={(v) => {
              setNewsLevel(v);
              loadNews(newsSource, v);
            }}
            options={[
              { value: 'all', label: '全部级别' },
              { value: 'P1', label: 'P1 重点' },
              { value: 'P2', label: 'P2 常规' },
            ]}
          />
          <Button size="small" icon={<ThunderboltOutlined />} loading={newsPolling} onClick={handlePollNews}>
            立即拉取最新快讯
          </Button>
        </Space>
      }
    >
      {newsLoading && !newsData ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}>
          <Spin tip="加载快讯中..." />
        </div>
      ) : (
        <Table
          size="small"
          rowKey="id"
          pagination={{ pageSize: 15 }}
          dataSource={newsData?.items || []}
          columns={[
            {
              title: '时间',
              dataIndex: 'pub_time',
              width: 145,
              render: (t: string) => <Text type="secondary" style={{ fontSize: 12 }}>{(t || '').slice(0, 16)}</Text>,
            },
            {
              title: '来源',
              dataIndex: 'source',
              width: 115,
              render: (s: string) => <Tag color="blue">{s}</Tag>,
            },
            {
              title: '级别/情绪',
              width: 110,
              render: (_: any, r: any) => (
                <Space size={4}>
                  <Tag color={r.level === 'P1' ? 'red' : r.level === 'P2' ? 'orange' : 'default'}>{r.level}</Tag>
                  <Tag color={r.sentiment === '利好' ? 'red' : r.sentiment === '利空' ? 'green' : 'blue'}>{r.sentiment}</Tag>
                </Space>
              ),
            },
            {
              title: '标题与内容',
              render: (_: any, r: any) => (
                <div>
                  <div style={{ fontWeight: 600 }}>{r.title}</div>
                  {r.content && r.content !== r.title && (
                    <div style={{ fontSize: 12, color: '#64748b', marginTop: 2 }}>{r.content.slice(0, 160)}</div>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
    </Card>
  );
};
