import { validateExport } from '../../utils/cardExport';
import React, { useState } from 'react';
import { Alert, Badge, Button, Drawer, Empty, Space, Tag, Tooltip, Typography, message } from 'antd';
import {
  AuditOutlined,
  CheckCircleOutlined,
  CopyOutlined,
  DatabaseOutlined,
  FunctionOutlined,
} from '@ant-design/icons';

const { Text } = Typography;

export interface FactTraceItem {
  metric: string;
  value: string;
  formula: string;
  source: string;
  as_of: string;
}

interface FactTraceDrawerProps {
  factTrace: FactTraceItem[];
  dateStr?: string;
  generatedAt?: string;
  watchdog?: any;
}

export const FactTraceDrawer: React.FC<FactTraceDrawerProps> = ({
  factTrace,
  dateStr,
  generatedAt,
  watchdog,
}) => {
  const [open, setOpen] = useState(false);
  const items = Array.isArray(factTrace) ? factTrace : [];

  const handleCopyAudit = async () => {
    if (!items.length) return;
    const lines = [
      `【AStock Lens 数据验真留痕｜${dateStr || '--'}】`,
      ...items.map(
        (it, i) =>
          `${i + 1}. ${it.metric}：${it.value}\n   公式：${it.formula}\n   出处：${it.source}（${it.as_of || dateStr || '--'}）`,
      ),
    ];
    try {
      if (!(await validateExport(lines.join('\n'), items.filter(it => it.source.trim())))) return;
      await navigator.clipboard.writeText(lines.join('\n'));
      message.success(`已复制 ${items.length} 项数据验真台账`);
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  return (
    <>
      <Tooltip title="查看所有核心指标的纯代码计算公式与数据出处留痕">
        <Button
          size="small"
          icon={<AuditOutlined />}
          onClick={() => setOpen(true)}
          style={{
            borderColor: items.length > 0 ? '#86efac' : undefined,
            color: items.length > 0 ? '#15803d' : undefined,
            background: items.length > 0 ? '#f0fdf4' : undefined,
          }}
        >
          数据验真
          {items.length > 0 && (
            <Badge
              count={items.length}
              size="small"
              style={{
                backgroundColor: '#16a34a',
                marginLeft: 6,
                boxShadow: 'none',
              }}
            />
          )}
        </Button>
      </Tooltip>

      <Drawer
        title={
          <Space wrap size={8}>
            <AuditOutlined style={{ color: '#16a34a' }} />
            <span>数据验真抽屉 · 计算公式留痕</span>
            {dateStr && <Tag color="blue">{dateStr}</Tag>}
          </Space>
        }
        placement="right"
        width={560}
        styles={{ wrapper: { maxWidth: '94vw' }, body: { padding: '14px 18px' } }}
        open={open}
        onClose={() => setOpen(false)}
        extra={
          <Button
            size="small"
            icon={<CopyOutlined />}
            disabled={!items.length}
            onClick={handleCopyAudit}
          >
            复制台账
          </Button>
        }
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="success"
            showIcon
            icon={<CheckCircleOutlined />}
            message="纯代码算数字 · AI 只叙述"
            description={
              <span style={{ fontSize: 12.5 }}>
                以下全部核心指标均由本地确定性代码从行情快照计算并留痕，不经过大模型估算；快照更新时间：
                <b>{generatedAt ? generatedAt.slice(0, 19) : '--'}</b>。
              </span>
            }
          />

          {watchdog?.status && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '8px 12px',
                borderRadius: 8,
                background: watchdog.status === 'ok' ? '#f0fdf4' : '#fffbeb',
                border: `1px solid ${watchdog.status === 'ok' ? '#bbf7d0' : '#fde68a'}`,
                fontSize: 12.5,
              }}
            >
              <span>
                数据源健康巡检：
                <b style={{ color: watchdog.status === 'ok' ? '#15803d' : '#b45309' }}>
                  {watchdog.summary || (watchdog.status === 'ok' ? '全部通过' : '存在提醒')}
                </b>
              </span>
              <Tag color={watchdog.status === 'ok' ? 'success' : 'warning'} style={{ margin: 0 }}>
                {String(watchdog.status).toUpperCase()}
              </Tag>
            </div>
          )}

          {items.length === 0 ? (
            <Empty description="当前日期暂无计算留痕记录，请点击「刷新大盘数据」生成" />
          ) : (
            <Space direction="vertical" size={10} style={{ width: '100%' }}>
              {items.map((it, idx) => (
                <div
                  key={`${it.metric}-${idx}`}
                  style={{
                    border: '1px solid #e2e8f0',
                    borderRadius: 10,
                    padding: '10px 14px',
                    background: '#ffffff',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                      marginBottom: 6,
                    }}
                  >
                    <Space size={6}>
                      <Tag color="geekblue" style={{ margin: 0, fontWeight: 600 }}>
                        {String(idx + 1).padStart(2, '0')}
                      </Tag>
                      <Text strong style={{ fontSize: 13.5 }}>
                        {it.metric}
                      </Text>
                    </Space>
                    <Text strong style={{ fontSize: 14, color: '#0f172a' }}>
                      {it.value}
                    </Text>
                  </div>

                  <div
                    style={{
                      background: '#f8fafc',
                      border: '1px solid #eef2f6',
                      borderRadius: 6,
                      padding: '6px 10px',
                      fontSize: 12.5,
                      color: '#334155',
                      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                      lineHeight: 1.55,
                      marginBottom: 6,
                    }}
                  >
                    <FunctionOutlined style={{ color: '#2563eb', marginRight: 6 }} />
                    {it.formula}
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      fontSize: 12,
                      color: '#64748b',
                    }}
                  >
                    <span>
                      <DatabaseOutlined style={{ marginRight: 4 }} />
                      出处：{it.source}
                    </span>
                    <span>基准：{it.as_of || dateStr || '--'}</span>
                  </div>
                </div>
              ))}
            </Space>
          )}
        </Space>
      </Drawer>
    </>
  );
};
