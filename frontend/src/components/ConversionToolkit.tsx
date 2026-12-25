import React, { useMemo, useState } from 'react';
import { Button, Segmented, Space, Tag } from 'antd';
import {
  CalendarOutlined,
  CopyOutlined,
  FundProjectionScreenOutlined,
  RadarChartOutlined,
} from '@ant-design/icons';
import { useInRouterContext, useNavigate } from 'react-router-dom';
import { copyTextWithComplianceCheck } from '../utils/cardExport';
import { recordOpsAction } from '../utils/dailyOpsStore';
import { Draft, Phase, phases, shortCopy } from './dakangDraft';

type ChannelKey = 'group' | 'cash' | 'review';

interface ConversionToolkitProps {
  phase: Phase;
  day: string;
  at?: string;
  data: any;
  draft: Draft;
  note: string;
  ready: boolean;
}

function fmtTurnoverShort(yi: any): string {
  const n = Number(yi);
  if (!Number.isFinite(n) || n <= 0) return '';
  return n >= 10000 ? `${(n / 10000).toFixed(2)}万亿` : `${Math.round(n)}亿`;
}

function buildConversionScripts(
  phase: Phase,
  day: string,
  at: string,
  data: any,
  draft: Draft,
  note: string,
): Record<ChannelKey, { title: string; badge: string; tip: string; text: string; actionLabel?: string; actionPath?: string }> {
  const meta = [phases[phase], day, at].filter(Boolean).join(' · ');
  const short = shortCopy(draft);
  const firstWatch = draft.watch.split('\n').map((s) => s.trim()).filter(Boolean)[0] || '';

  const snap = data?.yesterday_snapshot || {};
  const turnover =
    phase === 'morning'
      ? fmtTurnoverShort(snap.total_turnover_yi)
      : phase === 'intraday'
        ? fmtTurnoverShort(data?.volume_summary?.est_full_day_yi || data?.volume_summary?.current_turnover_yi)
        : fmtTurnoverShort(data?.total_turnover_yi);

  const topSec =
    phase === 'morning'
      ? snap.industry_rank?.top?.[0]?.name
      : (data?.leaders?.up_sectors || data?.industry_top || [])[0]?.name;
  const botSec =
    phase === 'morning'
      ? snap.industry_rank?.bottom?.[0]?.name
      : (data?.leaders?.down_sectors || data?.industry_bottom || [])[0]?.name;

  const b = data?.breadth_summary || data?.breadth || {};
  const upCnt = b.up_count ?? b.up;
  const downCnt = b.down_count ?? b.down;
  const breadthBit =
    typeof upCnt === 'number' && typeof downCnt === 'number' && upCnt + downCnt > 0
      ? `（涨${upCnt}家/跌${downCnt}家）`
      : '';

  const sceneLead =
    phase === 'morning'
      ? `今早盘前我看了一圈外盘和量能${turnover ? `（前日成交${turnover}）` : ''}，整体判断是：${draft.view}`
      : phase === 'intraday'
        ? `盘中${at || ''}盯盘最新节奏${turnover ? `（预计全天${turnover}）` : ''}${breadthBit}：${draft.view}`
        : `今天收盘梳理完量价结构${turnover ? `（全天成交${turnover}）` : ''}${breadthBit}：${draft.view}`;

  const cashText = [
    `您好，同步一条今天的节奏观察：${sceneLead}`,
    `在这种震荡/轮动窗口，账户里暂时不动用的闲置资金没必要干放着，可以顺手把现金效率提起来（国债逆回购、北交所打新冻资测算，或稳健底仓衔接）。`,
    `您这边如果有闲置资金想看看本周怎么安排最划算，回我一个大概资金档位，我直接把测算表发您参考。`,
  ].join('\n');

  const sectorBit =
    topSec && botSec
      ? `今天盘面分化挺明显（${topSec}相对抗跌，${botSec}承压），`
      : topSec
        ? `目前资金主要集中在${topSec}等方向，`
        : '';

  const portfolioText = [
    `您好，给您同步下最新盘面：${draft.title}。`,
    `${sectorBit}${draft.view}${firstWatch ? `接下来重点盯紧：${firstWatch}` : ''}`,
    `如果您手里有拿不准该守还是该调的持仓（A股或港股都行），直接把股票名称或代码发我，我用投研系统帮您拉一份白盒估值和风险排雷简报，几分钟发您对照看。`,
  ].join('\n');

  return {
    group: {
      title: '微信群 / 朋友圈引流短评',
      badge: '立专业人设 · 触发客户主动问询',
      tip: `${short.length} 字${short.length > 120 || short.length < 60 ? '（建议 60–120 字）' : '（黄金篇幅）'}`,
      text: [`dakang ｜ ${meta}`, short, note].join('\n'),
    },
    cash: {
      title: '1对1 · 闲置资金与打新转化话术',
      badge: '高净值 ≥50万 · 促成逆回购 / 北交冻资',
      tip: '适合发给账户有闲置现金、偏稳健的客户，低压力切入资产配置',
      text: cashText,
      actionLabel: '去打新雷达算现金效率',
      actionPath: '/ipo-radar',
    },
    review: {
      title: '1对1 · 持仓体检与约谈转化话术',
      badge: '高净值 ≥50万 · 导流个股估值体检卡',
      tip: '客户回发代码后，直接用「个股估值」生成对客体检卡促成深度沟通',
      text: portfolioText,
      actionLabel: '去个股估值出体检卡',
      actionPath: '/stock-research',
    },
  };
}

const SafeNavButton: React.FC<{ path: string; icon: React.ReactNode; label: string }> = ({ path, icon, label }) => {
  const inRouter = useInRouterContext();
  if (!inRouter) {
    return (
      <Button size="small" icon={icon} disabled>
        {label}
      </Button>
    );
  }
  return <RouterNavButton path={path} icon={icon} label={label} />;
};

const RouterNavButton: React.FC<{ path: string; icon: React.ReactNode; label: string }> = ({ path, icon, label }) => {
  const navigate = useNavigate();
  return (
    <Button size="small" icon={icon} onClick={() => navigate(path)}>
      {label}
    </Button>
  );
};

export const ConversionToolkit: React.FC<ConversionToolkitProps> = ({
  phase,
  day,
  at = '',
  data,
  draft,
  note,
  ready,
}) => {
  const [channel, setChannel] = useState<ChannelKey>('group');
  const scripts = useMemo(
    () => buildConversionScripts(phase, day, at, data, draft, note),
    [phase, day, at, data, draft, note],
  );
  const current = scripts[channel];

  return (
    <div
      style={{
        marginTop: 14,
        background: '#FFFFFF',
        border: '1px solid #E2E8F0',
        borderRadius: 12,
        padding: '13px 14px',
        boxShadow: '0 4px 14px rgba(15, 23, 42, 0.04)',
      }}
    >
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 8,
          marginBottom: 10,
        }}
      >
        <Space size={6} align="center">
          <span style={{ fontSize: 13, fontWeight: 700, color: '#0F172A' }}>高净值转化话术库</span>
          <Tag color="gold" bordered={false} style={{ marginInlineEnd: 0, fontSize: 11 }}>
            零延迟直出
          </Tag>
        </Space>
        <Segmented
          size="small"
          value={channel}
          onChange={(v) => setChannel(v as ChannelKey)}
          options={[
            { label: '群/朋友圈', value: 'group' },
            { label: '闲钱/打新转化', value: 'cash' },
            { label: '持仓体检约谈', value: 'review' },
          ]}
        />
      </div>

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 6,
          marginBottom: 8,
        }}
      >
        <span style={{ fontSize: 11.5, color: '#64748B' }}>
          <b style={{ color: '#334155' }}>{current.badge}</b> · {current.tip}
        </span>
        <Space size={6} wrap>
          {current.actionPath && current.actionLabel && (
            <SafeNavButton
              path={current.actionPath}
              icon={current.actionPath === '/ipo-radar' ? <CalendarOutlined /> : <RadarChartOutlined />}
              label={current.actionLabel}
            />
          )}
          <Button
            size="small"
            type="primary"
            icon={<CopyOutlined />}
            disabled={!ready}
            onClick={() => {
              recordOpsAction({
                milestone: phase,
                incrementOutreach: true,
                label: channel === 'group' ? `复制${phases[phase]}微信短文` : channel === 'cash' ? '复制闲钱/打新话术' : '复制持仓体检话术',
              });
              copyTextWithComplianceCheck(current.text, current.title);
            }}
          >
            {channel === 'group' ? '复制微信短文' : '一键复制话术'}
          </Button>
        </Space>
      </div>

      <div
        style={{
          background: '#F8FAFC',
          border: '1px solid #E2E8F0',
          borderRadius: 8,
          padding: '10px 12px',
          fontSize: 13.5,
          lineHeight: 1.7,
          color: '#1E293B',
          whiteSpace: 'pre-line',
        }}
      >
        {current.text}
      </div>

      <div
        style={{
          marginTop: 10,
          paddingTop: 10,
          borderTop: '1px dashed #E2E8F0',
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 8,
        }}
      >
        <span style={{ fontSize: 11.5, color: '#64748B' }}>客户追问时 1 秒切转化工具：</span>
        <Space size={6} wrap>
          <SafeNavButton path="/ipo-radar" icon={<CalendarOutlined />} label="打新雷达" />
          <SafeNavButton path="/stock-research" icon={<RadarChartOutlined />} label="个股体检" />
          <SafeNavButton path="/sector-lens" icon={<FundProjectionScreenOutlined />} label="行业对比" />
        </Space>
      </div>
    </div>
  );
};
