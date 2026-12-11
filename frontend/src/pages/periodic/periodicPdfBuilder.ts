import { ClientCardTemplateKey } from '../../components/ClientCardTheme';

const esc = (v: any): string =>
  String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

/** 对正文中的关键数字、涨跌幅与重点词做 HTML 视觉高亮 */
const hi = (v: any): string => {
  const safe = esc(v);
  return safe.replace(
    /(「[^」]+」|【[^】]+】|[+-]\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*(?:万亿元|万亿|亿元|亿份|亿|板|家|℃|点|倍|%))/g,
    (m) => {
      if (m.startsWith('「') || m.startsWith('【')) return `<span class="hi-key">${m}</span>`;
      if (m.startsWith('+')) return `<span class="hi-up">${m}</span>`;
      if (m.startsWith('-')) return `<span class="hi-down">${m}</span>`;
      return `<span class="hi-num">${m}</span>`;
    },
  );
};

const fmtP = (v: any): string => {
  if (v == null || Number.isNaN(Number(v))) return '--';
  const n = Number(v);
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
};

const pctCls = (v: any): string => {
  if (v == null || Number.isNaN(Number(v))) return 'muted';
  return Number(v) >= 0 ? 'up' : 'down';
};

/** 生成纯矢量 SVG 归一化走势图（直接内嵌 A4 PDF，无限放大不失真） */
function buildNormalizedCurveSvgString(indexChart: any, isDark: boolean): string {
  const dates: string[] = indexChart?.dates || [];
  const rawSeries: any[] = indexChart?.series || [];
  if (dates.length < 2 || rawSeries.length === 0) return '';

  const pickedNames = ['上证综指', '深证综指', '沪深300', '创业板指', '科创50'];
  const filtered = rawSeries.filter((s) => pickedNames.includes(s.name)).slice(0, 5);
  const activeSeries = filtered.length > 0 ? filtered : rawSeries.slice(0, 5);

  const allVals: number[] = [0];
  for (const s of activeSeries) {
    for (const v of s.data || []) {
      if (typeof v === 'number' && !Number.isNaN(v)) allVals.push(v);
    }
  }
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const pad = Math.max(0.8, (maxV - minV) * 0.14);
  const yMin = minV - pad;
  const yMax = maxV + pad;
  const ySpan = Math.max(0.1, yMax - yMin);

  const W = 680;
  const H = 175;
  const padL = 44;
  const padR = 58;
  const padT = 14;
  const padB = 22;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xOf = (i: number) => padL + (i / Math.max(1, dates.length - 1)) * plotW;
  const yOf = (v: number) => padT + ((yMax - v) / ySpan) * plotH;
  const colors = isDark
    ? ['#60A5FA', '#F87171', '#FBBF24', '#34D399', '#C084FC']
    : ['#1D4ED8', '#DC2626', '#D97706', '#059669', '#7C3AED'];
  const gridCol = isDark ? 'rgba(148,163,184,0.22)' : '#E2E8F0';
  const axisCol = isDark ? '#94A3B8' : '#64748B';

  const yTicks = [yMax, 0, yMin];
  const xIdx = Array.from(new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1]));

  const legendHtml = activeSeries
    .map((s, idx) => {
      const vals = (s.data || []).filter((x: any) => typeof x === 'number');
      const last = vals.length ? vals[vals.length - 1] : null;
      return `<span class="legend-item"><i style="background:${colors[idx % colors.length]}"></i>${esc(s.name)}${
        last != null ? ` <b class="${pctCls(last)}">${fmtP(last)}</b>` : ''
      }</span>`;
    })
    .join('');

  const gridSvg = yTicks
    .map((tv) => {
      const y = yOf(tv).toFixed(1);
      const isZero = Math.abs(tv) < 0.001;
      return `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" stroke="${isZero ? '#94A3B8' : gridCol}" stroke-width="${
        isZero ? 1 : 0.8
      }" stroke-dasharray="${isZero ? '4 3' : '2 3'}" />
      <text x="${padL - 6}" y="${(Number(y) + 3.5).toFixed(1)}" text-anchor="end" font-size="9.5" fill="${axisCol}">${
        tv >= 0 ? `+${tv.toFixed(1)}%` : `${tv.toFixed(1)}%`
      }</text>`;
    })
    .join('');

  const xAxisSvg = xIdx
    .map((ti) => {
      const anchor = ti === 0 ? 'start' : ti === dates.length - 1 ? 'end' : 'middle';
      return `<text x="${xOf(ti).toFixed(1)}" y="${H - 5}" text-anchor="${anchor}" font-size="9.5" fill="${axisCol}">${esc(
        String(dates[ti] || '').slice(5),
      )}</text>`;
    })
    .join('');

  const pathsSvg = activeSeries
    .map((s, idx) => {
      const pts: Array<{ x: number; y: number; v: number }> = [];
      (s.data || []).forEach((v: any, i: number) => {
        if (typeof v === 'number' && !Number.isNaN(v)) pts.push({ x: xOf(i), y: yOf(v), v });
      });
      if (pts.length < 2) return '';
      const d = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
      const last = pts[pts.length - 1];
      const c = colors[idx % colors.length];
      return `<path d="${d}" fill="none" stroke="${c}" stroke-width="${idx === 1 ? 2.2 : 1.7}" stroke-linecap="round" stroke-linejoin="round" />
      <circle cx="${last.x.toFixed(1)}" cy="${last.y.toFixed(1)}" r="3" fill="${c}" />
      <text x="${W - padR + 5}" y="${Math.max(padT + 8, Math.min(H - padB, last.y + 3)).toFixed(1)}" font-size="9.5" font-weight="700" fill="${c}">${
        last.v >= 0 ? `+${last.v.toFixed(1)}%` : `${last.v.toFixed(1)}%`
      }</text>`;
    })
    .join('');

  return `
  <div class="box avoid-break">
    <div class="box-head">
      <span>核心宽基归一化走势对比（基准=0%）</span>
      <div class="legend-row">${legendHtml}</div>
    </div>
    <svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 ${W} ${H}" style="display:block;">
      ${gridSvg}
      ${xAxisSvg}
      ${pathsSvg}
    </svg>
  </div>`;
}

export interface PeriodicPdfVipProfile {
  clientName?: string;
  holdings?: any[];
}

/**
 * 构建完整 A4 机构级深度研报 HTML5 文档（同时服务于：通道 A 前端预览+原生矢量打印 PDF、通道 B 后端 Chrome Headless 静默下载 .pdf）
 */
export function buildPeriodicPdfHtml(
  data: any,
  reportView: any,
  template: ClientCardTemplateKey = 'classic',
  vipProfile?: PeriodicPdfVipProfile,
): string {
  const isDark = template === 'blackgold';
  const granularity: string = data?.granularity || 'weekly';
  const meta = data?.meta || {};
  const cfg = data?.config || {};
  const bounds = data?.bounds || {};
  const indices: any[] = data?.indices || [];
  const crossAssets: any[] = data?.cross_assets || [];
  const attribution = data?.attribution || {};
  const turnover = data?.turnover || {};
  const industries = data?.industries || {};
  const styleDiag = data?.style_diagnostics || {};
  const macro = data?.macro || {};
  const erp = macro.erp || {};
  const liq = macro.liquidity || {};
  const cyc = macro.cycle || {};
  const compass = macro.compass || {};
  const transmission: any[] = macro.transmission_matrix || [];
  const upcomingCal: any[] = data?.upcoming_calendar || [];
  const weeklyRhythm: any[] = data?.weekly_rhythm || [];
  const ipoDigest = data?.ipo_digest || {};
  const annualQuarters: any[] = data?.annual_quarters || [];
  const annualMatrix = data?.annual_matrix || {};
  const annualRoadmap: any[] = data?.annual_roadmap || [];
  const thesesBrief: any[] = data?.theses_brief || [];
  const trackRecord: any[] = data?.track_record || [];
  const vipClientName = String(vipProfile?.clientName || '').trim();
  const vipHoldings: any[] = Array.isArray(vipProfile?.holdings) ? vipProfile!.holdings! : [];

  const rev = reportView?.review || {};
  const mac = reportView?.macro_transmission || {};
  const out = reportView?.outlook || {};
  const adv = reportView?.advice || {};
  const priorVerif = rev.prior_verification || {};

  const baseTitle = String(cfg.card_title || '').trim();
  const subTitle = String(meta.label || '周度战略研报').trim();
  const cleanFullTitle = !baseTitle || (baseTitle.endsWith('战略研报') && subTitle.endsWith('战略研报')) || subTitle.includes(baseTitle)
    ? subTitle
    : `${baseTitle} · ${subTitle}`;
  const docTitle = `${cleanFullTitle}（完整版）`;
  const anchorText = bounds.review_label || `${data?.period_start || ''} ~ ${data?.period_end || ''}`;

  const themeVars = isDark
    ? {
        pageBg: '#0B101A',
        cardBg: '#121928',
        subtleBg: '#182234',
        text: '#F1F5F9',
        sub: '#CBD5E1',
        muted: '#94A3B8',
        accent: '#E5C77A',
        border: 'rgba(212,180,106,0.24)',
        heroBg: 'linear-gradient(135deg, #090E18 0%, #17233B 100%)',
        up: '#F87171',
        down: '#34D399',
      }
    : {
        pageBg: '#FFFFFF',
        cardBg: '#F8FAFC',
        subtleBg: '#F1F5F9',
        text: '#0F172A',
        sub: '#334155',
        muted: '#64748B',
        accent: '#1D4ED8',
        border: '#DCE3EE',
        heroBg: 'linear-gradient(135deg, #0D1B36 0%, #1E3A5F 100%)',
        up: '#DC2626',
        down: '#059669',
      };

  // Page 1: 核心宽基与大类资产表
  const idxRowsHtml = indices
    .map(
      (x) => `<tr>
      <td><b>${esc(x.name)}</b> <span class="muted">(${esc(x.symbol)})</span></td>
      <td class="num">${esc(x.end_close)}</td>
      <td class="num ${pctCls(x.period_pct)}"><b>${fmtP(x.period_pct)}</b></td>
      <td class="num down">${esc(x.max_drawdown_pct)}%</td>
      <td class="num muted">${esc(x.high)} / ${esc(x.low)}</td>
    </tr>`,
    )
    .join('');

  const crossRowsHtml = crossAssets
    .map(
      (a) => `<tr>
      <td><b>${esc(a.name)}</b></td>
      <td>${esc(a.category || '--')}</td>
      <td class="num ${pctCls(a.period_pct)}"><b>${fmtP(a.period_pct)}</b></td>
      <td class="num down">${esc(a.max_drawdown_pct)}%</td>
    </tr>`,
    )
    .join('');

  // Page 2: 行业 Top 10 / Bottom 10 + 周期节奏
  const indTopHtml = (industries.top || [])
    .slice(0, 8)
    .map(
      (r: any, i: number) => `<tr>
      <td class="muted">${i + 1}</td>
      <td><b>${esc(r.name)}</b></td>
      <td class="num up"><b>${fmtP(r.period_pct)}</b></td>
      <td class="num">${r.avg_crowding_pct != null ? `${Number(r.avg_crowding_pct).toFixed(2)}%` : '--'}</td>
      <td class="num ${pctCls(r.sum_net_inflow_yi)}">${r.sum_net_inflow_yi != null ? `${Number(r.sum_net_inflow_yi) >= 0 ? '+' : ''}${Number(r.sum_net_inflow_yi).toFixed(1)}` : '--'}</td>
    </tr>`,
    )
    .join('');

  const indBotHtml = (industries.bottom || [])
    .slice(0, 8)
    .map(
      (r: any, i: number) => `<tr>
      <td class="muted">${i + 1}</td>
      <td><b>${esc(r.name)}</b></td>
      <td class="num ${pctCls(r.period_pct)}"><b>${fmtP(r.period_pct)}</b></td>
      <td class="num">${r.avg_crowding_pct != null ? `${Number(r.avg_crowding_pct).toFixed(2)}%` : '--'}</td>
      <td class="num ${pctCls(r.sum_net_inflow_yi)}">${r.sum_net_inflow_yi != null ? `${Number(r.sum_net_inflow_yi) >= 0 ? '+' : ''}${Number(r.sum_net_inflow_yi).toFixed(1)}` : '--'}</td>
    </tr>`,
    )
    .join('');

  const weeklyRhythmHtml =
    granularity === 'weekly' && weeklyRhythm.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>上周周一至周五逐日节奏明细</span></div>
          <table>
            <thead><tr><th>交易日</th><th class="num">上证综指</th><th class="num">创业板指</th><th class="num">两市成交(亿)</th><th class="num">情绪温度</th></tr></thead>
            <tbody>${weeklyRhythm
              .map(
                (d) => `<tr>
                <td><b>${esc(d.weekday)}</b> (${esc(d.date)})</td>
                <td class="num ${pctCls(d.sh_pct)}">${fmtP(d.sh_pct)}</td>
                <td class="num ${pctCls(d.cy_pct)}">${fmtP(d.cy_pct)}</td>
                <td class="num">${d.turnover_yi != null ? Math.round(d.turnover_yi) : '--'}</td>
                <td class="num">${d.sentiment_temp != null ? `${Math.round(d.sentiment_temp)}°` : '--'}</td>
              </tr>`,
              )
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  const annualQuartersHtml =
    granularity === 'annual' && annualQuarters.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>去年 Q1~Q4 季度节奏拆解</span></div>
          <table>
            <thead><tr><th>季度</th><th class="num">沪深300</th><th class="num">创业板指</th><th class="num">沪深300最大回撤</th><th>风格特征</th></tr></thead>
            <tbody>${annualQuarters
              .map(
                (q) => `<tr>
                <td><b>${esc(q.quarter)}</b></td>
                <td class="num ${pctCls(q.hs300_pct)}"><b>${fmtP(q.hs300_pct)}</b></td>
                <td class="num ${pctCls(q.cy_pct)}"><b>${fmtP(q.cy_pct)}</b></td>
                <td class="num down">${esc(q.hs300_max_dd)}%</td>
                <td>${esc(q.style_note)}</td>
              </tr>`,
              )
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  // Page 3: 6 维宏观二阶导完整台账表 + ERP 标尺 + 传导矩阵
  const erpPct = typeof erp.erp_percentile_5y === 'number' ? Math.max(0, Math.min(100, erp.erp_percentile_5y)) : null;
  const macroLedgerRows = [
    ['沪深300 ERP 股权风险溢价', erp.erp_pct != null ? `${erp.erp_pct}%` : '--', erpPct != null ? `近5年 ${erpPct}% 分位 · PE ${erp.hs300_pe}x` : '--', '权益相对无风险债赔率锚'],
    ['中债 10Y / 期限利差', erp.cn10y_yield != null ? `${erp.cn10y_yield}%` : '--', `10Y-2Y ${erp.cn_10y_2y_spread_bp ?? '--'}bp`, '国内无风险利率与复苏预期'],
    ['美债 10Y / 中美利差', erp.us10y_yield != null ? `${erp.us10y_yield}%` : '--', `中美利差 ${erp.cn_us_spread_bp ?? '--'}bp · 汇率 ${erp.usd_cny ?? '--'}`, '全球成长估值折现锚与外资约束'],
    ['制造业 PMI（3月斜率）', cyc.mfg_pmi != null ? `${cyc.mfg_pmi}` : '--', `3月变化 ${cyc.pmi_3m_slope ?? '--'}`, '实体景气二阶导方向'],
    ['出口同比与预期差', cyc.exports_yoy != null ? `${cyc.exports_yoy}%` : '--', cyc.exports_surprise != null ? `预期差 ${cyc.exports_surprise >= 0 ? '+' : ''}${cyc.exports_surprise}pct` : '--', '外需韧性与出海制造盈利验证'],
    ['M1-M2 剪刀差与融资', liq.m1_m2_scissors != null ? `${liq.m1_m2_scissors}%` : '--', `3月变化 ${liq.m1_m2_3m_slope ?? '--'}pct · 融资 ${liq.margin_balance_yi ?? '--'}亿`, '实体信用活化与场内杠杆偏好'],
  ]
    .map(
      (r) => `<tr><td><b>${esc(r[0])}</b></td><td class="num"><b>${esc(r[1])}</b></td><td class="num">${esc(r[2])}</td><td class="muted">${esc(r[3])}</td></tr>`,
    )
    .join('');

  const transRowsHtml = transmission
    .map(
      (t) => `<tr>
      <td><b>${esc(t.bucket)}</b></td>
      <td><span class="pill">${esc(t.stance)}</span></td>
      <td>${esc(t.macro_driver)}</td>
      <td class="muted">${esc(t.watch_trigger || '')}</td>
    </tr>`,
    )
    .join('');

  // Page 4: 年报矩阵 / 路线图 / 催化日历 / 主笔打法
  const annualMatrixHtml =
    granularity === 'annual' && annualMatrix?.available && (annualMatrix.rows || []).length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>下年沪深300 白盒赔率测算矩阵（PE分位 × EPS增速）</span><span class="muted">当前基准 PE ${esc(annualMatrix.current_pe)}x</span></div>
          <table>
            <thead><tr><th>估值假设 \\ 盈利增速</th>${(annualMatrix.col_headers || []).map((h: string) => `<th class="num">${esc(h)}</th>`).join('')}</tr></thead>
            <tbody>${(annualMatrix.rows || [])
              .map(
                (row: any) => `<tr>
                <td><b>${esc(row.row_label)}</b>（${esc(row.target_pe)}x）</td>
                ${(row.cells || [])
                  .map(
                    (c: any) =>
                      `<td class="num ${pctCls(c.return_pct)}"><b>${Number(c.return_pct) >= 0 ? '+' : ''}${esc(c.return_pct)}%</b></td>`,
                  )
                  .join('')}
              </tr>`,
              )
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  const annualRoadmapHtml =
    granularity === 'annual' && annualRoadmap.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>下年四季政策与财报路线图</span></div>
          <table>
            <thead><tr><th style="width:18%;">季度</th><th style="width:22%;">阶段主线</th><th>关键宏观与业绩节点</th></tr></thead>
            <tbody>${annualRoadmap
              .map(
                (r: any) => `<tr>
                <td><b>${esc(r.quarter)}</b></td>
                <td><b>${esc(r.theme)}</b></td>
                <td>${esc(Array.isArray(r.milestones) ? r.milestones.join('；') : r.milestones)}</td>
              </tr>`,
              )
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  const calendarHtml =
    upcomingCal.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>展望期重要宏观催化日历（${esc(bounds.forecast_label || '近期')}）</span>${
            granularity === 'weekly' && ipoDigest?.available ? `<span class="muted">打新雷达：${esc(ipoDigest.summary)}</span>` : ''
          }</div>
          <table>
            <thead><tr><th style="width:16%;">日期</th><th style="width:12%;">地区</th><th>重磅宏观事件 / 催化节点</th></tr></thead>
            <tbody>${upcomingCal
              .slice(0, 10)
              .map((ev) => `<tr><td class="num">${esc(ev.date)} ${esc(ev.time || '')}</td><td><b>${esc(ev.region)}</b></td><td>${esc(ev.event)}</td></tr>`)
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  // P0: 历史观点记分牌（最近 4~6 期）
  const trackRecordHtml =
    trackRecord.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>历史观点记分牌（最近 ${trackRecord.length} 期回溯对照）</span><span class="muted">实盘客观验真</span></div>
          <table>
            <thead><tr><th style="width:13%;">发布日</th><th style="width:16%;">展望窗口</th><th>当期核心定调</th><th class="num" style="width:12%;">后续沪深300</th><th class="num" style="width:12%;">后续创业板</th></tr></thead>
            <tbody>${trackRecord
              .map(
                (r: any) => `<tr>
                <td class="num muted">${esc(r.report_date)}</td>
                <td class="muted">${esc(r.forecast_label || '--')}</td>
                <td>${esc(r.stance || '--')}</td>
                <td class="num ${pctCls(r.hs300_pct)}"><b>${fmtP(r.hs300_pct)}</b></td>
                <td class="num ${pctCls(r.cy_pct)}"><b>${fmtP(r.cy_pct)}</b></td>
              </tr>`,
              )
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  // P2: 宏观 → 行业 → 逻辑库三级穿透跟踪表（全周期生效）
  const thesesHtml =
    thesesBrief.length > 0
      ? `<div class="box avoid-break">
          <div class="box-head"><span>核心逻辑库三级穿透跟踪（宏观→行业→在轨标的）</span><span class="muted">共 ${thesesBrief.length} 条跟踪中</span></div>
          <table>
            <thead><tr><th style="width:16%;">标的</th><th style="width:9%;">立场</th><th style="width:33%;">核心逻辑</th><th>验证路标 / 证伪底线</th><th style="width:10%;">状态</th></tr></thead>
            <tbody>${thesesBrief
              .map((t: any) => {
                const st = String(t.trigger_status || 'normal');
                const stTxt = st === 'falsified' ? '触发证伪' : st === 'target_hit' ? '触及目标' : '在轨跟踪';
                const stCls = st === 'falsified' ? 'down' : st === 'target_hit' ? 'up' : 'muted';
                return `<tr>
                  <td><b>${esc(t.name || t.title || '--')}</b>${t.code ? `<div class="muted" style="font-size:9.5px;">${esc(t.code)}</div>` : ''}</td>
                  <td><span class="pill">${esc(t.stance || '观察')}</span></td>
                  <td>${esc(t.core_thesis || t.summary || '--')}</td>
                  <td class="muted">${t.verify_signposts ? `<div>✓ ${esc(t.verify_signposts)}</div>` : ''}${t.falsify_triggers ? `<div>✕ ${esc(t.falsify_triggers)}</div>` : ''}</td>
                  <td class="${stCls}"><b>${stTxt}</b></td>
                </tr>`;
              })
              .join('')}</tbody>
          </table>
        </div>`
      : '';

  // P1: VIP 客户专属第 5 页（宏微合订持仓体检）
  const vipPageHtml =
    vipHoldings.length > 0
      ? `
  <!-- PAGE 5: VIP 客户专属持仓健康度体检（宏微合订专页） -->
  <div class="page page-break">
    <div class="section-bar">
      <h2>05｜VIP 持仓健康度体检（宏微合订专页）</h2>
      <span>${vipClientName ? `敬呈：${esc(vipClientName)} · ` : ''}四层基本面引擎实时诊断</span>
    </div>
    <div class="box avoid-break">
      <div class="box-head">
        <span>专属持仓基本面与风控全景体检表（共 ${vipHoldings.length} 只）</span>
        <span class="muted">估值坐标 · 盈利现金流 · 机构一致预期 · 排雷雷达</span>
      </div>
      <table>
        <thead>
          <tr>
            <th style="width:16%;">标的 / 估值范式</th>
            <th class="num" style="width:12%;">现价 / 涨跌</th>
            <th style="width:20%;">估值坐标</th>
            <th style="width:22%;">盈利与现金流质量</th>
            <th>综合体检与排雷提示</th>
          </tr>
        </thead>
        <tbody>${vipHoldings
          .map((item: any) => {
            const val = item.valuation || {};
            const df = item.deep_fundamentals || {};
            const q = df.quality || {};
            const cons = df.consensus || {};
            const rr = df.risk_radar || {};
            const verd = df.verdict || {};
            const flags: string[] = Array.isArray(rr.flags) ? rr.flags : [];
            const peStr = val.pe_ttm != null ? `PE ${Number(val.pe_ttm).toFixed(1)}x` : 'PE --';
            const pbStr = val.pb != null ? `PB ${Number(val.pb).toFixed(2)}x` : 'PB --';
            const pct5 = val.pe_pct_5y != null ? `5年${Math.round(Number(val.pe_pct_5y))}%分位` : '';
            const roeStr = q.roe != null ? `ROE ${Number(q.roe).toFixed(1)}%` : 'ROE --';
            const ocfStr = q.ocf_to_ni != null ? `净现比 ${Number(q.ocf_to_ni).toFixed(2)}` : '';
            const divStr = q.dividend_yield != null ? `股息 ${Number(q.dividend_yield).toFixed(2)}%` : '';
            const upsideStr = cons.target_upside_pct != null ? `一致预期空间 ${Number(cons.target_upside_pct) >= 0 ? '+' : ''}${Number(cons.target_upside_pct).toFixed(1)}%` : '';
            return `<tr>
              <td><b>${esc(item.name || item.code || '--')}</b><div class="muted" style="font-size:9.5px;">${esc(item.code || '')} · ${esc(item.paradigm?.name || '综合范式')}</div></td>
              <td class="num"><b>${item.price != null ? esc(item.price) : '--'}</b><div class="${pctCls(item.pct)}" style="font-size:9.8px;">${fmtP(item.pct)}</div></td>
              <td><div><b>${peStr}</b> · ${pbStr}</div><div class="muted" style="font-size:9.8px;">${esc(pct5 || val.summary || '')}</div></td>
              <td><div><b>${roeStr}</b> ${ocfStr ? `· ${ocfStr}` : ''}</div><div class="muted" style="font-size:9.8px;">${divStr || (q.gross_margin != null ? `毛利率 ${Number(q.gross_margin).toFixed(1)}%` : '--')}</div></td>
              <td>
                <div>${verd.score != null ? `<span class="pill">${esc(verd.score)}分 · ${esc(verd.label || '')}</span> ` : ''}${esc(verd.one_liner || val.summary || '--')}</div>
                ${upsideStr ? `<div class="muted" style="font-size:9.8px;">${esc(upsideStr)}</div>` : ''}
                ${flags.length > 0 ? `<div class="down" style="font-size:9.8px; margin-top:2px;">⚠ 排雷提示：${esc(flags.slice(0, 2).join('；'))}</div>` : ''}
              </td>
            </tr>`;
          })
          .join('')}</tbody>
      </table>
    </div>
    <div class="doc-footer">
      <span>专属体检说明：以上持仓诊断数据均基于公开财报与市场行情实时测算，旨在辅助审视组合与当前「${esc(macro.regime_label || '宏观环境')}」的匹配度，不构成个股买卖指令。</span>
      <span style="white-space:nowrap;"><b>${esc(cfg.author_tag || '投研服务专席')}</b> · VIP 定制专页</span>
    </div>
  </div>`
      : '';

  const focusDirsHtml = (adv.focus_directions || [])
    .map(
      (d: any, i: number) => `<div class="dir-card">
      <div class="dir-title"><span class="dir-num">0${i + 1}</span> ${esc(d.direction)}</div>
      <div class="dir-body">${hi(d.why)}</div>
      ${d.anchor ? `<div class="dir-anchor">跟踪锚点：${hi(d.anchor)}</div>` : ''}
    </div>`,
    )
    .join('');

  const runningTitle = esc(cleanFullTitle);
  const runningAuthor = esc(`${cfg.author_tag || '投研服务专席'} · 仅供投研交流参考`);

  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>${esc(docTitle)}</title>
<style>
  @page {
    size: A4;
    margin: 16mm 13mm 16mm 13mm;
    @top-left {
      content: "${runningTitle}";
      font-size: 8.5px;
      color: ${themeVars.muted};
    }
    @top-right {
      content: "${esc(anchorText)}";
      font-size: 8.5px;
      color: ${themeVars.muted};
    }
    @bottom-left {
      content: "${runningAuthor}";
      font-size: 8.5px;
      color: ${themeVars.muted};
    }
    @bottom-right {
      content: "第 " counter(page) " / " counter(pages) " 页";
      font-size: 8.5px;
      font-weight: 700;
      color: ${themeVars.muted};
    }
  }
  @page :first {
    @top-left { content: none; }
    @top-right { content: none; }
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: ${themeVars.pageBg};
    color: ${themeVars.text};
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    font-size: 11.5px;
    line-height: 1.62;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }
  .page {
    width: 100%;
    max-width: 780px;
    margin: 0 auto;
    padding: 8px 4px;
  }
  .page-break {
    page-break-before: always;
    break-before: page;
  }
  .avoid-break {
    page-break-inside: avoid;
    break-inside: avoid;
  }
  .cover-banner {
    background: ${themeVars.heroBg};
    color: #F8FAFC;
    padding: 26px 26px 22px;
    border-radius: 10px;
    border-bottom: 3px solid ${isDark ? '#E5C77A' : '#F59E0B'};
    margin-bottom: 16px;
  }
  .cover-kicker {
    display: flex;
    justify-content: space-between;
    font-size: 10.5px;
    letter-spacing: 1px;
    color: ${isDark ? '#E5C77A' : '#FCD34D'};
    font-weight: 700;
    margin-bottom: 10px;
  }
  .cover-title {
    font-size: 24px;
    font-weight: 900;
    letter-spacing: 0.5px;
    margin: 0 0 8px 0;
  }
  .cover-anchor {
    display: inline-block;
    background: rgba(255,255,255,0.12);
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 11px;
    margin-bottom: 14px;
  }
  .cover-summary {
    font-size: 12.8px;
    line-height: 1.72;
    border-left: 3px solid ${isDark ? '#E5C77A' : '#FCD34D'};
    padding-left: 12px;
    color: rgba(248,250,252,0.95);
  }
  .section-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-bottom: 2px solid ${themeVars.accent};
    padding-bottom: 5px;
    margin: 0 0 12px 0;
  }
  .section-bar h2 {
    margin: 0;
    font-size: 15px;
    font-weight: 800;
    color: ${themeVars.accent};
  }
  .section-bar span {
    font-size: 10.5px;
    color: ${themeVars.muted};
  }
  .box {
    background: ${themeVars.cardBg};
    border: 1px solid ${themeVars.border};
    border-radius: 7px;
    padding: 10px 12px;
    margin-bottom: 11px;
  }
  .box-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 12px;
    font-weight: 700;
    color: ${themeVars.text};
    margin-bottom: 7px;
  }
  .legend-row { display: flex; gap: 10px; flex-wrap: wrap; font-size: 10px; font-weight: 500; }
  .legend-item { display: inline-flex; align-items: center; gap: 4px; color: ${themeVars.sub}; }
  .legend-item i { display: inline-block; width: 8px; height: 2.5px; border-radius: 2px; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 10.8px;
  }
  th, td {
    padding: 5.5px 7px;
    border-bottom: 1px solid ${themeVars.border};
    text-align: left;
  }
  th {
    background: ${themeVars.subtleBg};
    color: ${themeVars.muted};
    font-weight: 700;
  }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .up { color: ${themeVars.up}; }
  .down { color: ${themeVars.down}; }
  .muted { color: ${themeVars.muted}; }
  .hi-up { color: ${themeVars.up}; background: ${isDark ? 'rgba(248,113,113,0.16)' : 'rgba(220,38,38,0.08)'}; padding: 0 3px; border-radius: 3px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-down { color: ${themeVars.down}; background: ${isDark ? 'rgba(52,211,153,0.16)' : 'rgba(5,150,105,0.08)'}; padding: 0 3px; border-radius: 3px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-num { color: ${isDark ? '#FDE68A' : '#0F1D3A'}; background: ${isDark ? 'rgba(253,230,138,0.12)' : 'rgba(15,23,42,0.06)'}; padding: 0 3px; border-radius: 3px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-key { color: ${isDark ? '#FDE68A' : '#1E3A8A'}; background: ${isDark ? 'rgba(253,230,138,0.14)' : 'rgba(29,78,216,0.08)'}; padding: 0 3px; border-radius: 3px; font-weight: 700; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .prose-title { font-size: 13px; font-weight: 800; margin-bottom: 5px; color: ${themeVars.text}; }
  .prose { font-size: 11.8px; line-height: 1.72; color: ${themeVars.sub}; margin: 0 0 8px 0; }
  .pill {
    display: inline-block;
    padding: 1px 7px;
    border-radius: 999px;
    background: ${themeVars.subtleBg};
    border: 1px solid ${themeVars.border};
    font-size: 10px;
    font-weight: 700;
  }
  .ruler-track {
    position: relative;
    height: 10px;
    border-radius: 5px;
    background: linear-gradient(90deg, #10B981 0%, #F59E0B 50%, #EF4444 100%);
    margin: 6px 0 4px;
  }
  .ruler-pin {
    position: absolute;
    top: -2px;
    width: 12px;
    height: 14px;
    border-radius: 3px;
    background: ${isDark ? '#F8FAFC' : '#0F172A'};
    border: 2px solid ${isDark ? '#0F172A' : '#FFFFFF'};
  }
  .stance-box {
    background: ${isDark ? 'rgba(212,180,106,0.12)' : '#FDFBF7'};
    border: 1px solid ${isDark ? 'rgba(212,180,106,0.38)' : '#E7D4AF'};
    border-left: 4px solid ${isDark ? '#E5C77A' : '#B45309'};
    border-radius: 6px;
    padding: 10px 13px;
    font-size: 13.5px;
    font-weight: 800;
    color: ${isDark ? '#FDE68A' : '#92400E'};
    margin-bottom: 10px;
  }
  .dir-card {
    background: ${themeVars.subtleBg};
    border: 1px solid ${themeVars.border};
    border-radius: 6px;
    padding: 8px 10px;
  }
  .dir-title { font-size: 12px; font-weight: 800; margin-bottom: 3px; }
  .dir-num { color: ${themeVars.accent}; margin-right: 4px; }
  .dir-body { font-size: 11px; color: ${themeVars.sub}; line-height: 1.58; }
  .dir-anchor { font-size: 10px; color: ${themeVars.muted}; margin-top: 4px; padding-top: 4px; border-top: 1px dashed ${themeVars.border}; }
  .call-warn { border-left: 3px solid #D97706; background: ${themeVars.subtleBg}; padding: 8px 10px; border-radius: 5px; font-size: 11.2px; }
  .call-risk { border-left: 3px solid #DC2626; background: ${themeVars.subtleBg}; padding: 8px 10px; border-radius: 5px; font-size: 11.2px; }
  .doc-footer {
    margin-top: 14px;
    padding-top: 8px;
    border-top: 1px solid ${themeVars.border};
    display: flex;
    justify-content: space-between;
    gap: 12px;
    font-size: 9.8px;
    color: ${themeVars.muted};
  }
  ul { margin: 4px 0 0 18px; padding: 0; }
  li { margin-bottom: 4px; color: ${themeVars.sub}; }
</style>
</head>
<body>

  <!-- PAGE 1: 机构封面与执行摘要 -->
  <div class="page">
    <div class="cover-banner">
      <div class="cover-kicker">
        <span>${esc(meta.horizon_tag || '周期战略研报')} · INSTITUTIONAL STRATEGY REPORT</span>
        <span>${esc(cfg.author_tag || '投研服务专席')}</span>
      </div>
      <h1 class="cover-title">${esc(cleanFullTitle)}</h1>
      <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
        <div class="cover-anchor">${esc(anchorText)}</div>
        ${vipClientName ? `<div class="cover-anchor" style="background:rgba(245,158,11,0.28); border:1px solid rgba(252,211,77,0.65); color:#FEF3C7; font-weight:700;">敬呈：${esc(vipClientName)} 专属定制版</div>` : ''}
      </div>
      <div class="cover-summary">${hi(reportView?.executive_summary || '暂无总定调')}</div>
    </div>

    <div class="box avoid-break">
      <div class="box-head">
        <span>核心宽基指数区间表现总览（含深证综指）</span>
        <span class="muted">日均成交 ${turnover?.avg_turnover_yi ? `${Math.round(turnover.avg_turnover_yi)} 亿元` : '--'}${
          turnover?.diff_pct != null ? `（环比 ${turnover.diff_pct >= 0 ? '+' : ''}${turnover.diff_pct}%）` : ''
        }</span>
      </div>
      <table>
        <thead><tr><th>核心指数</th><th class="num">期末收盘</th><th class="num">区间涨跌</th><th class="num">最大回撤</th><th class="num">区间高/低点</th></tr></thead>
        <tbody>${idxRowsHtml}</tbody>
      </table>
    </div>

    ${
      crossAssets.length > 0
        ? `<div class="box avoid-break">
            <div class="box-head"><span>全球大类资产同期坐标（人民币场内 ETF 口径）</span><span class="muted">跨资产比价参照</span></div>
            <table>
              <thead><tr><th>大类资产</th><th>资产属性</th><th class="num">区间涨跌</th><th class="num">区间最大回撤</th></tr></thead>
              <tbody>${crossRowsHtml}</tbody>
            </table>
          </div>`
        : ''
    }

    <div class="box avoid-break">
      <div class="box-head"><span>本期研报导览</span><span class="muted">宏观坐标：${esc(macro.regime_label || '观察期')}</span></div>
      <div class="grid-2" style="font-size:11px; color:${themeVars.sub};">
        <div><b>01 谁涨了、谁跌了</b>：宽基指数表现、盈利估值拆解、领涨领跌行业</div>
        <div><b>02 为什么这么走</b>：大白话宏观解读、资金面与估值赔率对照</div>
        <div><b>03 接下来看什么</b>：下阶段推演、重点观察信号与关键时间节点${granularity === 'annual' ? '（含赔率矩阵）' : ''}</div>
        <div><b>04 ${esc(bounds.forecast_short ? `${bounds.forecast_short}操作思路` : '后续操作思路')}</b>：直接结论、重点方向、需要避开的坑与修正线</div>
        ${vipHoldings.length > 0 ? `<div style="grid-column:1 / -1;"><b>05 VIP 持仓健康度体检</b>：${vipClientName ? `${esc(vipClientName)} ` : ''}专属 ${vipHoldings.length} 只持仓四层基本面与排雷诊断</div>` : ''}
      </div>
    </div>
  </div>

  <!-- PAGE 2: 01 谁涨了、谁跌了 -->
  <div class="page page-break">
    <div class="section-bar">
      <h2>01｜谁涨了、谁跌了</h2>
      <span>${esc(bounds.review_short || '本期')}复盘 · 指数走势 · 行业强弱</span>
    </div>

    ${buildNormalizedCurveSvgString(data?.index_chart, isDark)}

    ${
      attribution?.available
        ? `<div class="box avoid-break">
            <div class="box-head">
              <span>沪深300 涨跌归因拆解（${esc(attribution.driver_label)}）</span>
              <span class="num ${pctCls(attribution.total_pct)}"><b>区间总涨跌 ${fmtP(attribution.total_pct)}</b></span>
            </div>
            <div class="grid-2">
              <div>估值 PE 贡献：<b class="${pctCls(attribution.pe_contribution_pct)}">${fmtP(attribution.pe_contribution_pct)}</b>（${esc(attribution.start_pe)}x → ${esc(attribution.end_pe)}x）</div>
              <div>盈利 EPS 贡献：<b class="${pctCls(attribution.eps_contribution_pct)}">${fmtP(attribution.eps_contribution_pct)}</b>（基本面盈利兑现）</div>
            </div>
          </div>`
        : ''
    }

    ${weeklyRhythmHtml}
    ${annualQuartersHtml}

    <div class="grid-2 avoid-break" style="margin-bottom:11px;">
      <div class="box" style="margin-bottom:0;">
        <div class="box-head"><span class="up">同花顺行业领涨前八（区间复利）</span></div>
        <table>
          <thead><tr><th>#</th><th>行业</th><th class="num">复利</th><th class="num">拥挤度</th><th class="num">主力(亿)</th></tr></thead>
          <tbody>${indTopHtml}</tbody>
        </table>
      </div>
      <div class="box" style="margin-bottom:0;">
        <div class="box-head"><span class="down">同花顺行业回调靠前（风险释放）</span></div>
        <table>
          <thead><tr><th>#</th><th>行业</th><th class="num">复利</th><th class="num">拥挤度</th><th class="num">主力(亿)</th></tr></thead>
          <tbody>${indBotHtml}</tbody>
        </table>
      </div>
    </div>

    <div class="box avoid-break">
      ${
        priorVerif.has_prior
          ? `<div style="margin-bottom:8px; padding:6px 9px; border-left:3px solid ${themeVars.accent}; background:${themeVars.subtleBg}; font-size:11px;">
              <b>上期观点验真（${esc(priorVerif.prior_date)}）</b>：前瞻「${esc(priorVerif.prior_thesis)}」｜<b>${esc(priorVerif.actual_outcome)}</b>
            </div>`
          : ''
      }
      <div class="prose-title">${hi(rev.headline || '区间复盘结论')}</div>
      <p class="prose">${hi(rev.recap || '')}</p>
      ${
        styleDiag?.style_tag
          ? `<div style="font-size:10.8px; color:${themeVars.muted}; margin-bottom:5px;">
              市场结构诊断：<b>${esc(styleDiag.style_tag)}</b> · ${esc(styleDiag.structure_tag)}（成长-大盘剪刀差 ${fmtP(styleDiag.growth_vs_value)}${
                styleDiag.industry_dispersion != null ? ` · 行业首尾极差 ${styleDiag.industry_dispersion}%` : ''
              }${styleDiag.avg_up_ratio_pct != null ? ` · 日均红盘率 ${styleDiag.avg_up_ratio_pct}%` : ''}）
            </div>`
          : ''
      }
      ${
        (rev.anomalies || []).length > 0
          ? `<ul>${(rev.anomalies || []).map((a: string) => `<li>${hi(a)}</li>`).join('')}</ul>`
          : ''
      }
    </div>

    ${trackRecordHtml}
  </div>

  <!-- PAGE 3: 02 为什么这么走 -->
  <div class="page page-break">
    <div class="section-bar">
      <h2>02｜为什么这么走</h2>
      <span>宏观与资金大白话 · ${esc(macro.regime_label || '观察期')}</span>
    </div>

    ${
      erpPct != null
        ? `<div class="box avoid-break">
            <div class="box-head">
              <span>沪深300 股权风险溢价（ERP）近5年赔率标尺</span>
              <span class="num ${erpPct >= 65 ? 'up' : ''}"><b>ERP ${esc(erp.erp_pct)}% · ${erpPct}%分位（PE ${esc(erp.hs300_pe)}x）</b></span>
            </div>
            <div class="ruler-track"><div class="ruler-pin" style="left:calc(${erpPct}% - 6px);"></div></div>
            <div style="display:flex; justify-content:space-between; font-size:9.8px; color:${themeVars.muted};">
              <span>0% 偏贵拥挤区</span><span>50% 历史中枢</span><span>100% 高赔率击球区</span>
            </div>
          </div>`
        : ''
    }

    ${
      (compass.pillars || []).length > 0
        ? `<div class="box avoid-break">
            <div class="box-head"><span>四维宏观定价罗盘（0~100定量评分）</span></div>
            <div class="grid-4" style="margin-bottom:7px;">
              ${(compass.pillars || [])
                .map(
                  (p: any) => `<div style="background:${themeVars.subtleBg}; padding:7px 9px; border-radius:6px;">
                  <div style="display:flex; justify-content:space-between; font-size:10.5px;"><span>${esc(p.label)}</span><b>${esc(p.score)}分</b></div>
                  <div style="font-size:9.5px; color:${themeVars.muted}; margin-top:2px;">${esc(p.hint)}</div>
                </div>`,
                )
                .join('')}
            </div>
            ${compass.core_contradiction ? `<div style="font-size:11.2px; font-weight:700;">${esc(compass.core_contradiction)}</div>` : ''}
          </div>`
        : ''
    }

    <div class="box avoid-break">
      <div class="box-head"><span>6 维宏观二阶导完整监测台账</span></div>
      <table>
        <thead><tr><th>核心宏观指标</th><th class="num">最新值</th><th class="num">二阶导斜率 / 分位 / 预期差</th><th>资产定价含义</th></tr></thead>
        <tbody>${macroLedgerRows}</tbody>
      </table>
    </div>

    ${
      transmission.length > 0
        ? `<div class="box avoid-break">
            <div class="box-head"><span>宏观象限 → 四大资产/风格传导矩阵</span></div>
            <table>
              <thead><tr><th style="width:18%;">资产/风格</th><th style="width:18%;">景气定调</th><th>核心宏观驱动</th><th style="width:28%;">反转观察锚</th></tr></thead>
              <tbody>${transRowsHtml}</tbody>
            </table>
          </div>`
        : ''
    }

    <div class="box avoid-break">
      <div class="prose-title">${hi(mac.headline || '宏观与资金解读')}</div>
      <p class="prose">${hi(mac.analysis || '')}</p>
    </div>
  </div>

  <!-- PAGE 4: 03 接下来看什么 + 04 后续操作思路 -->
  <div class="page page-break">
    <div class="section-bar">
      <h2>03｜接下来看什么</h2>
      <span>${esc(bounds.forecast_short || '下阶段')}观察重点 · 关键节点</span>
    </div>

    <div class="box avoid-break">
      <div class="prose-title">${hi(out.headline || '下阶段核心判断')}</div>
      <p class="prose"><b>核心判断：</b>${hi(out.base_case || '')}</p>
      <div class="grid-2">
        <div class="dir-card"><b class="up">走强信号：</b>${hi(out.upside_catalyst || '--')}</div>
        <div class="call-risk"><b class="down">风险底线：</b>${hi(out.pressure_scenario || '--')}</div>
      </div>
    </div>

    ${annualMatrixHtml}
    ${annualRoadmapHtml}
    ${calendarHtml}
    ${thesesHtml}

    <div class="section-bar" style="margin-top:14px;">
      <h2>04｜${esc(bounds.forecast_short ? `${bounds.forecast_short}操作思路` : '后续操作思路')}</h2>
      <span>直接给结论 · 附风险底线</span>
    </div>

    <div class="box avoid-break">
      ${adv.stance_headline ? `<div class="stance-box">${hi(adv.stance_headline)}</div>` : ''}
      ${adv.primary_playbook ? `<p class="prose" style="color:${themeVars.text}; font-size:12px;">${hi(adv.primary_playbook)}</p>` : ''}
      ${focusDirsHtml ? `<div class="grid-2" style="margin-bottom:10px;">${focusDirsHtml}</div>` : ''}
      <div class="grid-2">
        ${adv.trap_to_avoid ? `<div class="call-warn"><b style="color:#D97706;">需要避开的坑：</b>${hi(adv.trap_to_avoid)}</div>` : ''}
        ${adv.wrong_if ? `<div class="call-risk"><b style="color:#DC2626;">看错与修正线：</b>${hi(adv.wrong_if)}</div>` : ''}
      </div>
    </div>

    <div class="doc-footer">
      <span>${esc(cfg.compliance_footer || '风险提示：以上内容基于公开数据整理，仅供投研交流参考，不构成具体证券买卖建议或收益承诺。')}</span>
      <span style="white-space:nowrap;"><b>${esc(cfg.author_tag || '投研服务专席')}</b> · ${esc(reportView?.updated_at || '')}</span>
    </div>
  </div>
  ${vipPageHtml}

</body>
</html>`;
}
