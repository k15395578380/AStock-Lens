import React from 'react';
import { Card, Col, Progress, Row, Space, Tag, Tooltip, Typography } from 'antd';
import {
  CheckCircleFilled,
  CloseCircleFilled,
  ExclamationCircleFilled,
  TrophyOutlined,
} from '@ant-design/icons';

const { Text } = Typography;

export interface MasterCheck {
  label: string;
  value: string;
  status: 'pass' | 'warn' | 'fail';
  rule: string;
}

export interface MasterCardItem {
  id: string;
  name: string;
  title: string;
  score: number;
  grade: string;
  fit_tag: string;
  summary: string;
  checks: MasterCheck[];
}

export interface MasterFrameworksData {
  overall_score: number;
  consensus_label: string;
  consensus_color: string;
  best_fit_master: string;
  best_fit_style: string;
  plain_verdict: string;
  masters: MasterCardItem[];
}

interface Props {
  data?: MasterFrameworksData | null;
  stockName?: string;
}

function statusIcon(status: MasterCheck['status']) {
  if (status === 'pass') return <CheckCircleFilled style={{ color: '#16a34a' }} />;
  if (status === 'warn') return <ExclamationCircleFilled style={{ color: '#d97706' }} />;
  return <CloseCircleFilled style={{ color: '#dc2626' }} />;
}

function scoreColor(score: number): string {
  if (score >= 75) return '#16a34a';
  if (score >= 58) return '#2563eb';
  if (score >= 45) return '#d97706';
  return '#dc2626';
}

export const MasterScorecardPanel: React.FC<Props> = ({ data, stockName }) => {
  if (!data || !Array.isArray(data.masters) || data.masters.length === 0) {
    return null;
  }

  return (
    <Card
      size="small"
      style={{ marginTop: 12, borderColor: '#cbd5e1' }}
      title={
        <Space size={8} wrap>
          <TrophyOutlined style={{ color: '#b45309' }} />
          <span>六大投资大师白盒体检矩阵{stockName ? ` · ${stockName}` : ''}</span>
          <Tag color={data.consensus_color || 'blue'} style={{ margin: 0, fontWeight: 700 }}>
            {data.consensus_label}（综合 {data.overall_score}分）
          </Tag>
          <Tag color="geekblue" style={{ margin: 0 }}>
            最匹配：{data.best_fit_style}
          </Tag>
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        {/* 人话一句话结论 */}
        <div
          style={{
            padding: '10px 14px',
            borderRadius: 8,
            background: '#f8fafc',
            borderLeft: '4px solid #1d4ed8',
          }}
        >
          <Text strong style={{ fontSize: 13.5, color: '#0f172a' }}>
            人话总结：{data.plain_verdict}
          </Text>
        </div>

        {/* 六大师 透明评分卡 */}
        <Row gutter={[12, 12]}>
          {data.masters.map((m) => (
            <Col xs={24} md={12} key={m.id}>
              <Card
                size="small"
                styles={{ body: { padding: 12 } }}
                style={{ height: '100%', background: '#ffffff' }}
                title={
                  <Space size={6}>
                    <Text strong style={{ fontSize: 14 }}>{m.name}</Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>· {m.title}</Text>
                  </Space>
                }
                extra={
                  <Space size={6}>
                    <Tag color={m.score >= 75 ? 'green' : m.score >= 58 ? 'blue' : m.score >= 45 ? 'gold' : 'red'} style={{ margin: 0 }}>
                      {m.grade}级 · {m.score}分
                    </Tag>
                  </Space>
                }
              >
                <Space direction="vertical" size={8} style={{ width: '100%' }}>
                  <Progress
                    percent={m.score}
                    showInfo={false}
                    strokeColor={scoreColor(m.score)}
                    size="small"
                  />
                  <Text type="secondary" style={{ fontSize: 11.5 }}>{m.summary}</Text>

                  <Space direction="vertical" size={5} style={{ width: '100%', marginTop: 2 }}>
                    {m.checks.map((ck, idx) => (
                      <Tooltip key={`${m.id}-${idx}`} title={ck.rule}>
                        <div
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            padding: '4px 8px',
                            borderRadius: 6,
                            background: '#f8fafc',
                            fontSize: 12,
                          }}
                        >
                          <Space size={6}>
                            {statusIcon(ck.status)}
                            <span>{ck.label}</span>
                          </Space>
                          <Text strong style={{ fontSize: 12 }}>{ck.value}</Text>
                        </div>
                      </Tooltip>
                    ))}
                  </Space>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      </Space>
    </Card>
  );
};
