import React, { useEffect, useState } from 'react';
import { Button, Space, Tag, Tooltip } from 'antd';
import {
  CheckCircleFilled,
  ClockCircleOutlined,
  FireOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  DailyOpsRecord,
  OPS_UPDATED_EVENT,
  OpsMilestoneKey,
  getOpsStreak,
  getSessionRhythmHint,
  getTodayOps,
} from '../utils/dailyOpsStore';

interface RhythmStep {
  key: OpsMilestoneKey;
  label: string;
  path: string;
  tip: string;
}

const STEPS: RhythmStep[] = [
  { key: 'morning', label: '盘前速递', path: '/morning-brief', tip: '确认盘前稿或导出对客长图/话术' },
  { key: 'intraday', label: '盘中快评', path: '/intraday-cockpit', tip: '盘中盯盘同步发快评或转化短文' },
  { key: 'review', label: '盘后复盘', path: '/review', tip: '确认盘后复盘并同步持仓体检话术' },
  { key: 'ipo', label: '打新/资金转化', path: '/ipo-radar', tip: '北交冻资测算或复制高净值打新提醒' },
  { key: 'stock', label: '个股体检', path: '/stock-research', tip: '为客户生成白盒个股估值体检卡' },
];

export const DailyOpsBar: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [ops, setOps] = useState<DailyOpsRecord>(() => getTodayOps());
  const [streak, setStreak] = useState<number>(() => getOpsStreak());

  useEffect(() => {
    const sync = () => {
      setOps(getTodayOps());
      setStreak(getOpsStreak());
    };
    window.addEventListener(OPS_UPDATED_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(OPS_UPDATED_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  if (location.pathname.startsWith('/settings')) {
    return null;
  }

  const doneCount = STEPS.filter((s) => ops.milestones[s.key]).length;
  const sessionHint = getSessionRhythmHint();
  const nextPending =
    STEPS.find((s) => s.path === sessionHint.targetPath && !ops.milestones[s.key]) ||
    STEPS.find((s) => !ops.milestones[s.key]);

  return (
    <div
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 10,
        background: '#FFFFFF',
        border: '1px solid #E2E8F0',
        borderRadius: 10,
        padding: '8px 14px',
        marginBottom: 14,
        boxShadow: '0 2px 8px rgba(15, 23, 42, 0.03)',
      }}
    >
      <Space wrap size={8} align="center">
        <span style={{ fontSize: 12.5, fontWeight: 700, color: '#0F172A' }}>
          今日运营闭环 {doneCount}/{STEPS.length}
        </span>
        {STEPS.map((step) => {
          const done = ops.milestones[step.key];
          const isCurrent = location.pathname.startsWith(step.path);
          return (
            <Tooltip key={step.key} title={step.tip}>
              <Tag
                onClick={() => navigate(step.path)}
                icon={done ? <CheckCircleFilled /> : <ClockCircleOutlined />}
                style={{
                  cursor: 'pointer',
                  marginInlineEnd: 0,
                  borderRadius: 999,
                  padding: '1px 9px',
                  fontSize: 12,
                  fontWeight: isCurrent ? 600 : 400,
                  borderColor: isCurrent ? '#1D4ED8' : done ? '#86EFAC' : '#E2E8F0',
                  background: done ? '#F0FDF4' : isCurrent ? '#EFF6FF' : '#F8FAFC',
                  color: done ? '#15803D' : isCurrent ? '#1D4ED8' : '#475569',
                }}
              >
                {step.label}
              </Tag>
            </Tooltip>
          );
        })}
      </Space>

      <Space wrap size={8} align="center">
        <Tag
          bordered={false}
          style={{
            marginInlineEnd: 0,
            borderRadius: 999,
            background: ops.outreachCount > 0 ? 'rgba(217, 119, 6, 0.12)' : '#F1F5F9',
            color: ops.outreachCount > 0 ? '#B45309' : '#64748B',
            fontWeight: 600,
            fontSize: 12,
          }}
        >
          今日触达 {ops.outreachCount} 次
        </Tag>
        {streak > 0 && (
          <Tag
            bordered={false}
            icon={<FireOutlined />}
            style={{
              marginInlineEnd: 0,
              borderRadius: 999,
              background: 'rgba(220, 38, 38, 0.08)',
              color: '#DC2626',
              fontSize: 12,
            }}
          >
            连续 {streak} 天
          </Tag>
        )}
        {ops.lastActionLabel && (
          <span style={{ fontSize: 11.5, color: '#64748B' }}>最近：{ops.lastActionLabel}</span>
        )}
        {nextPending && !location.pathname.startsWith(nextPending.path) && (
          <Button
            size="small"
            type="link"
            style={{ paddingInline: 4, fontSize: 12, fontWeight: 600 }}
            onClick={() => navigate(nextPending.path)}
          >
            下一步：{nextPending.label} <RightOutlined />
          </Button>
        )}
      </Space>
    </div>
  );
};
