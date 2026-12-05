import React from 'react';
import { Alert, Tag, Tooltip } from 'antd';
import { CheckCircleOutlined, ExclamationCircleOutlined, SafetyCertificateOutlined } from '@ant-design/icons';

export interface WatchdogWarning {
  code: string;
  level: 'warn' | 'error';
  title: string;
  detail: string;
  auto_action?: string;
}

export interface WatchdogReport {
  status: 'ok' | 'warn' | 'error';
  checked_at?: string;
  module?: string;
  checked_count?: number;
  checked_items?: string[];
  warnings?: WatchdogWarning[];
}

export const WatchdogTag: React.FC<{ watchdog?: WatchdogReport | null }> = ({ watchdog }) => {
  if (!watchdog) return null;
  const warnings = watchdog.warnings || [];
  const items = watchdog.checked_items || [];
  const tipContent = (
    <div style={{ fontSize: 12 }}>
      <div><b>质检时间：</b>{watchdog.checked_at || '--'}</div>
      <div style={{ marginTop: 4 }}><b>已核验项目（{watchdog.checked_count ?? items.length} 项）：</b></div>
      {items.map((it, i) => (
        <div key={i}>• {it}</div>
      ))}
    </div>
  );

  if (watchdog.status === 'ok' && warnings.length === 0) {
    return (
      <Tooltip title={tipContent}>
        <Tag color="success" icon={<CheckCircleOutlined />} style={{ margin: 0, cursor: 'pointer' }}>
          数据质检通过（{watchdog.checked_count ?? items.length} 项）
        </Tag>
      </Tooltip>
    );
  }

  return (
    <Tooltip title={tipContent}>
      <Tag
        color={watchdog.status === 'error' ? 'error' : 'warning'}
        icon={<ExclamationCircleOutlined />}
        style={{ margin: 0, cursor: 'pointer' }}
      >
        质检发现 {warnings.length} 项异常
      </Tag>
    </Tooltip>
  );
};

export const WatchdogBanner: React.FC<{ watchdog?: WatchdogReport | null }> = ({ watchdog }) => {
  if (!watchdog) return null;
  const warnings = watchdog.warnings || [];
  if (watchdog.status === 'ok' || warnings.length === 0) {
    return null;
  }

  return (
    <Alert
      type={watchdog.status === 'error' ? 'error' : 'warning'}
      showIcon
      icon={<SafetyCertificateOutlined />}
      message={
        <span>
          <b>🛡️ 数据质检哨兵发现 {warnings.length} 项异常/兜底提醒</b>
          <span style={{ fontSize: 12, color: '#64748b', marginLeft: 8 }}>
            （核验于 {watchdog.checked_at || '--'}）
          </span>
        </span>
      }
      description={
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4, fontSize: 12.5 }}>
          {warnings.map((w, idx) => (
            <div key={w.code || idx}>
              <b>{idx + 1}. {w.title}</b>：{w.detail}
              {w.auto_action && (
                <span style={{ color: '#0369a1', marginLeft: 6 }}>
                  → {w.auto_action}
                </span>
              )}
            </div>
          ))}
        </div>
      }
    />
  );
};
