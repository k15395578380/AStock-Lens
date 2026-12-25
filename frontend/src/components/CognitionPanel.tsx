import React, { useEffect, useState } from 'react';
import { Button, Card, Col, Collapse, Input, Modal, Progress, Row, Space, Table, Tag, Typography, message } from 'antd';
import { apiFetch } from '../api';

const { Text } = Typography;

/** 今日认知面板（仅内部使用）：概率预测、条件树进度、成绩单与校准曲线。数据来自 pack.cognition 与 /api/dakang/cognition。 */
export default function CognitionPanel({ cognition }: { cognition?: any }) {
  const [overview, setOverview] = useState<any>(null);

  useEffect(() => {
    apiFetch('/api/dakang/cognition')
      .then((r: any) => setOverview(r))
      .catch(() => setOverview(null));
  }, [cognition?.scorecard?.settled]);

  const sc = cognition?.scorecard || overview?.scorecard;
  const preds: any[] = cognition?.predictions || [];
  const nodes: any[] = cognition?.tree?.nodes || [];
  const debate = cognition?.debate;
  const [dis, setDis] = useState<any>(null);
  const [weekly, setWeekly] = useState<any>(null);
  const [treeModalOpen, setTreeModalOpen] = useState(false);
  const [treeDraftJson, setTreeDraftJson] = useState('');
  const [savingTree, setSavingTree] = useState(false);
  const [genWeekly, setGenWeekly] = useState(false);

  useEffect(() => {
    apiFetch('/api/dakang/disagreements').then((r: any) => setDis(r)).catch(() => setDis(null));
    apiFetch('/api/dakang/weekly-learning').then((r: any) => setWeekly(r?.latest || null)).catch(() => setWeekly(null));
  }, [cognition?.scorecard?.settled]);

  const openTreeEditor = () => {
    const baseTree = overview?.tree || cognition?.tree || {};
    const editable = {
      name: baseTree.name || '自定义策略条件树',
      nodes: (baseTree.nodes || []).map((n: any) => ({
        id: n.id,
        label: n.label,
        action: n.action,
        all: n.all || (n.conditions || []).map((c: any) => ({ field: c.field, op: c.op, ref: c.ref })),
      })),
    };
    setTreeDraftJson(JSON.stringify(editable, null, 2));
    setTreeModalOpen(true);
  };

  const handleSaveTree = async () => {
    try {
      setSavingTree(true);
      const parsed = JSON.parse(treeDraftJson);
      await apiFetch('/api/dakang/cond-tree', {
        method: 'PUT',
        body: JSON.stringify(parsed),
      });
      message.success('条件树已保存，下次刷新或切换时段即按新规则求值');
      setTreeModalOpen(false);
    } catch (e: any) {
      message.error(`保存失败：${e?.message || e}`);
    } finally {
      setSavingTree(false);
    }
  };

  const handleGenerateWeekly = async () => {
    try {
      setGenWeekly(true);
      const r: any = await apiFetch('/api/dakang/weekly-learning/generate', { method: 'POST', body: '{}' });
      if (r?.report) setWeekly(r.report);
      message.success('学习周报已生成并存档');
    } catch (e: any) {
      message.error(`生成失败：${e?.message || e}`);
    } finally {
      setGenWeekly(false);
    }
  };

  if (!sc && !preds.length && !nodes.length) return null;

  return (
    <Card size="small" style={{ marginTop: 12 }} title="🧭 今日认知面板（仅内部可见，不进对客稿）">
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={8}>
          <Text strong>概率预测</Text>
          {preds.length === 0 && (
            <div><Text type="secondary" style={{ fontSize: 12 }}>该日期非实时，不登记新预测</Text></div>
          )}
          {preds.map((p) => (
            <div key={p.id} style={{ marginTop: 8 }}>
              <div style={{ fontSize: 12 }}>
                {p.text}
                {p.status === 'settled' && (
                  <Tag color={p.outcome === 1 ? 'green' : 'volcano'} style={{ marginLeft: 6 }}>
                    {p.outcome === 1 ? '成立' : '未成立'}
                  </Tag>
                )}
                {p.distrust_ai && <Tag style={{ marginLeft: 6 }}>退回历史基线</Tag>}
              </div>
              <Progress percent={Math.round(p.p * 100)} size="small" status="normal" />
              <Text type="secondary" style={{ fontSize: 11 }}>
                历史基线 {Math.round(p.base_p * 100)}% · 样本 {p.n_hist}
              </Text>
            </div>
          ))}
        </Col>

        <Col xs={24} lg={8}>
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <Text strong>条件树{cognition?.tree?.auto ? '（自动生成）' : '（已自定义）'}</Text>
            <Button size="small" type="link" onClick={openTreeEditor} style={{ padding: 0 }}>
              编辑规则
            </Button>
          </Space>
          {nodes.map((n) => (
            <div key={n.id} style={{ marginTop: 8 }}>
              <div style={{ fontSize: 12 }}>
                {n.active ? <Tag color="red">当前</Tag> : null}
                {n.label}
              </div>
              <Progress percent={Math.round(n.progress * 100)} size="small" status={n.active ? 'success' : 'active'} />
              {n.conditions.map((c: any, i: number) => (
                <div key={i} style={{ fontSize: 11, color: c.ok ? '#389e0d' : '#8c8c8c' }}>
                  {c.ok ? '✓' : '○'} {c.text}
                </div>
              ))}
            </div>
          ))}
        </Col>

        <Col xs={24} lg={8}>
          <Text strong>成绩单</Text>
          {sc && sc.settled > 0 ? (
            <div style={{ marginTop: 8, fontSize: 12 }}>
              <div>已结算 {sc.settled} 题 · 待结算 {sc.open}</div>
              <div>Brier {sc.brier} / 基线 {sc.base_brier}</div>
              <div>
                技能分{' '}
                <Tag color={sc.skill > 0 ? 'green' : 'volcano'}>{sc.skill}</Tag>
                {sc.trusted ? <Tag color="green">样本达标，可采信</Tag> : <Tag>样本不足，仅展示</Tag>}
              </div>
              <Table
                size="small"
                pagination={false}
                style={{ marginTop: 8 }}
                rowKey="bin"
                dataSource={sc.calibration || []}
                columns={[
                  { title: '预测区间', dataIndex: 'bin' },
                  { title: '题数', dataIndex: 'n' },
                  { title: '实际命中', dataIndex: 'hit_rate', render: (v: number) => `${Math.round(v * 100)}%` },
                ]}
              />
            </div>
          ) : (
            <div style={{ marginTop: 8 }}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                尚无已结算题目。盘后会自动结算当日题与前一日的“明日”题。
              </Text>
            </div>
          )}
        </Col>
      </Row>

      {debate && !debate.error && (
        <Card size="small" type="inner" style={{ marginTop: 12 }} title="⚔️ 红蓝对抗">
          <Row gutter={16}>
            <Col xs={24} lg={8}>
              <Text strong style={{ color: '#1677ff' }}>蓝方（支持当前立场）</Text>
              {(debate.blue || []).map((t: string, i: number) => <div key={i} style={{ fontSize: 12, marginTop: 4 }}>• {t}</div>)}
            </Col>
            <Col xs={24} lg={8}>
              <Text strong style={{ color: '#cf1322' }}>红方（反证）</Text>
              {(debate.red || []).map((t: string, i: number) => <div key={i} style={{ fontSize: 12, marginTop: 4 }}>• {t}</div>)}
            </Col>
            <Col xs={24} lg={8}>
              <div style={{ fontSize: 12 }}>
                置信度 <Tag color={debate.confidence >= 60 ? 'green' : 'orange'}>{debate.confidence}</Tag>
                分歧度 {debate.divergence}
                {debate.confidence_delta != null && (
                  <Tag style={{ marginLeft: 6 }}>较上次 {debate.confidence_delta > 0 ? '+' : ''}{debate.confidence_delta}</Tag>
                )}
              </div>
              <div style={{ fontSize: 12, marginTop: 6 }}><strong>认错条件：</strong>{debate.break_condition}</div>
              <Text type="secondary" style={{ fontSize: 11 }}>{debate.mode === 'llm' ? '大模型润色' : '规则生成（无模型或未通过数字校验）'}</Text>
            </Col>
          </Row>
        </Card>
      )}

      {cognition?.analog?.status === 'ok' && (
        <Card size="small" type="inner" style={{ marginTop: 12 }} title="🕰️ 类比记忆（今天像哪一天）">
          <div style={{ fontSize: 12, marginBottom: 6 }}>
            {cognition.analog.headline}
            {cognition.analog.neighbor_up_rate != null && (
              <Tag style={{ marginLeft: 6 }}>
                近邻 {cognition.analog.neighbor_n} 日次日上涨占比 {Math.round(cognition.analog.neighbor_up_rate * 100)}%
              </Tag>
            )}
          </div>
          <Table
            size="small"
            pagination={false}
            rowKey="date"
            dataSource={cognition.analog.analogs}
            columns={[
              { title: '日期', dataIndex: 'date' },
              { title: '相似度', dataIndex: 'similarity', render: (v: number) => `${v}%` },
              { title: '次日', dataIndex: 'next1_pct', render: (v: number) => `${v > 0 ? '+' : ''}${v}%` },
              { title: '次3日累计', dataIndex: 'next3_pct', render: (v: number | null) => (v == null ? '--' : `${v > 0 ? '+' : ''}${v}%`) },
              { title: '你当时的立场', dataIndex: 'your_strategy', render: (v: string, r: any) => v || r.your_headline || '无定稿记录' },
            ]}
          />
        </Card>
      )}

      {dis && dis.total > 0 && (
        <Card size="small" type="inner" style={{ marginTop: 12 }} title="🤝 分歧账本（你与 AI 谁更准）">
          <div style={{ fontSize: 12, marginBottom: 6 }}>共 {dis.total} 条事件，待结算 {dis.open}</div>
          <Table
            size="small"
            pagination={false}
            rowKey="regime_key"
            dataSource={dis.by_regime || []}
            locale={{ emptyText: '暂无已结算的驳回事件' }}
            columns={[
              { title: '行情', dataIndex: 'regime_key' },
              { title: '驳回次数', dataIndex: 'n' },
              { title: '你对', dataIndex: 'user' },
              { title: 'AI 对', dataIndex: 'ai' },
              { title: '建议', dataIndex: 'advice' },
            ]}
          />
        </Card>
      )}

      {weekly && (
        <Card
          size="small"
          type="inner"
          style={{ marginTop: 12 }}
          title={`📓 学习周报 · ${weekly.week_id}（${weekly.period}）`}
          extra={
            <Button size="small" loading={genWeekly} onClick={handleGenerateWeekly}>
              立即结算归档
            </Button>
          }
        >
          <div style={{ fontSize: 12, marginBottom: 8 }}>
            <Tag color={weekly.scorecard?.skill > 0 && weekly.scorecard?.pred_settled >= 10 ? 'green' : 'default'}>
              进步核定
            </Tag>
            <Text strong>{weekly.statement}</Text>
            {weekly.scorecard?.calibration_tag && (
              <Tag style={{ marginLeft: 8 }}>{weekly.scorecard.calibration_tag}</Tag>
            )}
          </div>
          <Row gutter={16}>
            <Col xs={24} lg={8}>
              <Text strong style={{ fontSize: 12 }}>吸收清单（AI 从你身上学到的）</Text>
              {(weekly.absorbed || []).map((t: string, i: number) => (
                <div key={i} style={{ fontSize: 12, marginTop: 4 }}>• {t}</div>
              ))}
            </Col>
            <Col xs={24} lg={8}>
              <Text strong style={{ fontSize: 12 }}>错题归因（共 {(weekly.mistakes || []).length} 条）</Text>
              {(weekly.mistakes || []).length === 0 ? (
                <div style={{ fontSize: 12, marginTop: 4, color: '#8c8c8c' }}>本周暂无高置信错题或证伪判断</div>
              ) : (
                (weekly.mistakes || []).slice(0, 4).map((m: any, i: number) => (
                  <div key={i} style={{ fontSize: 12, marginTop: 4 }}>
                    <Tag color="volcano">{m.cause}</Tag>{m.date} {m.item}：{m.detail}
                  </div>
                ))
              )}
            </Col>
            <Col xs={24} lg={8}>
              <Text strong style={{ fontSize: 12 }}>下周调整计划</Text>
              {(weekly.next_actions || []).map((t: string, i: number) => (
                <div key={i} style={{ fontSize: 12, marginTop: 4 }}>• {t}</div>
              ))}
            </Col>
          </Row>
        </Card>
      )}

      {sc?.by_qkey?.length > 0 && (
        <Collapse
          ghost
          style={{ marginTop: 8 }}
          items={[
            {
              key: 'q',
              label: '按题型查看',
              children: (
                <Table
                  size="small"
                  pagination={false}
                  rowKey="qkey"
                  dataSource={sc.by_qkey}
                  columns={[
                    { title: '题型', dataIndex: 'qkey' },
                    { title: '题数', dataIndex: 'n' },
                    { title: 'Brier', dataIndex: 'brier' },
                    { title: '技能分', dataIndex: 'skill' },
                    { title: '可采信', dataIndex: 'trusted', render: (v: boolean) => (v ? '是' : '否') },
                  ]}
                />
              ),
            },
          ]}
        />
      )}
      <Modal
        title="编辑策略条件树（JSON）"
        open={treeModalOpen}
        onOk={handleSaveTree}
        confirmLoading={savingTree}
        onCancel={() => setTreeModalOpen(false)}
        width={640}
      >
        <Text type="secondary" style={{ fontSize: 12 }}>
          可用字段：turnover_yi（成交额亿）、sh_close（沪指点位）、days_to_month_end（距月底天数）；ref 可写数值或 shrink_line / box_low / box_high。
        </Text>
        <Input.TextArea
          rows={14}
          style={{ marginTop: 8, fontFamily: 'monospace', fontSize: 12 }}
          value={treeDraftJson}
          onChange={(e) => setTreeDraftJson(e.target.value)}
        />
      </Modal>
    </Card>
  );
}
