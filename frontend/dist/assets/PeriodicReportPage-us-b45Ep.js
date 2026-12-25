import{r as h,j as e}from"./vendor-markdown-BRgScsH5.js";import{I as Pe,b as ze,S as ke,T as Xe,i as ve,B as me,j as Re,o as qe,h as je,e as ne,y as S,am as Qe,l as Ze,x as Ke}from"./index-QQOcERM3.js";import{R as es}from"./BulbOutlined-Cc72Su0C.js";import{R as ss}from"./UpOutlined-BGy5js-o.js";import{R as ts,S as is}from"./index-B5Yubu1x.js";import{R as as}from"./SaveOutlined-KgdQ69xG.js";import{R as ns}from"./FileTextOutlined-Cof7u_o4.js";import{P as rs}from"./index-B9_EGo9Q.js";import{R as ls}from"./DeleteOutlined-C0rV7V-b.js";import{a as os,e as cs}from"./cardExport-bWkm_gQ8.js";import{R as Se}from"./RobotOutlined-BXyOJTzN.js";import{D as ds}from"./index-D_bqqwXl.js";import{R as ps}from"./DatabaseOutlined-CSJ-00Mg.js";import"./index-CV3z1tqz.js";var ms={icon:{tag:"svg",attrs:{viewBox:"64 64 896 896",focusable:"false"},children:[{tag:"path",attrs:{d:"M531.3 574.4l.3-1.4c5.8-23.9 13.1-53.7 7.4-80.7-3.8-21.3-19.5-29.6-32.9-30.2-15.8-.7-29.9 8.3-33.4 21.4-6.6 24-.7 56.8 10.1 98.6-13.6 32.4-35.3 79.5-51.2 107.5-29.6 15.3-69.3 38.9-75.2 68.7-1.2 5.5.2 12.5 3.5 18.8 3.7 7 9.6 12.4 16.5 15 3 1.1 6.6 2 10.8 2 17.6 0 46.1-14.2 84.1-79.4 5.8-1.9 11.8-3.9 17.6-5.9 27.2-9.2 55.4-18.8 80.9-23.1 28.2 15.1 60.3 24.8 82.1 24.8 21.6 0 30.1-12.8 33.3-20.5 5.6-13.5 2.9-30.5-6.2-39.6-13.2-13-45.3-16.4-95.3-10.2-24.6-15-40.7-35.4-52.4-65.8zM421.6 726.3c-13.9 20.2-24.4 30.3-30.1 34.7 6.7-12.3 19.8-25.3 30.1-34.7zm87.6-235.5c5.2 8.9 4.5 35.8.5 49.4-4.9-19.9-5.6-48.1-2.7-51.4.8.1 1.5.7 2.2 2zm-1.6 120.5c10.7 18.5 24.2 34.4 39.1 46.2-21.6 4.9-41.3 13-58.9 20.2-4.2 1.7-8.3 3.4-12.3 5 13.3-24.1 24.4-51.4 32.1-71.4zm155.6 65.5c.1.2.2.5-.4.9h-.2l-.2.3c-.8.5-9 5.3-44.3-8.6 40.6-1.9 45 7.3 45.1 7.4zm191.4-388.2L639.4 73.4c-6-6-14.1-9.4-22.6-9.4H192c-17.7 0-32 14.3-32 32v832c0 17.7 14.3 32 32 32h640c17.7 0 32-14.3 32-32V311.3c0-8.5-3.4-16.7-9.4-22.7zM790.2 326H602V137.8L790.2 326zm1.8 562H232V136h302v216a42 42 0 0042 42h216v494z"}}]},name:"file-pdf",theme:"outlined"},hs=function(p,g){return h.createElement(Pe,ze({},p,{ref:g,icon:ms}))},us=h.forwardRef(hs),bs={icon:{tag:"svg",attrs:{viewBox:"64 64 896 896",focusable:"false"},children:[{tag:"path",attrs:{d:"M400 317.7h73.9V656c0 4.4 3.6 8 8 8h60c4.4 0 8-3.6 8-8V317.7H624c6.7 0 10.4-7.7 6.3-12.9L518.3 163a8 8 0 00-12.6 0l-112 141.7c-4.1 5.3-.4 13 6.3 13zM878 626h-60c-4.4 0-8 3.6-8 8v154H214V634c0-4.4-3.6-8-8-8h-60c-4.4 0-8 3.6-8 8v198c0 17.7 14.3 32 32 32h684c17.7 0 32-14.3 32-32V634c0-4.4-3.6-8-8-8z"}}]},name:"upload",theme:"outlined"},xs=function(p,g){return h.createElement(Pe,ze({},p,{ref:g,icon:bs}))},gs=h.forwardRef(xs);const{Text:he}=Xe,{TextArea:Ce}=Re,Fe={weekly:"可选（周报默认自动出 80 分初稿）：若本周有明确立场可写 1~2 句定调，例如「本周缩量轮动不改震荡中枢，下周重点观察科技主线放量承接，低位切勿盲目割肉」。",monthly:"推荐填写（月报主笔定调，3 句话即可）：例如「1. 流动性边际宽松但基本面仍处磨底期；2. 行业主线正从纯红利向业绩有支撑的出海与 AI 硬件切换；3. 下月逢放量大阳线再做结构调仓」。",annual:"强烈建议填写（年报主笔核心观点，决定整篇研报的骨架与站位）：写清你对来年宏观周期、估值水位和 2~3 条结构性主线的判断，系统将围绕你的论点组织证据与对客表达。"},vs=({granularity:t,periodKey:p,materials:g,advisorThesis:D,onThesisChange:y,onMaterialsUpdated:A})=>{const[u,b]=h.useState(t!=="weekly"),[C,v]=h.useState(!1),[x,z]=h.useState(!1),[j,_]=h.useState(!1),[w,W]=h.useState(""),[f,N]=h.useState(""),J=h.useRef(null);h.useEffect(()=>{b(t!=="weekly"),_(!1)},[t,p]);const P=g?.items||[],G=g?.advisor_thesis||"",K=D.trim()!==G.trim(),V=async()=>{if(p){v(!0);try{const c=await ne("/api/periodic-reports/materials/thesis",{method:"PUT",body:JSON.stringify({granularity:t,period_key:p,advisor_thesis:D})});c?.materials&&A(c.materials),S.success("主笔核心定调已保存，生成研报时将作为最高优先级主轴")}catch(c){S.error(c.message||"保存定调失败")}finally{v(!1)}}},Q=async c=>{const T=c.target.files?.[0];if(c.target.value="",!(!T||!p)){if(T.size>15*1024*1024){S.error("单个文件不能超过 15MB");return}z(!0);try{const O=await new Promise((M,I)=>{const H=new FileReader;H.onload=()=>M(String(H.result||"")),H.onerror=()=>I(new Error("读取本地文件失败")),H.readAsDataURL(T)}),Y=await ne("/api/periodic-reports/materials",{method:"POST",body:JSON.stringify({granularity:t,period_key:p,title:T.name.replace(/\.(pdf|txt|md)$/i,""),filename:T.name,file_base64:O,auto_distill:!0})});Y?.materials&&A(Y.materials),S.success(`已导入素材《${Y?.item?.title||T.name}》${Y?.item?.ai_distilled?"（已完成 AI 脱水）":""}`)}catch(O){S.error(O.message||"导入研报文件失败")}finally{z(!1)}}},U=async()=>{if(p){if(f.trim().length<20){S.warning("纪要/研报摘录内容至少 20 字");return}z(!0);try{const c=await ne("/api/periodic-reports/materials",{method:"POST",body:JSON.stringify({granularity:t,period_key:p,title:w.trim(),content:f.trim(),source_type:"note",auto_distill:!0})});c?.materials&&A(c.materials),W(""),N(""),_(!1),S.success(`已挂载纪要素材《${c?.item?.title||"外部素材"}》`)}catch(c){S.error(c.message||"保存纪要素材失败")}finally{z(!1)}}},R=async c=>{if(p)try{const T=await ne(`/api/periodic-reports/materials/${encodeURIComponent(c)}?granularity=${encodeURIComponent(t)}&period_key=${encodeURIComponent(p)}`,{method:"DELETE"});T?.materials&&A(T.materials),S.success("已移除该素材")}catch(T){S.error(T.message||"移除失败")}};return e.jsxs("div",{style:{marginTop:10,padding:"8px 12px",borderRadius:8,background:t==="weekly"?"#FAFAFA":"#FFFBEB",border:t==="weekly"?"1px solid #E5E7EB":"1px solid #FDE68A"},children:[e.jsxs("div",{style:{display:"flex",justifyContent:"space-between",alignItems:"center",cursor:"pointer",gap:8},onClick:()=>b(c=>!c),children:[e.jsxs(ke,{size:8,wrap:!0,children:[e.jsx(es,{style:{color:t==="weekly"?"#475569":"#B45309"}}),e.jsx(he,{strong:!0,style:{fontSize:12.5},children:t==="weekly"?"主笔定调与外部素材箱（周报可留空，默认全自动出稿）":`主笔定调与券商研报投喂箱（${t==="monthly"?"月报":"年报"}建议先定调再生成）`}),G&&e.jsx(ve,{color:"gold",style:{margin:0},children:"已定调"}),P.length>0&&e.jsxs(ve,{color:"blue",style:{margin:0},children:["已挂载 ",P.length," 份素材"]})]}),e.jsx(me,{type:"text",size:"small",icon:u?e.jsx(ss,{}):e.jsx(ts,{}),children:u?"收起":"展开投喂"})]}),u&&e.jsxs("div",{style:{marginTop:10,display:"flex",flexDirection:"column",gap:10},children:[e.jsxs("div",{children:[e.jsxs("div",{style:{display:"flex",justifyContent:"space-between",alignItems:"center",marginBottom:4},children:[e.jsx(he,{style:{fontSize:12,color:"#475569",fontWeight:600},children:"① 主笔 3 句话核心定调（AI 深度推理与撰稿必须严格围绕此立场展开）"}),e.jsx(me,{size:"small",type:K?"primary":"default",icon:e.jsx(as,{}),loading:C,onClick:V,children:K?"保存定调":"已保存"})]}),e.jsx(Ce,{rows:2,value:D,onChange:c=>y(c.target.value),placeholder:Fe[t]||Fe.weekly,style:{fontSize:12.5,background:"#FFFFFF"}})]}),e.jsxs("div",{children:[e.jsxs("div",{style:{display:"flex",justifyContent:"space-between",alignItems:"center",flexWrap:"wrap",gap:6,marginBottom:6},children:[e.jsx(he,{style:{fontSize:12,color:"#475569",fontWeight:600},children:"② 外部研报 / 会议纪要素材（支持 PDF / TXT / MD 本地提取与自动脱水，最多 8 份）"}),e.jsxs(ke,{size:6,children:[e.jsx("input",{ref:J,type:"file",accept:".pdf,.txt,.md",style:{display:"none"},onChange:Q}),e.jsx(me,{size:"small",icon:e.jsx(gs,{}),loading:x,onClick:()=>J.current?.click(),children:"上传研报 PDF / TXT"}),e.jsx(me,{size:"small",icon:e.jsx(qe,{}),onClick:()=>_(c=>!c),children:j?"收起粘贴框":"粘贴纪要/摘录"})]})]}),j&&e.jsxs("div",{style:{padding:8,borderRadius:6,background:"#FFFFFF",border:"1px solid #E2E8F0",marginBottom:8,display:"flex",flexDirection:"column",gap:6},children:[e.jsx(Re,{size:"small",value:w,onChange:c=>W(c.target.value),placeholder:"素材标题（如：华泰宏观月度策略 / 光伏产业链调研纪要）"}),e.jsx(Ce,{rows:3,value:f,onChange:c=>N(c.target.value),placeholder:"粘贴券商研报结论、电话会议纪要或行业景气数据（超过 1400 字时系统将自动脱水保留核心判断与硬数据）",style:{fontSize:12}}),e.jsx("div",{style:{textAlign:"right"},children:e.jsx(me,{size:"small",type:"primary",loading:x,onClick:U,children:"挂载到本期素材箱"})})]}),P.length>0?e.jsx("div",{style:{display:"flex",flexWrap:"wrap",gap:6},children:P.map(c=>e.jsx(je,{title:e.jsxs("div",{style:{maxWidth:360,fontSize:11.5,whiteSpace:"pre-wrap"},children:[e.jsx("div",{style:{fontWeight:700,marginBottom:4},children:c.title}),c.digest.slice(0,260),c.digest.length>260?"...":""]}),children:e.jsxs("div",{style:{display:"inline-flex",alignItems:"center",gap:6,padding:"4px 8px",borderRadius:6,background:"#FFFFFF",border:"1px solid #CBD5E1",fontSize:12},children:[c.source_type==="pdf"?e.jsx(us,{style:{color:"#DC2626"}}):e.jsx(ns,{style:{color:"#2563EB"}}),e.jsx("span",{style:{fontWeight:600,maxWidth:180,overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"},children:c.title}),e.jsxs(he,{type:"secondary",style:{fontSize:11},children:[Math.round((c.char_count||0)/100)/10,"k字"]}),c.ai_distilled&&e.jsx(ve,{color:"cyan",style:{margin:0,fontSize:10,lineHeight:"16px",padding:"0 4px"},children:"已脱水"}),e.jsx(rs,{title:"确认移除该素材？",onConfirm:()=>R(c.id),children:e.jsx(ls,{style:{color:"#94A3B8",cursor:"pointer"}})})]})},c.id))}):e.jsx(he,{type:"secondary",style:{fontSize:11.5},children:"暂未挂载外部素材。上传券商月度/年度策略 PDF 或粘贴行业调研纪要后，AI 推理阶段将自动融合其中的景气度与盈利预测。"})]})]})]})};function ue(t){if(t==null||Number.isNaN(Number(t)))return"--";const p=Number(t);return`${p>=0?"+":""}${p.toFixed(2)}%`}function Te(t){if(t==null||Number.isNaN(Number(t)))return"--";const p=Number(t);return p>=1e4?`${(p/1e4).toFixed(2)}万亿`:`${Math.round(p)}亿`}function Be(t){const p=[];(Array.isArray(t?.indices)?t.indices:[]).slice(0,6).forEach((u,b)=>{const C=u?.period_pct,v=C==null||Number.isNaN(Number(C))?"neutral":Number(C)>=0?"up":"down";p.push({id:`D${b+1}`,name:String(u?.name||u?.symbol||`指数${b+1}`),val:ue(C),sub:u?.end_close!=null?String(u.end_close):"",dir:v})});const D=t?.turnover||{};if(D.avg_turnover_yi!=null){const u=D.diff_pct;p.push({id:`D${p.length+1}`,name:"日均成交额",val:Te(D.avg_turnover_yi),sub:u!=null?`环比 ${Number(u)>=0?"+":""}${Number(u).toFixed(1)}%`:"两市日均",dir:"neutral"})}const y=t?.industries||{},A=Array.isArray(y.top)?y.top:[];if(y.can_rank!==!1&&A.length>0){const u=A.slice(0,2).map(C=>C.name).filter(Boolean).join(" / "),b=A[0]?.period_pct;p.push({id:`D${p.length+1}`,name:"领涨主线",val:u||"--",sub:b!=null?ue(b):"行业居前",dir:"up"})}else if(t?.macro?.regime_label){const u=String(t.macro.regime_label).trim(),b=u.split(/[·｜|]/)[0]?.trim()||u;p.push({id:`D${p.length+1}`,name:"宏观坐标",val:b,sub:t?.macro?.erp?.erp_pct!=null?`ERP ${t.macro.erp.erp_pct}%`:"",fullText:u,dir:"neutral"})}return p}const ye={mainline:["更犀利、直接给结论","砍短一半（适合手机）","更口语化、像顾问聊天"],debate:["把反面风险写更具体","压缩成各 1 句话","补充资金与量能博弈"],triggers:["精简为 2 个最硬信号","写得更适合高净值客户","补充具体触发阈值"]},ys=({data:t,granularity:p,advisorThesis:g,onAdvisorThesisChange:D,onReportUpdated:y,onMaterialsUpdated:A,aiLoading:u=!1,aiStageLabel:b="",aiElapsedSec:C=0,streamingKeys:v=[]})=>{const x=t?.report||{},z=x.review||{},j=x.macro_transmission||{},_=x.outlook||{},w=x.advice||{},W=x.grounding||{passed:!0},f=x.compliance||{passed:!0,hits:[]},N=h.useMemo(()=>Be(t),[t]),[J,P]=h.useState(null),[G,K]=h.useState(!1),[V,Q]=h.useState(!1),[U,R]=h.useState(null),[c,T]=h.useState(null),[O,Y]=h.useState({mainline:"",debate:"",triggers:""}),[M,I]=h.useState(null),[H,$]=h.useState(!1),[i,l]=h.useState({}),k=String(t?.period_key_date||t?.period_end||"latest"),o=Array.isArray(t?.materials?.items)?t.materials.items.length:0,d=async()=>{K(!0);try{const n=await ne("/api/periodic-reports/materials/thesis",{method:"PUT",body:JSON.stringify({granularity:p,period_key:k,advisor_thesis:g})});n?.materials&&A(n.materials),S.success("主笔定调已保存，点击“AI 生成底稿”或“局部重写”即会按此定调展开")}catch(n){S.error(n.message||"保存定调失败")}finally{K(!1)}},m=async(n,B)=>{const X=B.trim();if(!X){S.warning("请先选择快捷指令或输入修改要求");return}T(n);try{const re=await ne("/api/periodic-reports/rewrite-section",{method:"POST",body:JSON.stringify({granularity:p,end_date:k,section:n,instruction:X,advisor_thesis:g,current_report:x})});re?.report&&(y(re.report),R(null),Y(ae=>({...ae,[n]:""})),S.success("已仅重写该板块，其余内容保持不变"))}catch(re){S.error(re.message||"局部重写失败")}finally{T(null)}},F=n=>{R(null),I(n),l(n==="mainline"?{executive_summary:x.executive_summary||"",headline:z.headline||"",recap:z.recap||""}:n==="debate"?{headline:j.headline||"",analysis:j.analysis||"",upside_catalyst:_.upside_catalyst||"",pressure_scenario:_.pressure_scenario||""}:{stance_headline:w.stance_headline||_.headline||"",primary_playbook:w.primary_playbook||_.base_case||"",trap_to_avoid:w.trap_to_avoid||"",wrong_if:w.wrong_if||""})},E=async n=>{$(!0);try{const B=n==="mainline"?i.executive_summary:x.executive_summary,X=n==="mainline"?{...z,headline:i.headline,recap:i.recap}:z,re=n==="debate"?{...j,headline:i.headline,analysis:i.analysis}:j,ae=n==="debate"?{..._,upside_catalyst:i.upside_catalyst,pressure_scenario:i.pressure_scenario}:n==="triggers"?{..._,headline:i.stance_headline}:_,le=n==="triggers"?{...w,stance_headline:i.stance_headline,primary_playbook:i.primary_playbook,trap_to_avoid:i.trap_to_avoid,wrong_if:i.wrong_if}:w,oe=await ne("/api/periodic-reports/five-lenses",{method:"PUT",body:JSON.stringify({granularity:p,period_key_date:k,period_end:t?.period_end,executive_summary:B,review:X,macro_transmission:re,outlook:ae,advice:le,wechat_outreach:x.wechat_outreach,reasoning_brief:x.reasoning_brief})});y({...x,executive_summary:B,review:X,macro_transmission:re,outlook:ae,advice:le,wechat_copy:oe?.wechat_copy||x.wechat_copy,wechat_outreach:oe?.wechat_outreach||x.wechat_outreach,compliance:oe?.compliance||x.compliance,grounding:oe?.grounding||x.grounding,style_audit:oe?.style_audit||x.style_audit,source_mode:"custom"}),I(null),S.success("手动修订已保存并完成合规与数字复核")}catch(B){S.error(B.message||"保存修订失败")}finally{$(!1)}},r=h.useMemo(()=>{const n=Array.isArray(w.focus_directions)?w.focus_directions:[];return n.length>0?n.slice(0,3).map(X=>({k:String(X.direction||"重点信号"),v:[X.why,X.anchor?`观察锚：${X.anchor}`:""].filter(Boolean).join(" ")})):(Array.isArray(t?.upcoming_calendar)?t.upcoming_calendar:[]).slice(0,3).map(X=>({k:String(X.date||"").slice(5)||"关键节点",v:`${X.region?`[${X.region}] `:""}${X.event||""}`}))},[w.focus_directions,t?.upcoming_calendar]),ee=Array.isArray(W.unverified)?W.unverified:[],ie=Array.isArray(f.hits)?f.hits:[],pe=x.source_mode==="custom"?"已手工定稿":x.source_mode==="ai"?`AI 底稿 · ${x.model||"LLM"}`:"本地事实基线";return e.jsxs("div",{className:"jw3-workspace-grid",children:[e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-panel",children:[e.jsxs("div",{className:"jw3-panel-head",children:[e.jsx("div",{className:"jw3-panel-title",children:"冻结事实包"}),e.jsx("span",{className:"jw3-tag-lock",children:"程序算 · 已核对"})]}),e.jsx("div",{className:"jw3-fact-list",children:N.length===0?e.jsx("div",{style:{padding:"12px 6px",fontSize:12.5,color:"var(--jw-ink-3)"},children:"暂无区间行情快照，可在右上角点击“刷新事实基线”。"}):N.map(n=>e.jsxs("div",{className:`jw3-fact-row ${J===n.id?"highlighted":""}`,onClick:()=>P(B=>B===n.id?null:n.id),children:[e.jsxs("div",{className:"jw3-fact-left",children:[e.jsx("span",{className:"jw3-fact-id",children:n.id}),e.jsx("span",{className:"jw3-fact-name",children:n.name})]}),e.jsxs("div",{className:`jw3-fact-val ${n.dir}`,title:n.fullText?`${n.fullText}${n.sub?` (${n.sub})`:""}`:`${n.val}${n.sub?` ${n.sub}`:""}`,children:[n.val,n.sub&&e.jsx("span",{className:"jw3-fact-sub",children:n.sub})]})]},n.id))})]}),e.jsxs("div",{className:"jw3-panel jw3-thesis-box",children:[e.jsxs("div",{className:"jw3-panel-head",children:[e.jsx("div",{className:"jw3-panel-title",children:"我的定调（可选）"}),e.jsx("span",{style:{fontSize:11,color:"var(--jw-ink-3)"},children:"AI 会围绕它展开"})]}),e.jsxs("div",{className:"jw3-thesis-body",children:[e.jsx("textarea",{className:"jw3-textarea",value:g,onChange:n=>D(n.target.value),placeholder:"例如：年底考核窗口，别追高纯情绪题材；重点提醒高净值客户看红利防守和顺周期低吸节奏。"}),e.jsxs("div",{className:"jw3-thesis-foot",children:[e.jsx("span",{children:"支持先定调，再生成或局部重写"}),e.jsx("button",{type:"button",className:"jw3-btn-ghost",style:{padding:"4px 10px",fontSize:12},disabled:G,onClick:d,children:G?"保存中...":"保存定调"})]})]})]}),e.jsx("button",{type:"button",className:"jw3-drawer-toggle",onClick:()=>Q(n=>!n),children:V?"收起外部研报 / 纪要素材抽屉 ▲":`外挂外部研报 / 纪要素材${o>0?`（已挂载 ${o} 条）`:"（可选）"} ▼`}),V&&e.jsx("div",{style:{marginTop:10},children:e.jsx(vs,{granularity:p,periodKey:k,materials:t?.materials,advisorThesis:g,onThesisChange:D,onMaterialsUpdated:A})})]}),e.jsxs("div",{children:[u&&e.jsxs("div",{className:"jw3-stream-banner",children:[e.jsxs("div",{className:"jw3-stream-left",children:[e.jsx("span",{className:"jw3-stream-dot"}),e.jsx("span",{children:b||"正在推演本期核心矛盾..."})]}),e.jsxs("span",{className:"jw3-stream-timer",children:[C.toFixed(1),"s"]})]}),e.jsxs("div",{className:"jw3-audit-bar",children:[e.jsxs("div",{className:"jw3-audit-badges",children:[W.passed!==!1?e.jsxs("span",{className:"jw3-badge-ok",children:["✓ ",N.length,"/",N.length," 项核心数字已核对一致"]}):e.jsx(je,{title:ee.length>0?`未在事实包中直接匹配的数字：${ee.slice(0,6).join("、")}`:"存在待复核的数字表述，建议发给客户前人工确认",children:e.jsxs("span",{className:"jw3-badge-warn",children:["⚠ ",ee.length||1," 处数字待人工复核（悬停查看）"]})}),f.passed!==!1?e.jsx("span",{className:"jw3-badge-ok",children:"✓ 合规自检通过"}):e.jsx(je,{title:`命中敏感词：${ie.join("、")}`,children:e.jsxs("span",{className:"jw3-badge-warn",children:["⚠ 合规提示（",ie.length," 处）"]})})]}),e.jsxs("span",{className:"jw3-badge-meta",children:[pe," · ",x.updated_at||""]})]}),(x.reasoning_brief?.core_contradiction||x.reasoning_brief?.non_consensus_insight)&&e.jsxs("div",{className:"jw3-reasoning-card",children:[e.jsx("div",{className:"jw3-reasoning-kicker",children:"AI 首席策略推演 · 核心矛盾与预期差"}),e.jsxs("div",{className:"jw3-reasoning-grid",children:[x.reasoning_brief?.core_contradiction&&e.jsxs("div",{children:[e.jsx("span",{className:"jw3-reasoning-label",children:"核心矛盾"}),e.jsx("span",{children:x.reasoning_brief.core_contradiction})]}),x.reasoning_brief?.non_consensus_insight&&e.jsxs("div",{children:[e.jsx("span",{className:"jw3-reasoning-label",children:"预期差 / 反方证据"}),e.jsx("span",{children:x.reasoning_brief.non_consensus_insight})]})]})]}),e.jsxs("article",{className:`jw3-section-card ${c==="mainline"?"reloading":""} ${u&&!v.includes("review")?"streaming-pending":""}`,children:[e.jsxs("div",{className:"jw3-sec-head",children:[e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-sec-kicker",children:["01 · 主线变了没有",u&&!v.includes("review")&&e.jsx("span",{className:"jw3-sec-streaming-tag",children:"推演中..."})]}),e.jsx("h2",{className:"jw3-sec-title",children:z.headline||x.executive_summary?.slice(0,26)||"核心定价主线"})]}),e.jsxs("div",{className:"jw3-sec-actions",children:[e.jsx("button",{type:"button",className:"jw3-btn-rewrite",onClick:()=>M==="mainline"?I(null):F("mainline"),children:M==="mainline"?"取消编辑":"手动微调"}),e.jsx("button",{type:"button",className:"jw3-btn-rewrite",disabled:!t?.ai_available||c!==null,onClick:()=>{I(null),R(n=>n==="mainline"?null:"mainline")},children:c==="mainline"?"重写中...":"局部重写"})]})]}),M==="mainline"?e.jsxs("div",{className:"jw3-edit-stack",children:[e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"一句话总定调"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:58},value:i.executive_summary||"",onChange:n=>l({...i,executive_summary:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"观点式主标题"}),e.jsx("input",{className:"jw3-rewrite-input",style:{width:"100%"},value:i.headline||"",onChange:n=>l({...i,headline:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"主线复盘正文"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:110},value:i.recap||"",onChange:n=>l({...i,recap:n.target.value})})]}),e.jsxs("div",{style:{display:"flex",justifyContent:"flex-end",gap:8},children:[e.jsx("button",{type:"button",className:"jw3-btn-ghost",onClick:()=>I(null),children:"取消"}),e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:H,onClick:()=>E("mainline"),children:H?"保存中...":"保存本段修订"})]})]}):e.jsxs("div",{className:"jw3-sec-body",children:[x.executive_summary&&e.jsx("div",{className:"jw3-summary-callout",children:x.executive_summary}),e.jsx("p",{children:z.recap||"点击右上角“AI 生成底稿”以生成本期深度判断。"}),Array.isArray(z.anomalies)&&z.anomalies.length>0&&e.jsx("ul",{className:"jw3-anomaly-list",children:z.anomalies.slice(0,3).map((n,B)=>e.jsx("li",{children:n},B))})]}),U==="mainline"&&e.jsxs("div",{className:"jw3-rewrite-bar",children:[e.jsx("div",{className:"jw3-rewrite-presets",children:ye.mainline.map(n=>e.jsx("button",{type:"button",className:"jw3-preset-pill",onClick:()=>m("mainline",n),children:n},n))}),e.jsxs("div",{className:"jw3-rewrite-input-row",children:[e.jsx("input",{className:"jw3-rewrite-input",value:O.mainline,onChange:n=>Y(B=>({...B,mainline:n.target.value})),placeholder:"或输入你的要求，例如：强调一下红利板块的抗跌逻辑...",onKeyDown:n=>{n.key==="Enter"&&m("mainline",O.mainline)}}),e.jsx("button",{type:"button",className:"jw3-btn-primary",style:{padding:"6px 12px",fontSize:12},onClick:()=>m("mainline",O.mainline),children:"只重写这一段"})]})]})]}),e.jsxs("article",{className:`jw3-section-card ${c==="debate"?"reloading":""} ${u&&!v.includes("macro_transmission")?"streaming-pending":""}`,children:[e.jsxs("div",{className:"jw3-sec-head",children:[e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-sec-kicker",children:["02 · 分歧在哪（多空掰手腕）",u&&!v.includes("macro_transmission")&&e.jsx("span",{className:"jw3-sec-streaming-tag",children:"推演中..."})]}),e.jsx("h2",{className:"jw3-sec-title",children:j.headline||"当前市场最大的多空分歧"})]}),e.jsxs("div",{className:"jw3-sec-actions",children:[e.jsx("button",{type:"button",className:"jw3-btn-rewrite",onClick:()=>M==="debate"?I(null):F("debate"),children:M==="debate"?"取消编辑":"手动微调"}),e.jsx("button",{type:"button",className:"jw3-btn-rewrite",disabled:!t?.ai_available||c!==null,onClick:()=>{I(null),R(n=>n==="debate"?null:"debate")},children:c==="debate"?"重写中...":"局部重写"})]})]}),M==="debate"?e.jsxs("div",{className:"jw3-edit-stack",children:[e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"分歧主标题"}),e.jsx("input",{className:"jw3-rewrite-input",style:{width:"100%"},value:i.headline||"",onChange:n=>l({...i,headline:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"资金与宏观背景"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:72},value:i.analysis||"",onChange:n=>l({...i,analysis:n.target.value})})]}),e.jsxs("div",{className:"jw3-debate-grid",children:[e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"▲ 多头 / 走强逻辑"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:82},value:i.upside_catalyst||"",onChange:n=>l({...i,upside_catalyst:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"▼ 反面与证伪底线"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:82},value:i.pressure_scenario||"",onChange:n=>l({...i,pressure_scenario:n.target.value})})]})]}),e.jsxs("div",{style:{display:"flex",justifyContent:"flex-end",gap:8},children:[e.jsx("button",{type:"button",className:"jw3-btn-ghost",onClick:()=>I(null),children:"取消"}),e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:H,onClick:()=>E("debate"),children:H?"保存中...":"保存本段修订"})]})]}):e.jsxs(e.Fragment,{children:[j.analysis&&e.jsx("div",{className:"jw3-sec-body",style:{marginBottom:10},children:e.jsx("p",{children:j.analysis})}),e.jsxs("div",{className:"jw3-debate-grid",children:[e.jsxs("div",{className:"jw3-debate-box jw3-debate-bull",children:[e.jsx("div",{className:"jw3-debate-label",children:"▲ 多头 / 走强逻辑"}),e.jsx("div",{children:_.upside_catalyst||(j.transmission_points||[])[0]||"暂无多头催化记录"})]}),e.jsxs("div",{className:"jw3-debate-box jw3-debate-bear",children:[e.jsx("div",{className:"jw3-debate-label",children:"▼ 反面与证伪底线"}),e.jsx("div",{children:_.pressure_scenario||w.wrong_if||"暂无反面证伪记录"})]})]})]}),U==="debate"&&e.jsxs("div",{className:"jw3-rewrite-bar",children:[e.jsx("div",{className:"jw3-rewrite-presets",children:ye.debate.map(n=>e.jsx("button",{type:"button",className:"jw3-preset-pill",onClick:()=>m("debate",n),children:n},n))}),e.jsxs("div",{className:"jw3-rewrite-input-row",children:[e.jsx("input",{className:"jw3-rewrite-input",value:O.debate,onChange:n=>Y(B=>({...B,debate:n.target.value})),placeholder:"输入对多空分歧板块的重写要求...",onKeyDown:n=>{n.key==="Enter"&&m("debate",O.debate)}}),e.jsx("button",{type:"button",className:"jw3-btn-primary",style:{padding:"6px 12px",fontSize:12},onClick:()=>m("debate",O.debate),children:"只重写这一段"})]})]})]}),e.jsxs("article",{className:`jw3-section-card ${c==="triggers"?"reloading":""} ${u&&!v.includes("advice")?"streaming-pending":""}`,children:[e.jsxs("div",{className:"jw3-sec-head",children:[e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-sec-kicker",children:["03 · 下期盯什么（可验证信号）",u&&!v.includes("advice")&&e.jsx("span",{className:"jw3-sec-streaming-tag",children:"推演中..."})]}),e.jsx("h2",{className:"jw3-sec-title",children:w.stance_headline||_.headline||"下期只盯这几个可验证信号"})]}),e.jsxs("div",{className:"jw3-sec-actions",children:[e.jsx("button",{type:"button",className:"jw3-btn-rewrite",onClick:()=>M==="triggers"?I(null):F("triggers"),children:M==="triggers"?"取消编辑":"手动微调"}),e.jsx("button",{type:"button",className:"jw3-btn-rewrite",disabled:!t?.ai_available||c!==null,onClick:()=>{I(null),R(n=>n==="triggers"?null:"triggers")},children:c==="triggers"?"重写中...":"局部重写"})]})]}),M==="triggers"?e.jsxs("div",{className:"jw3-edit-stack",children:[e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"下期应对主标题"}),e.jsx("input",{className:"jw3-rewrite-input",style:{width:"100%"},value:i.stance_headline||"",onChange:n=>l({...i,stance_headline:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"核心应对思路"}),e.jsx("textarea",{className:"jw3-textarea",style:{minHeight:88},value:i.primary_playbook||"",onChange:n=>l({...i,primary_playbook:n.target.value})})]}),e.jsxs("div",{className:"jw3-debate-grid",children:[e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"避坑提醒"}),e.jsx("input",{className:"jw3-rewrite-input",style:{width:"100%"},value:i.trap_to_avoid||"",onChange:n=>l({...i,trap_to_avoid:n.target.value})})]}),e.jsxs("div",{children:[e.jsx("div",{className:"jw3-field-label",children:"修正线（证伪条件）"}),e.jsx("input",{className:"jw3-rewrite-input",style:{width:"100%"},value:i.wrong_if||"",onChange:n=>l({...i,wrong_if:n.target.value})})]})]}),e.jsxs("div",{style:{display:"flex",justifyContent:"flex-end",gap:8},children:[e.jsx("button",{type:"button",className:"jw3-btn-ghost",onClick:()=>I(null),children:"取消"}),e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:H,onClick:()=>E("triggers"),children:H?"保存中...":"保存本段修订"})]})]}):e.jsxs(e.Fragment,{children:[(w.primary_playbook||_.base_case)&&e.jsx("div",{className:"jw3-sec-body",style:{marginBottom:10},children:e.jsx("p",{children:w.primary_playbook||_.base_case})}),r.length>0&&e.jsx("div",{className:"jw3-trigger-list",children:r.map((n,B)=>e.jsxs("div",{className:"jw3-trigger-item",children:[e.jsx("div",{className:"jw3-trigger-key",children:n.k}),e.jsx("div",{children:n.v})]},B))}),(w.trap_to_avoid||w.wrong_if)&&e.jsxs("div",{className:"jw3-guard-row",children:[w.trap_to_avoid&&e.jsxs("div",{children:[e.jsx("strong",{style:{color:"var(--jw-warn)"},children:"避坑提醒："}),w.trap_to_avoid]}),w.wrong_if&&e.jsxs("div",{children:[e.jsx("strong",{style:{color:"var(--jw-up)"},children:"证伪修正线："}),w.wrong_if]})]})]}),U==="triggers"&&e.jsxs("div",{className:"jw3-rewrite-bar",children:[e.jsx("div",{className:"jw3-rewrite-presets",children:ye.triggers.map(n=>e.jsx("button",{type:"button",className:"jw3-preset-pill",onClick:()=>m("triggers",n),children:n},n))}),e.jsxs("div",{className:"jw3-rewrite-input-row",children:[e.jsx("input",{className:"jw3-rewrite-input",value:O.triggers,onChange:n=>Y(B=>({...B,triggers:n.target.value})),placeholder:"输入对下期观察锚与应对策略的重写要求...",onKeyDown:n=>{n.key==="Enter"&&m("triggers",O.triggers)}}),e.jsx("button",{type:"button",className:"jw3-btn-primary",style:{padding:"6px 12px",fontSize:12},onClick:()=>m("triggers",O.triggers),children:"只重写这一段"})]})]})]})]})]})},a=t=>String(t??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"),te=t=>a(t).replace(/(「[^」]+」|【[^】]+】|[+-]\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*(?:万亿元|万亿|亿元|亿份|亿|板|家|℃|点|倍|%))/g,g=>g.startsWith("「")||g.startsWith("【")?`<span class="hi-key">${g}</span>`:g.startsWith("+")?`<span class="hi-up">${g}</span>`:g.startsWith("-")?`<span class="hi-down">${g}</span>`:`<span class="hi-num">${g}</span>`),Z=t=>{if(t==null||Number.isNaN(Number(t)))return"--";const p=Number(t);return`${p>=0?"+":""}${p.toFixed(2)}%`},q=t=>t==null||Number.isNaN(Number(t))?"muted":Number(t)>=0?"up":"down",Ee={weekly:{review:{num:"01",eyebrow:"本周定价主线",tag:"复盘与核心矛盾"},macro:{num:"02",eyebrow:"资金与结构异动",tag:"资金流向与风格博弈"},outlook:{num:"03",eyebrow:"下周关键催化",tag:"事件节点与推演边界"},advice:{num:"04",eyebrow:"应对策略与观察锚",tag:"高净值配置应对"}},monthly:{review:{num:"01",eyebrow:"月度宏观与流动性坐标",tag:"周期水位与边际变化"},macro:{num:"02",eyebrow:"产业景气度与主线切换",tag:"盈利估值与行业轮动"},outlook:{num:"03",eyebrow:"赔率与拥挤度体检",tag:"胜率赔率与情景推演"},advice:{num:"04",eyebrow:"下月配置再平衡",tag:"仓位结构与修正线"}},annual:{review:{num:"01",eyebrow:"年度周期审计与复盘",tag:"长周期回报与归因"},macro:{num:"02",eyebrow:"估值锚与大类资产赔率",tag:"历史分位与跨资产比价"},outlook:{num:"03",eyebrow:"来年三大结构性主线",tag:"长期趋势与情景推演"},advice:{num:"04",eyebrow:"四季路线图与风控底线",tag:"年度蓝图与再平衡锚"}}};function js(t,p){const g=t?.dates||[],D=t?.series||[];if(g.length<2||D.length===0)return"";const y=["上证综指","深证综指","沪深300","创业板指","科创50"],A=D.filter($=>y.includes($.name)).slice(0,5),u=A.length>0?A:D.slice(0,5),b=[0];for(const $ of u)for(const i of $.data||[])typeof i=="number"&&!Number.isNaN(i)&&b.push(i);const C=Math.min(...b),v=Math.max(...b),x=Math.max(.8,(v-C)*.14),z=C-x,j=v+x,_=Math.max(.1,j-z),w=680,W=170,f=44,N=58,J=14,P=22,G=w-f-N,K=W-J-P,V=$=>f+$/Math.max(1,g.length-1)*G,Q=$=>J+(j-$)/_*K,U=p?["#60A5FA","#F87171","#FBBF24","#34D399","#C084FC"]:["#1E3A8A","#B91C1C","#B45309","#047857","#6D28D9"],R=p?"rgba(148,163,184,0.22)":"#E5E7EB",c=p?"#94A3B8":"#6B7280",T=[j,0,z],O=Array.from(new Set([0,Math.floor((g.length-1)/2),g.length-1])),Y=u.map(($,i)=>{const l=($.data||[]).filter(o=>typeof o=="number"),k=l.length?l[l.length-1]:null;return`<span class="legend-item"><i style="background:${U[i%U.length]}"></i>${a($.name)}${k!=null?` <b class="${q(k)}">${Z(k)}</b>`:""}</span>`}).join(""),M=T.map($=>{const i=Q($).toFixed(1),l=Math.abs($)<.001;return`<line x1="${f}" x2="${w-N}" y1="${i}" y2="${i}" stroke="${l?"#9CA3AF":R}" stroke-width="${l?1:.8}" stroke-dasharray="${l?"4 3":"2 3"}" />
      <text x="${f-6}" y="${(Number(i)+3.5).toFixed(1)}" text-anchor="end" font-size="9.5" fill="${c}">${$>=0?`+${$.toFixed(1)}%`:`${$.toFixed(1)}%`}</text>`}).join(""),I=O.map($=>{const i=$===0?"start":$===g.length-1?"end":"middle";return`<text x="${V($).toFixed(1)}" y="${W-5}" text-anchor="${i}" font-size="9.5" fill="${c}">${a(String(g[$]||"").slice(5))}</text>`}).join(""),H=u.map(($,i)=>{const l=[];if(($.data||[]).forEach((m,F)=>{typeof m=="number"&&!Number.isNaN(m)&&l.push({x:V(F),y:Q(m),v:m})}),l.length<2)return"";const k=l.map((m,F)=>`${F===0?"M":"L"}${m.x.toFixed(1)},${m.y.toFixed(1)}`).join(" "),o=l[l.length-1],d=U[i%U.length];return`<path d="${k}" fill="none" stroke="${d}" stroke-width="${i===1?2.1:1.6}" stroke-linecap="round" stroke-linejoin="round" />
      <circle cx="${o.x.toFixed(1)}" cy="${o.y.toFixed(1)}" r="2.8" fill="${d}" />
      <text x="${w-N+5}" y="${Math.max(J+8,Math.min(W-P,o.y+3)).toFixed(1)}" font-size="9.5" font-weight="700" fill="${d}">${o.v>=0?`+${o.v.toFixed(1)}%`:`${o.v.toFixed(1)}%`}</text>`}).join("");return`
  <div class="chart-card avoid-break">
    <div class="box-head">
      <span>核心宽基归一化走势对比（基准=0%）</span>
      <div class="legend-row">${Y}</div>
    </div>
    <svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 ${w} ${W}" style="display:block;">
      ${M}
      ${I}
      ${H}
    </svg>
  </div>`}function Ae(t,p,g="classic",D){const y=g==="blackgold",A=t?.granularity||"weekly",u=t?.meta||{},b=t?.config||{},C=t?.bounds||{},v=t?.section_labels||Ee[A]||Ee.weekly,x=t?.indices||[],z=t?.cross_assets||[],j=t?.attribution||{},_=t?.turnover||{},w=t?.industries||{},W=t?.style_diagnostics||{},f=t?.macro||{},N=f.erp||{},J=f.liquidity||{},P=f.cycle||{},G=f.compass||{},K=f.transmission_matrix||[],V=t?.upcoming_calendar||[],Q=t?.weekly_rhythm||[],U=t?.ipo_digest||{},R=t?.annual_quarters||[],c=t?.annual_matrix||{},T=t?.annual_roadmap||[],O=t?.theses_brief||[],Y=t?.track_record||[],M="".trim(),I=Array.isArray(D?.holdings)?D.holdings:[],H=p?.review||{},$=p?.macro_transmission||{},i=p?.outlook||{},l=p?.advice||{},k=H.prior_verification||{},o=String(b.card_title||"").trim(),d=String(u.label||"投资周刊").trim(),m=!o||o.endsWith("战略研报")&&d.endsWith("战略研报")||d.includes(o)?d:`${o} · ${d}`,F=`${m}（私行杂志版）`,E=C.review_label||`${t?.period_start||""} ~ ${t?.period_end||""}`,r=y?{pageBg:"#0B101A",cardBg:"#121928",subtleBg:"#182234",text:"#F1F5F9",sub:"#CBD5E1",muted:"#94A3B8",accent:"#E5C77A",border:"rgba(212,180,106,0.24)",heroBg:"linear-gradient(135deg, #090E18 0%, #17233B 100%)",up:"#F87171",down:"#34D399"}:{pageBg:"#FFFFFF",cardBg:"#FAF8F5",subtleBg:"#F4F1EA",text:"#1C1917",sub:"#44403C",muted:"#78716C",accent:"#9A6B2F",border:"#E7E2D8",heroBg:"linear-gradient(135deg, #17253B 0%, #243B5C 100%)",up:"#B91C1C",down:"#047857"},ee=x.slice(0,5).map(s=>`<div class="kpi-item">
        <div class="kpi-name">${a(s.name)}</div>
        <div class="kpi-pct ${q(s.period_pct)}">${Z(s.period_pct)}</div>
        <div class="kpi-sub">${a(s.end_close)} · 回撤 ${a(s.max_drawdown_pct)}%</div>
      </div>`).join(""),ie=x.map(s=>`<tr>
      <td><b>${a(s.name)}</b> <span class="muted">(${a(s.symbol)})</span></td>
      <td class="num">${a(s.end_close)}</td>
      <td class="num ${q(s.period_pct)}"><b>${Z(s.period_pct)}</b></td>
      <td class="num down">${a(s.max_drawdown_pct)}%</td>
      <td class="num muted">${a(s.high)} / ${a(s.low)}</td>
    </tr>`).join(""),pe=z.map(s=>`<tr>
      <td><b>${a(s.name)}</b></td>
      <td>${a(s.category||"--")}</td>
      <td class="num ${q(s.period_pct)}"><b>${Z(s.period_pct)}</b></td>
      <td class="num down">${a(s.max_drawdown_pct)}%</td>
    </tr>`).join(""),n=(w.top||[]).slice(0,8).map((s,L)=>`<tr>
      <td class="muted">${L+1}</td>
      <td><b>${a(s.name)}</b></td>
      <td class="num up"><b>${Z(s.period_pct)}</b></td>
      <td class="num">${s.avg_crowding_pct!=null?`${Number(s.avg_crowding_pct).toFixed(2)}%`:"--"}</td>
      <td class="num ${q(s.sum_net_inflow_yi)}">${s.sum_net_inflow_yi!=null?`${Number(s.sum_net_inflow_yi)>=0?"+":""}${Number(s.sum_net_inflow_yi).toFixed(1)}`:"--"}</td>
    </tr>`).join(""),B=(w.bottom||[]).slice(0,8).map((s,L)=>`<tr>
      <td class="muted">${L+1}</td>
      <td><b>${a(s.name)}</b></td>
      <td class="num ${q(s.period_pct)}"><b>${Z(s.period_pct)}</b></td>
      <td class="num">${s.avg_crowding_pct!=null?`${Number(s.avg_crowding_pct).toFixed(2)}%`:"--"}</td>
      <td class="num ${q(s.sum_net_inflow_yi)}">${s.sum_net_inflow_yi!=null?`${Number(s.sum_net_inflow_yi)>=0?"+":""}${Number(s.sum_net_inflow_yi).toFixed(1)}`:"--"}</td>
    </tr>`).join(""),X=A==="weekly"&&Q.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>本周逐日节奏明细</span></div>
          <table>
            <thead><tr><th>交易日</th><th class="num">上证综指</th><th class="num">创业板指</th><th class="num">两市成交(亿)</th><th class="num">情绪温度</th></tr></thead>
            <tbody>${Q.map(s=>`<tr>
                <td><b>${a(s.weekday)}</b> (${a(s.date)})</td>
                <td class="num ${q(s.sh_pct)}">${Z(s.sh_pct)}</td>
                <td class="num ${q(s.cy_pct)}">${Z(s.cy_pct)}</td>
                <td class="num">${s.turnover_yi!=null?Math.round(s.turnover_yi):"--"}</td>
                <td class="num">${s.sentiment_temp!=null?`${Math.round(s.sentiment_temp)}°`:"--"}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`:"",re=A==="annual"&&R.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>年度 Q1~Q4 季度节奏拆解</span></div>
          <table>
            <thead><tr><th>季度</th><th class="num">沪深300</th><th class="num">创业板指</th><th class="num">沪深300最大回撤</th><th>风格特征</th></tr></thead>
            <tbody>${R.map(s=>`<tr>
                <td><b>${a(s.quarter)}</b></td>
                <td class="num ${q(s.hs300_pct)}"><b>${Z(s.hs300_pct)}</b></td>
                <td class="num ${q(s.cy_pct)}"><b>${Z(s.cy_pct)}</b></td>
                <td class="num down">${a(s.hs300_max_dd)}%</td>
                <td>${a(s.style_note)}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`:"",ae=typeof N.erp_percentile_5y=="number"?Math.max(0,Math.min(100,N.erp_percentile_5y)):null,le=[["沪深300 ERP 股权风险溢价",N.erp_pct!=null?`${N.erp_pct}%`:"--",ae!=null?`近5年 ${ae}% 分位 · PE ${N.hs300_pe}x`:"--","权益相对无风险债赔率锚"],["中债 10Y / 期限利差",N.cn10y_yield!=null?`${N.cn10y_yield}%`:"--",`10Y-2Y ${N.cn_10y_2y_spread_bp??"--"}bp`,"国内无风险利率与复苏预期"],["美债 10Y / 中美利差",N.us10y_yield!=null?`${N.us10y_yield}%`:"--",`中美利差 ${N.cn_us_spread_bp??"--"}bp · 汇率 ${N.usd_cny??"--"}`,"全球成长估值折现锚与外资约束"],["制造业 PMI（3月斜率）",P.mfg_pmi!=null?`${P.mfg_pmi}`:"--",`3月变化 ${P.pmi_3m_slope??"--"}`,"实体景气二阶导方向"],["出口同比与预期差",P.exports_yoy!=null?`${P.exports_yoy}%`:"--",P.exports_surprise!=null?`预期差 ${P.exports_surprise>=0?"+":""}${P.exports_surprise}pct`:"--","外需韧性与出海制造盈利验证"],["M1-M2 剪刀差与融资",J.m1_m2_scissors!=null?`${J.m1_m2_scissors}%`:"--",`3月变化 ${J.m1_m2_3m_slope??"--"}pct · 融资 ${J.margin_balance_yi??"--"}亿`,"实体信用活化与场内杠杆偏好"]].map(s=>`<tr><td><b>${a(s[0])}</b></td><td class="num"><b>${a(s[1])}</b></td><td class="num">${a(s[2])}</td><td class="muted">${a(s[3])}</td></tr>`).join(""),oe=K.map(s=>`<tr>
      <td><b>${a(s.bucket)}</b></td>
      <td><span class="pill">${a(s.stance)}</span></td>
      <td>${a(s.macro_driver)}</td>
      <td class="muted">${a(s.watch_trigger||"")}</td>
    </tr>`).join(""),se=A==="annual"&&c?.available&&(c.rows||[]).length>0?`<div class="box avoid-break">
          <div class="box-head"><span>来年沪深300 白盒赔率测算矩阵（PE分位 × EPS增速）</span><span class="muted">当前基准 PE ${a(c.current_pe)}x</span></div>
          <table>
            <thead><tr><th>估值假设 \\ 盈利增速</th>${(c.col_headers||[]).map(s=>`<th class="num">${a(s)}</th>`).join("")}</tr></thead>
            <tbody>${(c.rows||[]).map(s=>`<tr>
                <td><b>${a(s.row_label)}</b>（${a(s.target_pe)}x）</td>
                ${(s.cells||[]).map(L=>`<td class="num ${q(L.return_pct)}"><b>${Number(L.return_pct)>=0?"+":""}${a(L.return_pct)}%</b></td>`).join("")}
              </tr>`).join("")}</tbody>
          </table>
        </div>`:"",De=A==="annual"&&T.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>来年四季政策与财报路线图</span></div>
          <table>
            <thead><tr><th style="width:18%;">季度</th><th style="width:22%;">阶段主线</th><th>关键宏观与业绩节点</th></tr></thead>
            <tbody>${T.map(s=>`<tr>
                <td><b>${a(s.quarter)}</b></td>
                <td><b>${a(s.theme)}</b></td>
                <td>${a(Array.isArray(s.milestones)?s.milestones.join("；"):s.milestones)}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`:"",Ie=V.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>展望期关键催化日历（${a(C.forecast_label||"近期")}）</span>${A==="weekly"&&U?.available?`<span class="muted">打新雷达：${a(U.summary)}</span>`:""}</div>
          <table>
            <thead><tr><th style="width:16%;">日期</th><th style="width:12%;">地区</th><th>重磅宏观事件 / 催化节点</th></tr></thead>
            <tbody>${V.slice(0,8).map(s=>`<tr><td class="num">${a(s.date)} ${a(s.time||"")}</td><td><b>${a(s.region)}</b></td><td>${a(s.event)}</td></tr>`).join("")}</tbody>
          </table>
        </div>`:"",Me=Y.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>历史观点记分牌（最近 ${Y.length} 期回溯对照）</span><span class="muted">实盘客观验真</span></div>
          <table>
            <thead><tr><th style="width:13%;">发布日</th><th style="width:16%;">展望窗口</th><th>当期核心定调</th><th class="num" style="width:12%;">后续沪深300</th><th class="num" style="width:12%;">后续创业板</th></tr></thead>
            <tbody>${Y.map(s=>`<tr>
                <td class="num muted">${a(s.report_date)}</td>
                <td class="muted">${a(s.forecast_label||"--")}</td>
                <td>${a(s.stance||"--")}</td>
                <td class="num ${q(s.hs300_pct)}"><b>${Z(s.hs300_pct)}</b></td>
                <td class="num ${q(s.cy_pct)}"><b>${Z(s.cy_pct)}</b></td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`:"",Oe=O.length>0?`<div class="box avoid-break">
          <div class="box-head"><span>核心逻辑库在轨标的跟踪</span><span class="muted">共 ${O.length} 条</span></div>
          <table>
            <thead><tr><th style="width:16%;">标的</th><th style="width:9%;">立场</th><th style="width:33%;">核心逻辑</th><th>验证路标 / 证伪底线</th><th style="width:10%;">状态</th></tr></thead>
            <tbody>${O.map(s=>{const L=String(s.trigger_status||"normal"),ce=L==="falsified"?"触发证伪":L==="target_hit"?"触及目标":"在轨跟踪",de=L==="falsified"?"down":L==="target_hit"?"up":"muted";return`<tr>
                  <td><b>${a(s.name||s.title||"--")}</b>${s.code?`<div class="muted" style="font-size:9.5px;">${a(s.code)}</div>`:""}</td>
                  <td><span class="pill">${a(s.stance||"观察")}</span></td>
                  <td>${a(s.core_thesis||s.summary||"--")}</td>
                  <td class="muted">${s.verify_signposts?`<div>✓ ${a(s.verify_signposts)}</div>`:""}${s.falsify_triggers?`<div>✕ ${a(s.falsify_triggers)}</div>`:""}</td>
                  <td class="${de}"><b>${ce}</b></td>
                </tr>`}).join("")}</tbody>
          </table>
        </div>`:"",He=I.length>0?`
  <div class="page page-break">
    <div class="editorial-sec-head">
      <div class="sec-eyebrow">VIP PRIVATE BRIEFING · 专属持仓体检</div>
      <h2 class="sec-title">${M?`敬呈 ${a(M)}：`:""}组合健康度与宏观匹配度诊断</h2>
    </div>
    <div class="box avoid-break">
      <div class="box-head">
        <span>专属持仓四层基本面全景体检（共 ${I.length} 只）</span>
        <span class="muted">估值坐标 · 盈利现金流 · 机构预期 · 排雷雷达</span>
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
        <tbody>${I.map(s=>{const L=s.valuation||{},ce=s.deep_fundamentals||{},de=ce.quality||{},ge=ce.consensus||{},we=ce.risk_radar||{},xe=ce.verdict||{},$e=Array.isArray(we.flags)?we.flags:[],Ge=L.pe_ttm!=null?`PE ${Number(L.pe_ttm).toFixed(1)}x`:"PE --",Je=L.pb!=null?`PB ${Number(L.pb).toFixed(2)}x`:"PB --",Ue=L.pe_pct_5y!=null?`5年${Math.round(Number(L.pe_pct_5y))}%分位`:"",Ve=de.roe!=null?`ROE ${Number(de.roe).toFixed(1)}%`:"ROE --",_e=de.ocf_to_ni!=null?`净现比 ${Number(de.ocf_to_ni).toFixed(2)}`:"",Ye=de.dividend_yield!=null?`股息 ${Number(de.dividend_yield).toFixed(2)}%`:"",Ne=ge.target_upside_pct!=null?`一致预期空间 ${Number(ge.target_upside_pct)>=0?"+":""}${Number(ge.target_upside_pct).toFixed(1)}%`:"";return`<tr>
              <td><b>${a(s.name||s.code||"--")}</b><div class="muted" style="font-size:9.5px;">${a(s.code||"")} · ${a(s.paradigm?.name||"综合范式")}</div></td>
              <td class="num"><b>${s.price!=null?a(s.price):"--"}</b><div class="${q(s.pct)}" style="font-size:9.8px;">${Z(s.pct)}</div></td>
              <td><div><b>${Ge}</b> · ${Je}</div><div class="muted" style="font-size:9.8px;">${a(Ue||L.summary||"")}</div></td>
              <td><div><b>${Ve}</b> ${_e?`· ${_e}`:""}</div><div class="muted" style="font-size:9.8px;">${Ye||(de.gross_margin!=null?`毛利率 ${Number(de.gross_margin).toFixed(1)}%`:"--")}</div></td>
              <td>
                <div>${xe.score!=null?`<span class="pill">${a(xe.score)}分 · ${a(xe.label||"")}</span> `:""}${a(xe.one_liner||L.summary||"--")}</div>
                ${Ne?`<div class="muted" style="font-size:9.8px;">${a(Ne)}</div>`:""}
                ${$e.length>0?`<div class="down" style="font-size:9.8px; margin-top:2px;">⚠ 排雷提示：${a($e.slice(0,2).join("；"))}</div>`:""}
              </td>
            </tr>`}).join("")}</tbody>
      </table>
    </div>
    <div class="doc-footer">
      <span>专属体检说明：以上持仓诊断均基于公开财报与市场行情测算，辅助审视组合与「${a(f.regime_label||"当前宏观环境")}」的匹配度，不构成个股买卖指令。</span>
      <span style="white-space:nowrap;"><b>${a(b.author_tag||"投研服务专席")}</b> · VIP 专页</span>
    </div>
  </div>`:"",fe=(l.focus_directions||[]).map((s,L)=>`<div class="dir-card">
      <div class="dir-title"><span class="dir-num">0${L+1}</span> ${a(s.direction)}</div>
      <div class="dir-body">${te(s.why)}</div>
      ${s.anchor?`<div class="dir-anchor">观察锚：${te(s.anchor)}</div>`:""}
    </div>`).join(""),Le=a(m),We=a(`${b.author_tag||"投研服务专席"} · 仅供高净值客户投研交流`),be=(s,L)=>{const ce=v[s]||{num:"01",eyebrow:"核心观点",tag:""};return`<div class="editorial-sec-head">
      <div class="sec-eyebrow"><span>${a(ce.num)} · ${a(ce.eyebrow)}</span><span>${a(ce.tag)}</span></div>
      <h2 class="sec-title">${te(L||ce.eyebrow)}</h2>
    </div>`};return`<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>${a(F)}</title>
<style>
  @page {
    size: A4;
    margin: 18mm 16mm 18mm 16mm;
    @top-left { content: "${Le}"; font-size: 8.5px; color: ${r.muted}; }
    @top-right { content: "${a(E)}"; font-size: 8.5px; color: ${r.muted}; }
    @bottom-left { content: "${We}"; font-size: 8.5px; color: ${r.muted}; }
    @bottom-right { content: "第 " counter(page) " / " counter(pages) " 页"; font-size: 8.5px; font-weight: 700; color: ${r.muted}; }
  }
  @page :first {
    @top-left { content: none; }
    @top-right { content: none; }
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: ${r.pageBg};
    color: ${r.text};
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    font-size: 11.8px;
    line-height: 1.72;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }
  .serif { font-family: "Songti SC", "STSong", "Noto Serif SC", Georgia, serif; }
  .page { width: 100%; max-width: 760px; margin: 0 auto; padding: 6px 2px; }
  .page-break { page-break-before: always; break-before: page; }
  .avoid-break { page-break-inside: avoid; break-inside: avoid; }

  /* 私行杂志封面 */
  .cover-banner {
    background: ${r.heroBg};
    color: #F8FAFC;
    padding: 34px 32px 28px;
    border-radius: 8px;
    border-bottom: 4px solid ${y?"#E5C77A":"#C89B54"};
    margin-bottom: 20px;
  }
  .cover-kicker {
    display: flex;
    justify-content: space-between;
    font-size: 10.5px;
    letter-spacing: 1.6px;
    color: ${y?"#E5C77A":"#F3D299"};
    font-weight: 700;
    margin-bottom: 14px;
    text-transform: uppercase;
  }
  .cover-title {
    font-family: "Songti SC", "STSong", "Noto Serif SC", Georgia, serif;
    font-size: 28px;
    font-weight: 900;
    letter-spacing: 0.8px;
    margin: 0 0 12px 0;
    line-height: 1.25;
  }
  .cover-anchor {
    display: inline-block;
    background: rgba(255,255,255,0.12);
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 11px;
    margin-bottom: 18px;
  }
  .cover-summary {
    font-size: 13.5px;
    line-height: 1.82;
    border-left: 3px solid ${y?"#E5C77A":"#F3D299"};
    padding-left: 14px;
    color: rgba(248,250,252,0.96);
  }

  /* 精简 5 指标 KPI 卡片 */
  .kpi-strip {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 9px;
    margin-bottom: 18px;
  }
  .kpi-item {
    background: ${r.cardBg};
    border: 1px solid ${r.border};
    border-radius: 6px;
    padding: 10px 10px;
    text-align: center;
  }
  .kpi-name { font-size: 10.5px; color: ${r.muted}; margin-bottom: 4px; font-weight: 600; }
  .kpi-pct { font-size: 15px; font-weight: 900; font-variant-numeric: tabular-nums; margin-bottom: 2px; }
  .kpi-sub { font-size: 9.5px; color: ${r.muted}; font-variant-numeric: tabular-nums; }

  /* 杂志目录 */
  .toc-box {
    background: ${r.cardBg};
    border: 1px solid ${r.border};
    border-radius: 8px;
    padding: 16px 20px;
    margin-bottom: 16px;
  }
  .toc-head {
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    letter-spacing: 1.2px;
    color: ${r.accent};
    font-weight: 800;
    margin-bottom: 12px;
    padding-bottom: 6px;
    border-bottom: 1px solid ${r.border};
  }
  .toc-item {
    display: flex;
    gap: 12px;
    align-items: baseline;
    padding: 7px 0;
    border-bottom: 1px dashed ${r.border};
  }
  .toc-item:last-child { border-bottom: none; }
  .toc-num {
    font-family: "Songti SC", "STSong", Georgia, serif;
    font-size: 15px;
    font-weight: 900;
    color: ${r.accent};
    width: 24px;
    flex-shrink: 0;
  }
  .toc-eyebrow { font-size: 10.5px; color: ${r.muted}; font-weight: 700; margin-bottom: 2px; }
  .toc-headline { font-size: 12.8px; font-weight: 700; color: ${r.text}; }

  /* 杂志章节头：眉标 + 大号观点标题 */
  .editorial-sec-head {
    margin: 0 0 14px 0;
    padding-bottom: 8px;
    border-bottom: 1.5px solid ${r.accent};
  }
  .sec-eyebrow {
    display: flex;
    justify-content: space-between;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 1.2px;
    color: ${r.accent};
    margin-bottom: 4px;
  }
  .sec-title {
    font-family: "Songti SC", "STSong", "Noto Serif SC", Georgia, serif;
    font-size: 18px;
    font-weight: 900;
    color: ${r.text};
    margin: 0;
    line-height: 1.38;
  }

  .chart-card, .box {
    background: ${r.cardBg};
    border: 1px solid ${r.border};
    border-radius: 7px;
    padding: 12px 15px;
    margin-bottom: 14px;
  }
  .box-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 11.8px;
    font-weight: 700;
    color: ${r.text};
    margin-bottom: 8px;
  }
  .legend-row { display: flex; gap: 10px; flex-wrap: wrap; font-size: 10px; font-weight: 500; }
  .legend-item { display: inline-flex; align-items: center; gap: 4px; color: ${r.sub}; }
  .legend-item i { display: inline-block; width: 8px; height: 2.5px; border-radius: 2px; }
  table { width: 100%; border-collapse: collapse; font-size: 10.5px; }
  th, td { padding: 5.5px 7px; border-bottom: 1px solid ${r.border}; text-align: left; }
  th { background: ${r.subtleBg}; color: ${r.muted}; font-weight: 700; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .up { color: ${r.up}; }
  .down { color: ${r.down}; }
  .muted { color: ${r.muted}; }
  .hi-up { color: ${r.up}; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-down { color: ${r.down}; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-num { color: ${y?"#FDE68A":"#1C1917"}; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hi-key { color: ${y?"#FDE68A":"#9A6B2F"}; font-weight: 700; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }
  .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .prose { font-size: 12.2px; line-height: 1.82; color: ${r.sub}; margin: 0 0 10px 0; }
  .pill {
    display: inline-block;
    padding: 1px 7px;
    border-radius: 999px;
    background: ${r.subtleBg};
    border: 1px solid ${r.border};
    font-size: 10px;
    font-weight: 700;
  }
  .ruler-track {
    position: relative;
    height: 10px;
    border-radius: 5px;
    background: linear-gradient(90deg, #059669 0%, #D97706 50%, #DC2626 100%);
    margin: 7px 0 5px;
  }
  .ruler-pin {
    position: absolute;
    top: -2px;
    width: 12px;
    height: 14px;
    border-radius: 3px;
    background: ${y?"#F8FAFC":"#1C1917"};
    border: 2px solid ${y?"#0F172A":"#FFFFFF"};
  }
  .stance-box {
    background: ${y?"rgba(212,180,106,0.12)":"#FDF8EE"};
    border: 1px solid ${y?"rgba(212,180,106,0.38)":"#E5CCA0"};
    border-left: 4px solid ${r.accent};
    border-radius: 6px;
    padding: 12px 15px;
    font-size: 13.8px;
    font-weight: 800;
    color: ${y?"#FDE68A":"#78350F"};
    margin-bottom: 12px;
  }
  .dir-card {
    background: ${r.subtleBg};
    border: 1px solid ${r.border};
    border-radius: 6px;
    padding: 10px 12px;
  }
  .dir-title { font-size: 12.2px; font-weight: 800; margin-bottom: 4px; color: ${r.text}; }
  .dir-num { color: ${r.accent}; margin-right: 4px; }
  .dir-body { font-size: 11.4px; color: ${r.sub}; line-height: 1.66; }
  .dir-anchor { font-size: 10.2px; color: ${r.muted}; margin-top: 5px; padding-top: 5px; border-top: 1px dashed ${r.border}; }
  .call-warn { border-left: 3px solid #D97706; background: ${r.subtleBg}; padding: 9px 12px; border-radius: 5px; font-size: 11.5px; }
  .call-risk { border-left: 3px solid #DC2626; background: ${r.subtleBg}; padding: 9px 12px; border-radius: 5px; font-size: 11.5px; }
  .doc-footer {
    margin-top: 16px;
    padding-top: 9px;
    border-top: 1px solid ${r.border};
    display: flex;
    justify-content: space-between;
    gap: 12px;
    font-size: 9.8px;
    color: ${r.muted};
  }
  ul { margin: 5px 0 0 18px; padding: 0; }
  li { margin-bottom: 5px; color: ${r.sub}; font-size: 11.6px; }
</style>
</head>
<body>

  <!-- PAGE 1: 私行杂志封面 + 核心指标条 + 观点导览目录 -->
  <div class="page">
    <div class="cover-banner">
      <div class="cover-kicker">
        <span>${a(u.horizon_tag||"见微 · 周期观察")} · ASTOCK LENS</span>
        <span>${a(b.author_tag||"投研服务专席")}</span>
      </div>
      <h1 class="cover-title">${a(m)}</h1>
      <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
        <div class="cover-anchor">${a(E)}</div>
        ${M?`<div class="cover-anchor" style="background:rgba(245,158,11,0.28); border:1px solid rgba(252,211,77,0.65); color:#FEF3C7; font-weight:700;">敬呈：${a(M)} 专属私享版</div>`:""}
      </div>
      ${p?.grounding?.passed===!1||p?.compliance?.passed===!1?'<div class="cover-anchor">待核验草稿 · 请勿对外发布</div>':""}
      <div class="cover-summary">${te(p?.executive_summary||"暂无总定调")}</div>
    </div>

    ${ee?`<div class="kpi-strip avoid-break">${ee}</div>`:""}

    <div class="toc-box avoid-break">
      <div class="toc-head">
        <span>本期核心观点导览 · EXECUTIVE CONTENTS</span>
        <span>宏观坐标：${a(f.regime_label||"观察期")} · 日均成交 ${_?.avg_turnover_yi!=null?`${Math.round(_.avg_turnover_yi)}亿`:"--"}</span>
      </div>
      <div class="toc-item">
        <div class="toc-num">${a(v.review?.num||"01")}</div>
        <div>
          <div class="toc-eyebrow">${a(v.review?.eyebrow||"核心复盘")}</div>
          <div class="toc-headline">${a(H.headline||"区间走势与核心定价主线")}</div>
        </div>
      </div>
      <div class="toc-item">
        <div class="toc-num">${a(v.macro?.num||"02")}</div>
        <div>
          <div class="toc-eyebrow">${a(v.macro?.eyebrow||"资金与宏观")}</div>
          <div class="toc-headline">${a($.headline||"宏观流动性与结构博弈解读")}</div>
        </div>
      </div>
      <div class="toc-item">
        <div class="toc-num">${a(v.outlook?.num||"03")}</div>
        <div>
          <div class="toc-eyebrow">${a(v.outlook?.eyebrow||"前瞻与催化")}</div>
          <div class="toc-headline">${a(i.headline||"下阶段关键催化与情景推演")}</div>
        </div>
      </div>
      <div class="toc-item">
        <div class="toc-num">${a(v.advice?.num||"04")}</div>
        <div>
          <div class="toc-eyebrow">${a(v.advice?.eyebrow||"应对策略")}</div>
          <div class="toc-headline">${a(l.stance_headline||"资产配置与风险修正线")}</div>
        </div>
      </div>
      <div class="toc-item">
        <div class="toc-num">附</div>
        <div>
          <div class="toc-eyebrow">数据附录 · DATA APPENDIX</div>
          <div class="toc-headline">宽基与跨资产明细、行业拥挤度榜单、6维宏观斜率台账${I.length>0?`及 ${M||"VIP"} 持仓体检专页`:""}</div>
        </div>
      </div>
    </div>

    ${k.has_prior?`<div class="box avoid-break" style="border-left:3px solid ${r.accent};">
            <div class="box-head"><span>上期观点回溯验真（${a(k.prior_date)}）</span><span class="muted">透明复盘</span></div>
            <div style="font-size:11.5px; color:${r.sub};">前瞻：${a(k.prior_thesis)}</div>
            <div style="font-size:11.8px; font-weight:700; color:${r.text}; margin-top:3px;">${a(k.actual_outcome)}</div>
          </div>`:""}
  </div>

  <!-- PAGE 2: 01 + 02 深度主叙事与核心图表（杂志留白排版） -->
  <div class="page page-break">
    ${be("review",H.headline)}

    ${js(t?.index_chart,y)}

    ${j?.available?`<div class="box avoid-break">
            <div class="box-head">
              <span>沪深300 涨跌归因（${a(j.driver_label)}）</span>
              <span class="num ${q(j.total_pct)}"><b>区间涨跌 ${Z(j.total_pct)}</b></span>
            </div>
            <div class="grid-2" style="font-size:11.5px;">
              <div>估值 PE 贡献：<b class="${q(j.pe_contribution_pct)}">${Z(j.pe_contribution_pct)}</b>（${a(j.start_pe)}x → ${a(j.end_pe)}x）</div>
              <div>盈利 EPS 贡献：<b class="${q(j.eps_contribution_pct)}">${Z(j.eps_contribution_pct)}</b></div>
            </div>
          </div>`:""}

    <div class="box avoid-break">
      <p class="prose">${te(H.recap||"")}</p>
      ${W?.style_tag?`<div style="font-size:11px; color:${r.muted}; margin-bottom:6px;">
              结构坐标：<b>${a(W.style_tag)}</b> · ${a(W.structure_tag)}（成长-大盘剪刀差 ${Z(W.growth_vs_value)}${W.industry_dispersion!=null?` · 行业首尾极差 ${W.industry_dispersion}%`:""}）
            </div>`:""}
      ${(H.anomalies||[]).length>0?`<ul>${(H.anomalies||[]).map(s=>`<li>${te(s)}</li>`).join("")}</ul>`:""}
    </div>

    <div style="margin-top:20px;">
      ${be("macro",$.headline)}
    </div>

    ${ae!=null?`<div class="box avoid-break">
            <div class="box-head">
              <span>沪深300 股权风险溢价（ERP）近5年赔率标尺</span>
              <span class="num ${ae>=65?"up":""}"><b>ERP ${a(N.erp_pct)}% · ${ae}%分位（PE ${a(N.hs300_pe)}x）</b></span>
            </div>
            <div class="ruler-track"><div class="ruler-pin" style="left:calc(${ae}% - 6px);"></div></div>
            <div style="display:flex; justify-content:space-between; font-size:9.8px; color:${r.muted};">
              <span>0% 偏贵拥挤区</span><span>50% 历史中枢</span><span>100% 高赔率击球区</span>
            </div>
          </div>`:""}

    ${(G.pillars||[]).length>0?`<div class="box avoid-break">
            <div class="box-head"><span>四维宏观定价罗盘（0~100定量评分）</span></div>
            <div class="grid-4" style="margin-bottom:6px;">
              ${(G.pillars||[]).map(s=>`<div style="background:${r.subtleBg}; padding:7px 9px; border-radius:6px;">
                  <div style="display:flex; justify-content:space-between; font-size:10.5px;"><span>${a(s.label)}</span><b>${a(s.score)}分</b></div>
                  <div style="font-size:9.5px; color:${r.muted}; margin-top:2px;">${a(s.hint)}</div>
                </div>`).join("")}
            </div>
          </div>`:""}

    <div class="box avoid-break">
      <p class="prose">${te($.analysis||"")}</p>
      ${($.transmission_points||[]).length>0?`<ul>${($.transmission_points||[]).slice(0,4).map(s=>`<li>${te(s)}</li>`).join("")}</ul>`:""}
    </div>
  </div>

  <!-- PAGE 3: 03 + 04 关键催化、应对策略与风险底线 -->
  <div class="page page-break">
    ${be("outlook",i.headline)}

    <div class="box avoid-break">
      <p class="prose"><b>核心情景推演：</b>${te(i.base_case||"")}</p>
      <div class="grid-2">
        <div class="dir-card"><b class="up">走强确认锚：</b>${te(i.upside_catalyst||"--")}</div>
        <div class="call-risk"><b class="down">风险底线：</b>${te(i.pressure_scenario||"--")}</div>
      </div>
    </div>

    ${se}
    ${De}
    ${Ie}

    <div style="margin-top:20px;">
      ${be("advice",l.stance_headline)}
    </div>

    <div class="box avoid-break">
      ${l.stance_headline?`<div class="stance-box">${te(l.stance_headline)}</div>`:""}
      ${l.primary_playbook?`<p class="prose" style="color:${r.text}; font-size:12.4px;">${te(l.primary_playbook)}</p>`:""}
      ${fe?`<div class="grid-2" style="margin-bottom:11px;">${fe}</div>`:""}
      <div class="grid-2">
        ${l.trap_to_avoid?`<div class="call-warn"><b style="color:#D97706;">避坑提醒：</b>${te(l.trap_to_avoid)}</div>`:""}
        ${l.wrong_if?`<div class="call-risk"><b style="color:#DC2626;">证伪与修正线：</b>${te(l.wrong_if)}</div>`:""}
      </div>
    </div>

    <div class="doc-footer">
      <span>${a(b.compliance_footer||"风险提示：以上内容基于公开数据整理，仅供投研交流参考，不构成具体证券买卖建议或收益承诺。")}</span>
      <span style="white-space:nowrap;"><b>${a(b.author_tag||"投研服务专席")}</b> · ${a(p?.updated_at||"")}</span>
    </div>
  </div>

  <!-- PAGE 4: 独立数据附录（将所有高密度明细表后置，保证正文杂志级阅读体验） -->
  <div class="page page-break">
    <div class="editorial-sec-head">
      <div class="sec-eyebrow"><span>APPENDIX · 数据附录</span><span>全量台账与客观测算明细</span></div>
      <h2 class="sec-title">核心指数、行业拥挤度与宏观二阶导台账</h2>
    </div>

    <div class="box avoid-break">
      <div class="box-head">
        <span>核心宽基指数区间表现明细</span>
        <span class="muted">日均成交 ${_?.avg_turnover_yi!=null?`${Math.round(_.avg_turnover_yi)} 亿元`:"--"}</span>
      </div>
      <table>
        <thead><tr><th>核心指数</th><th class="num">期末收盘</th><th class="num">区间涨跌</th><th class="num">最大回撤</th><th class="num">区间高/低点</th></tr></thead>
        <tbody>${ie}</tbody>
      </table>
    </div>

    ${z.length>0?`<div class="box avoid-break">
            <div class="box-head"><span>全球大类资产同期坐标（场内 ETF 口径）</span></div>
            <table>
              <thead><tr><th>大类资产</th><th>资产属性</th><th class="num">区间涨跌</th><th class="num">区间最大回撤</th></tr></thead>
              <tbody>${pe}</tbody>
            </table>
          </div>`:""}

    <div class="grid-2 avoid-break" style="margin-bottom:14px;">
      <div class="box" style="margin-bottom:0;">
        <div class="box-head"><span class="up">同花顺行业领涨前八</span></div>
        <table>
          <thead><tr><th>#</th><th>行业</th><th class="num">复利</th><th class="num">拥挤度</th><th class="num">主力(亿)</th></tr></thead>
          <tbody>${n}</tbody>
        </table>
      </div>
      <div class="box" style="margin-bottom:0;">
        <div class="box-head"><span class="down">同花顺行业回调靠前</span></div>
        <table>
          <thead><tr><th>#</th><th>行业</th><th class="num">复利</th><th class="num">拥挤度</th><th class="num">主力(亿)</th></tr></thead>
          <tbody>${B}</tbody>
        </table>
      </div>
    </div>

    ${X}
    ${re}

    <div class="box avoid-break">
      <div class="box-head"><span>6 维宏观二阶导完整监测台账</span></div>
      <table>
        <thead><tr><th>核心宏观指标</th><th class="num">最新值</th><th class="num">二阶导斜率 / 分位 / 预期差</th><th>资产定价含义</th></tr></thead>
        <tbody>${le}</tbody>
      </table>
    </div>

    ${K.length>0?`<div class="box avoid-break">
            <div class="box-head"><span>宏观象限 → 资产/风格传导矩阵</span></div>
            <table>
              <thead><tr><th style="width:18%;">资产/风格</th><th style="width:18%;">景气定调</th><th>核心宏观驱动</th><th style="width:28%;">反转观察锚</th></tr></thead>
              <tbody>${oe}</tbody>
            </table>
          </div>`:""}

    ${Me}
    ${Oe}
  </div>
  ${He}

</body>
</html>`}const fs={weekly:"见微周报",monthly:"见微月报",annual:"见微年报"};function ws(t,p,g){const D=g?.report||{},y=D.review||{},A=D.advice||{},u=D.wechat_outreach||{},b=p==="monthly"?"月报":p==="annual"?"年报":"周报",C=String(D.executive_summary||y.headline||"").trim(),v=String(A.stance_headline||"").trim();return t==="steady"&&u.vip_dm?String(u.vip_dm):t==="active"?`您好，把这期${b}浓缩成了一张小图发您。

${C||"盘面结构分化明显，资金节奏有切换。"}${v?`
接下来重点看：${v}。`:""}

您手头进攻仓位这期有做高低切换吗？需要完整版 PDF 我直接发您。`:t==="cash"?`您好，这期${b}帮您提炼了几个硬数字做成了卡片。

${C||"目前市场仍在换挡消化期，反而是观望资金挑舒服位置的窗口。"}

您最近有重点关注哪块方向吗？后面如果有回踩确认信号我提前提醒您。`:`您好，把这期${b}核心结论压缩成了一张小图。

${C||"大盘与成长风格分化，年底资金更看重确定性。"}${v?`
下阶段我重点盯的是：${v}。`:""}

您这边近期仓位打算偏稳健拿底仓，还是留一点机动资金等机会？`}const $s=({data:t,granularity:p,advisorThesis:g,onReportUpdated:D})=>{const[y,A]=h.useState("wechat"),[u,b]=h.useState("steady"),[C,v]=h.useState(""),[x,z]=h.useState(!1),[j,_]=h.useState(!1),[w,W]=h.useState(!1),f=t?.report||{},N=f.review||{},J=f.macro_transmission||{},P=f.outlook||{},G=f.advice||{},K=t?.bounds||{},V=fs[p]||"见微周报",Q=K.review_label||`${t?.period_start||""} – ${t?.period_end||""}`,U=String(t?.period_key_date||t?.period_end||"latest"),R=h.useMemo(()=>Be(t),[t]);h.useEffect(()=>{v(ws(u,p,t))},[u,p,t?.period_key_date,f.wechat_outreach?.vip_dm,f.executive_summary]);const c=h.useMemo(()=>{const i=Array.isArray(t?.indices)?t.indices:[],l=i.find(E=>E.symbol==="sh000300")||i[0],k=i.find(E=>E.symbol==="sh000688")||i.find(E=>E.symbol==="sz399006")||i[1],o=t?.turnover||{},d=t?.industries||{},m=d.can_rank!==!1&&Array.isArray(d.top)?d.top[0]:null,F=[];return l&&F.push({name:String(l.name||"沪深300"),val:ue(l.period_pct),sub:l.end_close!=null?`收 ${l.end_close}`:"核心宽基",cls:Number(l.period_pct)>=0?"up":"down"}),k&&F.push({name:String(k.name||"科创/创业"),val:ue(k.period_pct),sub:k.end_close!=null?`收 ${k.end_close}`:"成长风格",cls:Number(k.period_pct)>=0?"up":"down"}),F.push({name:"日均成交",val:Te(o.avg_turnover_yi),sub:o.diff_pct!=null?`环比 ${Number(o.diff_pct)>=0?"+":""}${Number(o.diff_pct).toFixed(1)}%`:"两市量能",cls:"gold"}),F.push({name:m?"领涨主线":"宏观坐标",val:m?String(m.name):String(t?.macro?.regime_label||"观察期").split(/[·｜|]/)[0]?.trim()||"观察期",sub:m?ue(m.period_pct):t?.macro?.erp?.erp_pct!=null?`ERP ${t.macro.erp.erp_pct}%`:"结构轮动",cls:"up"}),F.slice(0,4)},[t]),T=N.headline||f.executive_summary||"本期核心定价判断",O=G.stance_headline||Array.isArray(G.focus_directions)&&G.focus_directions[0]?.anchor||P.base_case||"盯紧量能与核心主线持续性，控制回撤节奏。",Y=async()=>{z(!0);try{const i=await ne("/api/periodic-reports/rewrite-section",{method:"POST",body:JSON.stringify({granularity:p,end_date:U,section:"wechat",persona:u,instruction:"写得更像熟人私聊，90~130字，带1个硬数字和1个低门槛反问句，专门促成高净值客户回复",advisor_thesis:g,current_report:f})});if(i?.report){D(i.report);const l=i.report?.wechat_outreach?.vip_dm;l&&v(String(l)),S.success("已按当前客群重写 1v1 微信破冰话术")}}catch(i){S.error(i.message||"重写话术失败")}finally{z(!1)}},M=async(i,l,k,o)=>{_(!0);try{await cs({elementId:i,filename:`${V}_${U}.png`,copyToClipboard:o,cardLabel:k,fixedWidth:l,scale:2})}finally{_(!1)}},I=i=>{const l=window.open("","_blank","width=860,height=1020");if(!l){S.warning("浏览器拦截了打印窗口，请允许弹窗后重试");return}l.document.write(i),l.document.close(),window.setTimeout(()=>l.print(),300)},H=async()=>{W(!0);const i=Ae(t,f,"classic"),l=`${V}_${U}.pdf`;try{const k=await fetch("/api/periodic-reports/pdf",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({html:i,filename:l,template_ver:"jianwei-v3"})});if(!k.ok){if(k.status===503){S.info("本地静默 PDF 引擎未启用，已自动切换为浏览器打印另存 PDF"),I(i);return}throw new Error(`导出失败 (${k.status})`)}const o=await k.blob(),d=URL.createObjectURL(o),m=document.createElement("a");m.href=d,m.download=l,m.click(),URL.revokeObjectURL(d),S.success(`已导出正式版 PDF：${l}`)}catch(k){S.warning(`${k.message||"PDF 静默导出失败"}，已打开浏览器打印窗口`),I(i)}finally{W(!1)}},$=h.useMemo(()=>{const i=Array.isArray(G.focus_directions)?G.focus_directions:[];return i.length>0?i.slice(0,3).map(l=>({k:String(l.direction||"关注锚"),v:String(l.anchor||l.why||"")})):[]},[G.focus_directions]);return e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-delivery-tabs",children:[e.jsxs("button",{type:"button",className:`jw3-d-tab ${y==="wechat"?"active":""}`,onClick:()=>A("wechat"),children:[e.jsx("strong",{children:"① 1v1 微信破冰包"}),e.jsx("span",{children:"竖版数据卡 PNG + 真人私聊话术"})]}),e.jsxs("button",{type:"button",className:`jw3-d-tab ${y==="longcard"?"active":""}`,onClick:()=>A("longcard"),children:[e.jsx("strong",{children:"② 朋友圈 / 群精华长图"}),e.jsx("span",{children:"30 秒滑完 · 克制专业感"})]}),e.jsxs("button",{type:"button",className:`jw3-d-tab ${y==="pdf"?"active":""}`,onClick:()=>A("pdf"),children:[e.jsx("strong",{children:"③ 正式版 PDF 简报"}),e.jsx("span",{children:"月/年报及客户追问详版专用"})]})]}),y==="wechat"&&e.jsxs("div",{className:"jw3-wechat-layout",children:[e.jsx("div",{style:{display:"flex",flexDirection:"column",alignItems:"center",gap:12},children:e.jsxs("div",{className:"jw3-share-card",id:"jw3-share-card-export",children:[e.jsxs("div",{className:"jw3-sc-top",children:[e.jsx("div",{className:"jw3-sc-brand",children:V}),e.jsx("div",{className:"jw3-sc-date",children:Q})]}),e.jsx("div",{className:"jw3-sc-headline",children:T}),e.jsx("div",{className:"jw3-sc-metrics",children:c.map((i,l)=>e.jsxs("div",{className:"jw3-sc-tile",children:[e.jsx("div",{className:"jw3-sc-tile-name",children:i.name}),e.jsx("div",{className:`jw3-sc-tile-val ${i.cls}`,children:i.val}),e.jsx("div",{className:"jw3-sc-tile-sub",children:i.sub})]},l))}),e.jsxs("div",{className:"jw3-sc-watch",children:[e.jsx("div",{className:"jw3-sc-watch-label",children:"下期只盯一件事"}),e.jsx("div",{className:"jw3-sc-watch-text",children:O})]}),e.jsxs("div",{className:"jw3-sc-footer",children:[e.jsx("span",{children:"数据来源：交易所公开行情"}),e.jsx("span",{children:"仅作交流 · 不构成建议"})]})]})}),e.jsxs("div",{className:"jw3-outreach-panel",children:[e.jsxs("div",{style:{display:"flex",justifyContent:"space-between",alignItems:"center",gap:8},children:[e.jsx("strong",{style:{fontSize:15},children:"配图私发话术（专门促成回复）"}),e.jsx("span",{style:{fontSize:12,color:"var(--jw-ink-3)"},children:"约 100 字 · 像熟人聊天"})]}),e.jsx("div",{className:"jw3-persona-pills",children:[{key:"steady",label:"稳健配置型客户"},{key:"active",label:"偏交易活跃型"},{key:"cash",label:"空仓观望型"}].map(i=>e.jsx("button",{type:"button",className:`jw3-persona-pill ${u===i.key?"active":""}`,onClick:()=>b(i.key),children:i.label},i.key))}),e.jsxs("div",{className:"jw3-wechat-bubble-wrap",children:[e.jsx("textarea",{className:"jw3-wechat-bubble",value:C,onChange:i=>v(i.target.value)}),e.jsx("div",{className:"jw3-wechat-tip",children:"发送建议：先发左侧 1 张卡片，隔 3 秒发上面这段话"})]}),e.jsxs("div",{style:{display:"flex",gap:10,flexWrap:"wrap"},children:[e.jsx("button",{type:"button",className:"jw3-btn-primary",onClick:()=>os(C,"1v1 微信破冰话术"),children:"一键复制私聊话术"}),e.jsx("button",{type:"button",className:"jw3-btn-gold",disabled:j,onClick:()=>M("jw3-share-card-export",375,"竖版分享卡",!0),children:j?"导出中...":"复制卡片到微信 (Cmd+V)"}),e.jsx("button",{type:"button",className:"jw3-btn-ghost",disabled:j,onClick:()=>M("jw3-share-card-export",375,"竖版分享卡",!1),children:"下载 PNG"}),t?.ai_available&&e.jsx("button",{type:"button",className:"jw3-btn-ghost",disabled:x,onClick:Y,children:x?"AI 重写中...":"AI 按客群换一版"})]})]})]}),y==="longcard"&&e.jsxs("div",{className:"jw3-longcard-wrap",children:[e.jsxs("div",{className:"jw3-longcard",id:"jw3-longcard-export",children:[e.jsxs("div",{className:"jw3-lc-header",children:[e.jsxs("div",{className:"jw3-lc-kicker",children:[V," · ",Q]}),e.jsx("div",{className:"jw3-lc-title",children:T})]}),R.length>=3&&e.jsx("div",{className:"jw3-lc-metrics",children:R.slice(0,3).map(i=>e.jsxs("div",{className:"jw3-lc-metric-pill",children:[e.jsx("div",{className:"jw3-lc-metric-name",children:i.name}),e.jsx("div",{className:"jw3-lc-metric-val",style:{color:i.dir==="up"?"var(--jw-up)":i.dir==="down"?"var(--jw-down)":"var(--jw-ink)"},children:i.val})]},i.id))}),e.jsxs("div",{className:"jw3-lc-body",children:[e.jsxs("div",{className:"jw3-lc-block",children:[e.jsx("h4",{children:"01 · 核心定调"}),e.jsx("p",{children:f.executive_summary||N.recap||"--"})]}),e.jsxs("div",{className:"jw3-lc-block",children:[e.jsx("h4",{children:"02 · 多空分歧"}),e.jsxs("p",{children:[P.upside_catalyst?`多头：${P.upside_catalyst}`:J.analysis||"--",P.pressure_scenario?`
底线：${P.pressure_scenario}`:""]})]}),e.jsxs("div",{className:"jw3-lc-block",children:[e.jsx("h4",{children:"03 · 下期只盯"}),e.jsx("p",{children:$.length>0?$.map(i=>`· ${i.k}：${i.v}`).join(`
`):O})]})]}),e.jsxs("div",{className:"jw3-lc-foot",children:[e.jsx("span",{children:t?.config?.author_tag||"见微投研笔记"}),e.jsx("span",{children:"仅作市场复盘交流，不构成投资建议"})]})]}),e.jsxs("div",{style:{display:"flex",gap:10,flexWrap:"wrap"},children:[e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:j,onClick:()=>M("jw3-longcard-export",400,"朋友圈精华长图",!0),children:j?"导出中...":"复制长图到剪贴板"}),e.jsx("button",{type:"button",className:"jw3-btn-ghost",disabled:j,onClick:()=>M("jw3-longcard-export",400,"朋友圈精华长图",!1),children:"下载 2x 高清长图 PNG"})]})]}),y==="pdf"&&e.jsxs("div",{children:[e.jsxs("div",{className:"jw3-pdf-page",children:[e.jsxs("div",{className:"jw3-pdf-mast",children:[e.jsxs("div",{children:[e.jsx("div",{style:{fontSize:11,letterSpacing:2,color:"var(--jw-gold)",fontWeight:700},children:"JIANWEI PERIODIC BRIEF"}),e.jsxs("h2",{children:[V," · 市场深度简报"]})]}),e.jsxs("div",{className:"jw3-pdf-meta",children:[Q,e.jsx("br",{}),"数据已通过程序核对"]})]}),e.jsxs("div",{className:"jw3-pdf-verdict",children:[e.jsx("strong",{children:"核心结论："}),f.executive_summary||T]}),e.jsxs("table",{className:"jw3-pdf-table",children:[e.jsx("thead",{children:e.jsxs("tr",{children:[e.jsx("th",{children:"核心标的 / 指标"}),e.jsx("th",{children:"最新读数"}),e.jsx("th",{children:"周期涨跌 / 变化"}),e.jsx("th",{children:"核对来源"})]})}),e.jsx("tbody",{children:R.slice(0,6).map(i=>e.jsxs("tr",{children:[e.jsx("td",{children:i.name}),e.jsx("td",{children:i.sub||"--"}),e.jsx("td",{style:{color:i.dir==="up"?"var(--jw-up)":i.dir==="down"?"var(--jw-down)":"var(--jw-ink)",fontWeight:600},children:i.val}),e.jsxs("td",{style:{fontFamily:"var(--jw-mono)",fontSize:11,color:"var(--jw-ink-3)"},children:["[",i.id,"] 已核对"]})]},i.id))})]}),e.jsxs("div",{className:"jw3-pdf-sec",children:[e.jsxs("h3",{children:["一、主线判断：",N.headline||""]}),e.jsx("p",{children:N.recap||"--"})]}),e.jsxs("div",{className:"jw3-pdf-sec",children:[e.jsxs("h3",{children:["二、核心分歧与风险边界：",J.headline||""]}),e.jsxs("p",{children:[J.analysis||""," ",P.upside_catalyst?`走强确认：${P.upside_catalyst}`:""," ",P.pressure_scenario?`防守底线：${P.pressure_scenario}`:""]})]}),e.jsxs("div",{className:"jw3-pdf-sec",children:[e.jsxs("h3",{children:["三、下阶段验证锚点：",G.stance_headline||""]}),e.jsx("p",{children:G.primary_playbook||P.base_case||O})]}),e.jsxs("div",{className:"jw3-pdf-foot",children:[e.jsx("span",{children:t?.config?.compliance_footer||"免责声明：本简报基于公开行情整理，仅作投研交流，不构成具体投资建议。"}),e.jsx("span",{children:t?.config?.author_tag||"投研服务专席"})]})]}),e.jsxs("div",{style:{display:"flex",justifyContent:"center",gap:12,marginTop:20},children:[e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:w,onClick:H,children:w?"正在生成 PDF...":"下载正式版 PDF（私行杂志排版）"}),e.jsx("button",{type:"button",className:"jw3-btn-ghost",onClick:()=>I(Ae(t,f,"classic")),children:"浏览器打印 / 另存 PDF"})]})]})]})},Is=()=>{const[t,p]=h.useState("weekly"),[g,D]=h.useState(void 0),[y,A]=h.useState(1),u=h.useRef(0),[b,C]=h.useState(null),[v,x]=h.useState(!1),[z,j]=h.useState(!1),[_,w]=h.useState(!1),[W,f]=h.useState(""),[N,J]=h.useState(0),[P,G]=h.useState([]),[K,V]=h.useState(!1),[Q,U]=h.useState(""),R=h.useRef(null),c=h.useRef(null);h.useEffect(()=>()=>{R.current!=null&&window.clearInterval(R.current),c.current!=null&&window.clearInterval(c.current)},[]);const T=h.useCallback(async(o,d,m=!1)=>{const F=++u.current;x(!0);try{const E=new URLSearchParams({granularity:o});d&&E.set("end_date",d),m&&E.set("force","true");const r=await ne(`/api/periodic-reports?${E.toString()}`);u.current===F&&(C(r),U(String(r?.materials?.advisor_thesis||"")))}catch(E){S.error(E.message||"加载周期简报失败")}finally{u.current===F&&x(!1)}},[]);h.useEffect(()=>{T(t,g,!1)},[t,g,T]);const O=o=>{o===t||_||v||(C(null),D(void 0),p(o))},Y=async()=>{V(!0);try{const d=((await ne("/api/periodic-reports/sync-macro",{method:"POST",body:JSON.stringify({force:!0})})).sync?.synced||[]).length;S.success(`宏观与 ERP 台账同步完成（更新 ${d} 项）`),await T(t,g,!1)}catch(o){S.error(o.message||"同步宏观台账失败")}finally{V(!1)}},M=async()=>{if(!z){j(!0);try{const o=await ne("/api/periodic-reports/refresh",{method:"POST",body:JSON.stringify({granularity:t,end_date:g||b?.period_key_date,backfill_years:3,force:!0})});S.info(o.message||"已在后台启动事实台账补齐与快照封账"),R.current!=null&&window.clearInterval(R.current);let d=0;R.current=window.setInterval(async()=>{d+=1;try{const m=await ne("/api/periodic-reports/refresh-status");(m.status==="success"||m.status==="failed"||d>=45)&&(R.current!=null&&(window.clearInterval(R.current),R.current=null),j(!1),m.status==="success"?(S.success(m.message||"后台事实刷新与快照封账完成"),await T(t,g,!1)):m.status==="failed"&&S.error(m.message||"后台刷新失败"))}catch{d>=45&&R.current!=null&&(window.clearInterval(R.current),R.current=null,j(!1))}},1200)}catch(o){j(!1),S.error(o.message||"启动后台刷新失败")}}},I=h.useCallback((o,d)=>{G(m=>m.includes(o)?m:[...m,o]),C(m=>{if(!m)return m;const F=m.report||{},E={...F,source_mode:"ai"};if(o==="reasoning"&&d&&typeof d=="object")E.reasoning_brief=d;else if(o==="executive_summary"&&typeof d=="string")E.executive_summary=d;else if(o==="review"&&d&&typeof d=="object")E.review={...F.review||{},...d};else if(o==="macro_transmission"&&d&&typeof d=="object")E.macro_transmission={...F.macro_transmission||{},...d};else if(o==="outlook"&&d&&typeof d=="object")E.outlook={...F.outlook||{},...d};else if(o==="advice"&&d&&typeof d=="object")E.advice={...F.advice||{},...d};else if(o==="wechat_outreach"&&d&&typeof d=="object")E.wechat_outreach={...F.wechat_outreach||{},...d};else return m;return{...m,report:E}})},[]),H=async(o=!1)=>{w(!0),f("正在连接 AI 投研引擎..."),G([]),J(0);const d=performance.now();c.current!=null&&window.clearInterval(c.current),c.current=window.setInterval(()=>{J(Math.round((performance.now()-d)/100)/10)},200);const m={granularity:t,end_date:b?.period_key_date||b?.period_end||g,custom_focus:"",advisor_thesis:Q,force:o};try{const F=await fetch("/api/periodic-reports/ai/stream",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(m)});if([404,405,501].includes(F.status))throw new Error(`STREAM_FALLBACK_${F.status}`);if(!F.ok||!F.body)throw new Error("流式服务响应异常");const E=F.body.getReader(),r=new TextDecoder("utf-8");let ee="",ie=null,pe="";for(;;){const{done:B,value:X}=await E.read();if(B)break;ee+=r.decode(X,{stream:!0});const re=ee.split(`

`);ee=re.pop()||"";for(const ae of re){let le="message";const oe=[];for(const se of ae.split(`
`))se.startsWith("event:")?le=se.slice(6).trim():se.startsWith("data:")&&oe.push(se.slice(5).trim());if(oe.length!==0)try{const se=JSON.parse(oe.join(`
`));le==="stage"&&se.label?f(String(se.label)):le==="reasoning"?I("reasoning",se):le==="partial"&&se.key?I(String(se.key),se.value):le==="result"?ie=se:le==="error"&&(pe=String(se.detail||"流式生成失败"))}catch{}}}if(pe)throw new Error(pe);if(!ie?.report)throw new Error("未收到完整结果，请刷新页面查看已归档内容");C(B=>B&&{...B,report:ie.report,history:ie.history||B.history});const n=ie.elapsed_sec!=null?`，耗时 ${ie.elapsed_sec}s`:"";S.success(ie.cached?"命中同事实指纹缓存，已秒级恢复底稿":`已生成本期${b?.meta?.short_label||"周期"}底稿（${ie.model||"LLM"}${n}）`)}catch(F){const E=String(F?.message||"");if(E.startsWith("STREAM_FALLBACK_"))try{f("正在同步生成底稿...");const r=await ne("/api/periodic-reports/ai",{method:"POST",body:JSON.stringify(m)});C(ee=>ee&&{...ee,report:r.report,history:r.history||ee.history}),S.success(`已生成本期底稿（${r.model||"LLM"}）`)}catch(r){S.error(r.message||"AI 底稿生成失败")}else S.error(E||"AI 底稿生成失败")}finally{c.current!=null&&(window.clearInterval(c.current),c.current=null),w(!1),f(""),G([])}},i=(b?.bounds||{}).available_periods||[],l=(b?.history||[]).map(o=>({value:o.date,label:`${o.date}${o.has_ai?" · 已归档":""}`})),k=i.length>0?i:l;return e.jsxs("div",{className:"jw3-root",children:[e.jsxs("header",{className:"jw3-topbar",children:[e.jsxs("div",{className:"jw3-controls-left",children:[e.jsxs("div",{className:"jw3-brand",children:[e.jsx("div",{className:"jw3-brand-mark",children:"微"}),e.jsxs("div",{children:[e.jsx("span",{className:"jw3-brand-title",children:"见微"}),e.jsx("span",{className:"jw3-brand-sub",children:"周期简报"})]})]}),e.jsx("div",{className:"jw3-seg",children:[["weekly","周报"],["monthly","月报"],["annual","年报"]].map(([o,d])=>e.jsx("button",{type:"button",disabled:_||v,className:`jw3-seg-btn ${t===o?"active":""}`,onClick:()=>O(o),children:d},o))}),k.length>0&&e.jsx(is,{size:"small",disabled:_||v,style:{width:220},value:g||b?.period_key_date,onChange:o=>{C(null),D(o)},options:k})]}),e.jsxs("div",{className:"jw3-stepper",children:[e.jsxs("button",{type:"button",className:`jw3-step-btn ${y===1?"active":""}`,onClick:()=>A(1),children:[e.jsx("span",{className:"jw3-num",children:"1"})," 底稿与核数室"]}),e.jsxs("button",{type:"button",className:`jw3-step-btn ${y===2?"active":""}`,onClick:()=>A(2),children:[e.jsx("span",{className:"jw3-num",children:"2"})," 对外交付台"]})]}),e.jsxs("div",{className:"jw3-actions-right",children:[y===1&&e.jsxs("button",{type:"button",className:"jw3-btn-gold",disabled:v||_||!b?.ai_available,onClick:()=>H(!1),title:b?.ai_available?"单遍深度推理 + 逐卡流式生成整篇底稿":"请先在系统设置中配置 AI Key",children:[e.jsx(Se,{}),_?`生成中 ${N.toFixed(1)}s`:"AI 生成底稿"]}),e.jsx("button",{type:"button",className:"jw3-btn-primary",disabled:!b,onClick:()=>A(o=>o===1?2:1),children:y===1?"满意，去生成交付物 →":"← 返回底稿微调"}),e.jsx(ds,{trigger:["click"],menu:{items:[{key:"force_ai",icon:e.jsx(Se,{}),label:"强制重算 AI 底稿（跳过缓存）",disabled:v||_||!b?.ai_available,onClick:()=>H(!0)},{key:"refresh",icon:e.jsx(Ze,{spin:z}),label:z?"后台刷新事实中...":"刷新事实基线",disabled:z,onClick:M},{key:"macro",icon:e.jsx(ps,{}),label:K?"同步宏观与 ERP 中...":"同步宏观与 ERP",disabled:K,onClick:Y}]},children:e.jsx("button",{type:"button",className:"jw3-btn-ghost",title:"数据维护",children:e.jsx(Qe,{})})})]})]}),e.jsx("main",{className:"jw3-container",children:e.jsx(Ke,{spinning:v&&!b,tip:"正在加载周期冻结事实包...",children:b?y===1?e.jsx(ys,{data:b,granularity:t,advisorThesis:Q,onAdvisorThesisChange:U,onReportUpdated:o=>C(d=>d&&{...d,report:o}),onMaterialsUpdated:o=>C(d=>d&&{...d,materials:o}),aiLoading:_,aiStageLabel:W,aiElapsedSec:N,streamingKeys:P}):e.jsx($s,{data:b,granularity:t,advisorThesis:Q,onReportUpdated:o=>C(d=>d&&{...d,report:o})}):e.jsx("div",{style:{minHeight:360,display:"flex",alignItems:"center",justifyContent:"center",color:"var(--jw-ink-3)",fontSize:13.5},children:"正在加载见微周期简报工作台..."})})})]})};export{Is as PeriodicReportPage};
