import React,{useEffect,useState} from 'react';
import {Alert,Button,Input,Segmented,Select,Space,Tag,message} from 'antd';
import {apiFetch} from '../api';
import {useAccessMode} from '../utils/accessMode';
import {exportCardElementToPng,printCardElement} from '../utils/cardExport';
import {checkHeadlineCompliance,scanComplianceWords} from '../utils/complianceGuard';
import {recordOpsAction} from '../utils/dailyOpsStore';
import {ConversionToolkit} from './ConversionToolkit';
import {PureDataCardBody} from './PureDataCardBody';
import {Draft,Phase,marketFacts,richFactsContext,compose,limits,phases} from './dakangDraft';

type Props={phase:Phase;day:string;at?:string;id:string;data:any;title:string;view:string;
  reason:string;watch:string[];footer?:string;children:React.ReactNode};
type CardTheme='warm'|'navy';
type LayoutMode='card'|'split'|'research';

const THEME_STORAGE_KEY='astock_dakang_card_theme_v1';
const LAYOUT_STORAGE_KEY='astock_dakang_layout_mode_v1';
const secondaryActions=['换标题','再精简','删套话','突出判断','更像 dakang','AI 重新生成'];

const PALETTES:Record<CardTheme,{
  bg:string;text:string;titleColor:string;muted:string;brand:string;accent:string;
  gold:string;border:string;leadBg:string;tileBg:string;tileBorder:string;
  watchBg:string;pillBg:string;pillText:string;up:string;down:string;neutral:string;
}>={
  warm:{
    bg:'#FAF8F3',text:'#243038',titleColor:'#142029',muted:'#6E6A60',
    brand:'#115E54',accent:'#115E54',gold:'#C6A15B',border:'#DDD7C9',
    leadBg:'#F2EFE6',tileBg:'#FFFFFF',tileBorder:'#E6E0D3',
    watchBg:'#F0F5F3',pillBg:'#E6F0ED',pillText:'#115E54',
    up:'#C0392B',down:'#1B7A58',neutral:'#1F2D36',
  },
  navy:{
    bg:'#0F1B2D',text:'#DDE5F0',titleColor:'#F8FAFC',muted:'#94A3B8',
    brand:'#E2C27D',accent:'#D4AF63',gold:'#D4AF63',border:'#243652',
    leadBg:'#16253C',tileBg:'#132136',tileBorder:'#223552',
    watchBg:'#15263F',pillBg:'#1F3452',pillText:'#E8CC8C',
    up:'#F87171',down:'#34D399',neutral:'#F1F5F9',
  },
};

function loadInitialTheme():CardTheme{
  try{
    const saved=typeof window!=='undefined'?window.localStorage.getItem(THEME_STORAGE_KEY):null;
    if(saved==='navy'||saved==='warm') return saved;
  }catch{/* ignore */}
  return 'warm';
}

function loadInitialLayout():LayoutMode{
  try{
    const saved=typeof window!=='undefined'?window.localStorage.getItem(LAYOUT_STORAGE_KEY):null;
    if(saved==='card'||saved==='split'||saved==='research') return saved;
  }catch{/* ignore */}
  return 'card';
}

const DIGIT_SUFFIX_LABELS=['标普500','纳斯达克100','沪深300','中证2000','中证1000','中证500','科创50','北证50','上证50','富时A50'];

function parseFactTile(raw:string):{label:string;value:string;tone:'up'|'down'|'neutral'}{
  const s=raw.trim();
  let label='';
  let value='';
  const spaced=s.match(/^(.+?)\s+([+-]?\d+(?:\.\d+)?(?:%|亿|万亿|家|点)?)$/);
  if(spaced){
    label=spaced[1].trim();
    value=spaced[2].trim();
  }else{
    const known=DIGIT_SUFFIX_LABELS.find(k=>s.startsWith(k)&&s.length>k.length);
    if(known){
      label=known;
      value=s.slice(known.length).trim();
    }else{
      const m=s.match(/^(.*?[^\d.\s+-])\s*([+-]?\d+(?:\.\d+)?(?:%|亿|万亿|家|点)?)$/);
      if(!m||!m[1]) return {label:'',value:s,tone:'neutral'};
      label=m[1].trim();
      value=m[2].trim();
    }
  }
  const num=parseFloat(value);
  let tone:'up'|'down'|'neutral'='neutral';
  if(value.endsWith('%')||label.includes('较昨日')){
    if(num>0) tone='up';
    else if(num<0) tone='down';
  }else if(label==='涨'||label==='涨停'){
    tone='up';
  }else if(label==='跌'||label==='跌停'){
    tone='down';
  }
  const formatted=value.endsWith('%')&&num>0&&!value.startsWith('+')?`+${value}`:value;
  return {label,value:formatted,tone};
}

function mergeFreeformNote(d:Draft):string{
  return [d.view,d.reason,d.watch].map(s=>(s||'').trim()).filter(Boolean).join('\n\n');
}

function pureDataTitle(phase:Phase,day:string,at?:string):string{
  const shortDay=day?day.slice(5):'';
  if(phase==='morning') return [shortDay,'盘前数据简报'].filter(Boolean).join(' ');
  if(phase==='intraday') return [shortDay,at,'盘中数据简报'].filter(Boolean).join(' ');
  return [shortDay,'收盘数据简报'].filter(Boolean).join(' ');
}

export function Dakang(props:Props){
  return <Edition key={[props.phase,props.day,props.at].join('/')} {...props}/>;
}

function Edition({phase,day,at='',id,data,title,view,reason,watch,footer,children}:Props){
  const {isClientView}=useAccessMode();
  const [theme,setTheme]=useState<CardTheme>(loadInitialTheme);
  const [layoutMode,setLayoutMode]=useState<LayoutMode>(loadInitialLayout);
  const [manualModel,setModel]=useState('');
  const [models,setModels]=useState<string[]>([]);
  const [manual,setManual]=useState<Draft>();
  const [saved,setSaved]=useState<Draft & {metrics?:string[]}>();
  const [prior,setPrior]=useState<any[]>([]);
  const [version,setVersion]=useState<number>();
  const [busy,setBusy]=useState('');
  const [proposal,setProposal]=useState<Draft>();
  const [editing,setEditing]=useState(false);
  const [undo,setUndo]=useState<Draft>();
  const [failure,setFailure]=useState('');
  const initial=compose(phase,title,view,reason,watch,data);
  const draft=manual||saved||initial;
  const liveFacts=marketFacts(phase,data||{});
  const facts=liveFacts.length?liveFacts:(saved?.metrics??[]);
  const meta=[day,at].filter(Boolean).join(' · ');
  const phaseLabel=phases[phase];
  const note=footer||'仅供交流，不构成投资建议。市场有风险，投资需谨慎。';
  const valid=!!day&&(phase!=='intraday'||!!at);
  const gateBlocked=data?.fact_gate?.conclusion_allowed===false||!!data?.drafts?.gate_blocked||!!data?.gate_blocked;
  const gateReasons:string[]=Array.isArray(data?.fact_gate?.blocked_reasons)?data.fact_gate.blocked_reasons:[];
  const freeformNote=mergeFreeformNote(draft);
  const isPureDataCard=!freeformNote;
  const headlineCheck=draft.title.trim()?checkHeadlineCompliance(draft.title):{passed:true,hits:[] as string[]};
  const noteHits=scanComplianceWords(freeformNote);
  const allComplianceHits=Array.from(new Set([...headlineCheck.hits,...noteHits]));
  const blocked=gateBlocked||!valid||allComplianceHits.length>0;
  const count=freeformNote.length;
  const pal=PALETTES[theme];

  const handleThemeChange=(next:CardTheme)=>{
    setTheme(next);
    try{window.localStorage.setItem(THEME_STORAGE_KEY,next);}catch{/* ignore */}
  };
  const handleLayoutChange=(next:LayoutMode)=>{
    setLayoutMode(next);
    try{window.localStorage.setItem(LAYOUT_STORAGE_KEY,next);}catch{/* ignore */}
  };

  useEffect(()=>{
    if(!valid) return;
    let active=true;
    apiFetch('/api/dakang?'+new URLSearchParams({day,phase,at})).then(r=>{
      if(active){setFailure('');setSaved(r.latest||undefined);setPrior(r.prior||[]);setVersion(r.versions)}
    }).catch(()=>{if(active)setFailure('确认稿读取失败，请检查服务。下方为本次研究摘要。')});
    return ()=>{active=false};
  },[day,phase,at,valid]);

  const replace=(next:Draft)=>{setUndo(draft);setManual(next);setProposal(undefined)};

  const switchToPureDataCard=()=>{
    replace({title:pureDataTitle(phase,day,at),view:'',reason:'',watch:''});
    message.info('已切换为纯数据卡（零 AI 文案与套话标题），可直接复制长图或确认留稿');
  };

  async function submit(action:string){
    const save=action==='confirm';
    setBusy(action);
    const submitDraft=action==='合规微调'
      ? {title:draft.title,view:freeformNote,reason:'',watch:''}
      : draft;
    try{
      const r=await apiFetch('/api/dakang/'+(save?'confirm':'edit'),{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({day,phase,at,action,draft:submitDraft,
          manual_model:manualModel,versions:version,metrics:facts,original:initial,
          facts:richFactsContext(phase,data,facts,view,reason,watch||[])})});
      if(save){setSaved(r.latest);setManual(undefined);setVersion(r.versions);setEditing(false);setProposal(undefined);
        recordOpsAction({milestone:phase,label:`确认${phaseLabel}稿`});
        message.success(isPureDataCard?'纯数据卡已确认留稿':'确认稿已保存，后续时段将参考本次判断')}
      else if(action==='合规微调'||action==='AI 重新生成'||(action==='换标题'&&!headlineCheck.passed)){
        replace(r);
        message.success(
          action==='合规微调'
            ? '已完成最小幅度合规微调，保留了你的原话与语气'
            : action==='换标题'
              ? '已自动替换为合规标题'
              : '已重新生成，满意后点「确认留稿」即可',
        );
      }
      else setProposal(r);
    }catch(e:any){message.error(e.message||'操作失败，原稿已保留')}
    finally{setBusy('');setModel('')}
  }

  const image=(copy:boolean)=>{
    recordOpsAction({milestone:phase,incrementOutreach:true,label:copy?`复制${phaseLabel}长图`:`下载${phaseLabel}长图`});
    return exportCardElementToPng({
      elementId:id,
      fixedWidth:390,
      scale:2,
      filename:'dakang_'+phase+'_'+theme+'_'+day+'_'+at.replace(/:/g,'')+'.png',
      copyToClipboard:copy,
      cardLabel:[phaseLabel,meta].filter(Boolean).join(' · '),
    });
  };
  const printPdf=()=>{
    recordOpsAction({milestone:phase,incrementOutreach:true,label:`导出${phaseLabel}PDF`});
    return printCardElement(id,`dakang · ${phaseLabel} · ${day}`,pal.bg);
  };
  const signals:string[]=data?.verified_signals||[];
  const ready=!blocked&&version!=null&&!busy;
  const titleParts=draft.title.split('，');
  const parsedFacts=facts.map(parseFactTile);
  const gridCols=parsedFacts.length<=2?parsedFacts.length:parsedFacts.length===4?2:3;

  const clientStudio=(
    <div style={{maxWidth:layoutMode==='split'?'100%':560,margin:layoutMode==='split'?0:'0 auto',overflowWrap:'anywhere'}}>
      {failure&&<Alert type="warning" showIcon message={failure} style={{marginBottom:10}}/>}
      {gateBlocked&&<Alert
        type="error"
        showIcon
        message="数据质检强熔断：核心行情事实未通过校验，已拦截对客确认与长图导出"
        description={gateReasons.length?gateReasons.join('；'):'请先刷新当日行情数据，待核心指标完整后再生成对客卡片。'}
        style={{marginBottom:10}}
      />}
      {allComplianceHits.length>0&&<Alert
        type="warning"
        showIcon
        message={`命中合规红线词：${allComplianceHits.join('、')}`}
        description="你可以直接把标红的词手动改掉，或点右侧按钮仅做最小幅度合规替换（保留原话与语气）。"
        action={
          <Space size={6}>
            {noteHits.length>0&&<Button size="small" type="primary" loading={busy==='合规微调'} disabled={!!busy||gateBlocked||!valid} onClick={()=>submit('合规微调')}>合规微调（保原味）</Button>}
            {!headlineCheck.passed&&<Button size="small" danger loading={busy==='换标题'} disabled={!!busy||gateBlocked||!valid} onClick={()=>submit('换标题')}>换合规标题</Button>}
          </Space>
        }
        style={{marginBottom:10}}
      />}

      <div style={{display:'flex',flexWrap:'wrap',justifyContent:'space-between',alignItems:'center',gap:8,
        background:'#F8FAFC',border:'1px solid #E2E8F0',borderRadius:10,padding:'8px 10px',marginBottom:10}}>
        <Space wrap size={6}>
          <Button type="primary" size="small" onClick={()=>setEditing(!editing)}>{editing?'收起手记':'写大康手记'}</Button>
          {!isPureDataCard&&(
            <Button size="small" loading={busy==='合规微调'} disabled={!!busy||gateBlocked||!valid} onClick={()=>submit('合规微调')}>
              合规微调（保原味）
            </Button>
          )}
          {!isPureDataCard?(
            <Button size="small" disabled={!!busy} onClick={switchToPureDataCard}>纯数据卡</Button>
          ):(
            <Button size="small" disabled={!!busy} onClick={()=>replace(initial)}>填入研究底稿</Button>
          )}
          {undo&&<Button size="small" disabled={!!busy} onClick={()=>replace(undo)}>撤销</Button>}
        </Space>
        <Space wrap size={6}>
          <Button size="small" disabled={!ready} onClick={()=>submit('confirm')}>确认留稿</Button>
          <Button size="small" type="primary" ghost disabled={!ready} onClick={()=>image(true)}>复制长图</Button>
          <Button size="small" disabled={!ready} onClick={()=>image(false)}>下载</Button>
          <Button size="small" disabled={!ready} onClick={printPdf}>PDF</Button>
        </Space>
      </div>

      {editing&&<div style={{background:'#FFFFFF',border:'1px solid #E2E8F0',borderRadius:10,padding:14,marginBottom:12,
        display:'flex',flexDirection:'column',gap:10}}>
        <div style={{display:'flex',flexDirection:'column',gap:4}}>
          <div style={{display:'flex',justifyContent:'space-between',alignItems:'center',gap:8}}>
            <span style={{fontSize:12,fontWeight:600,color:'#475569'}}>卡片标题（选填，留空则无标题直出）</span>
            <Space size={8}>
              <Button type="link" size="small" style={{padding:0,height:'auto',fontSize:12}} onClick={()=>{
                setManual({...draft,title:pureDataTitle(phase,day,at)});setProposal(undefined);
              }}>用纯数据抬头</Button>
              {draft.title.trim()&&<Button type="link" size="small" style={{padding:0,height:'auto',fontSize:12}} onClick={()=>{
                setManual({...draft,title:''});setProposal(undefined);
              }}>清空标题</Button>}
            </Space>
          </div>
          <Input disabled={!!busy} value={draft.title} onChange={e=>{
            setManual({...draft,title:e.target.value});setProposal(undefined);
          }} placeholder="自己写一句人话标题，或直接留空"/>
        </div>
        <div style={{display:'flex',flexDirection:'column',gap:4}}>
          <div style={{display:'flex',justifyContent:'space-between',alignItems:'center'}}>
            <span style={{fontSize:12,fontWeight:600,color:'#475569'}}>大康手记（自由发挥，留空即导出纯数据卡）</span>
            {freeformNote&&<Button type="link" size="small" style={{padding:0,height:'auto',fontSize:12}} onClick={switchToPureDataCard}>清空变纯数据卡</Button>}
          </div>
          <Input.TextArea
            disabled={!!busy}
            autoSize={{minRows:4,maxRows:12}}
            value={freeformNote}
            placeholder="直接打你此刻的真实想法（方向明确就直说，不用凑两套剧本；没想法直接留空发纯数据卡）。"
            onChange={e=>{
              setManual({title:draft.title,view:e.target.value,reason:'',watch:''});
              setProposal(undefined);
            }}
          />
        </div>

        <details style={{borderTop:'1px dashed #E2E8F0',paddingTop:8,fontSize:12,color:'#64748B'}}>
          <summary style={{cursor:'pointer',userSelect:'none'}}>更多 AI 辅助工具（换标题 / 精简 / 指定本机模型）</summary>
          <div style={{marginTop:8,display:'flex',flexDirection:'column',gap:8}}>
            <Space wrap size={6}>
              {secondaryActions.map(a=><Button key={a} size="small" loading={busy===a} disabled={!!busy||!valid||(isPureDataCard&&a!=='换标题'&&a!=='AI 重新生成')}
                onClick={()=>submit(a)}>{a}</Button>)}
              <Button size="small" disabled={!!busy} onClick={()=>replace(initial)}>取当前研究摘要</Button>
            </Space>
            <Space wrap size={6}>
              <Button size="small" disabled={!!busy} onClick={async()=>{
                try{setBusy('models');const [ag,mp]=await Promise.allSettled(['status','magpie'].map(k=>apiFetch('/api/settings/channels/'+k)));
                  if(ag.status==='rejected'&&mp.status==='rejected')throw Error('本机订阅均不可用');
                  setModels([...(mp.status==='fulfilled'?mp.value.models.map((x:string)=>'magpie/'+x):[]),...(ag.status==='fulfilled'?ag.value.models:[])])}
                catch(e:any){message.error(e.message)}finally{setBusy('')}
              }}>读取本机模型</Button>
              <Select size="small" disabled={!!busy} value={manualModel} style={{width:235}} onChange={setModel}
                options={[{value:'',label:'下一次 · 跟随任务设置'},...models.filter(x=>x.startsWith('gemini-')||x.startsWith('magpie/gemini-web/')).map(value=>({value,label:value}))]}/>
            </Space>
          </div>
        </details>

        {proposal&&<div style={{background:'#F0F7FF',border:'1px solid #BAE0FF',borderRadius:8,padding:12,whiteSpace:'pre-line',fontSize:13,lineHeight:1.65}}>
          <div style={{fontWeight:700,color:'#0958D9',marginBottom:6}}>AI 候选稿预览</div>
          {[proposal.title,mergeFreeformNote(proposal)].filter(Boolean).join('\n\n')}
          <Space style={{marginTop:10}}>
            <Button size="small" type="primary" onClick={()=>replace(proposal)}>采纳候选稿</Button>
            <Button size="small" onClick={()=>setProposal(undefined)}>放弃</Button>
          </Space>
        </div>}
      </div>}

      <div style={{display:'flex',flexWrap:'wrap',alignItems:'center',gap:6,fontSize:12,color:'#64748B',marginBottom:8}}>
        <Tag color={manual?'gold':saved?'green':'blue'} style={{marginInlineEnd:0}}>
          {manual?'修改未确认':saved?`已确认 · 第 ${version} 版`:'默认底稿 · 可清空或改写'}
        </Tag>
        {isPureDataCard?(
          <Tag color="cyan" style={{marginInlineEnd:0}}>纯数据卡 · 零 AI 文案</Tag>
        ):(
          <>
            <span>手记 {count} / {limits[phase]} 字</span>
            {count>limits[phase]&&<span style={{color:'#D97706'}}>· 偏长，手机屏建议精简</span>}
          </>
        )}
      </div>

      <article id={id} style={{
        backgroundColor:pal.bg,
        color:pal.text,
        width:'100%',
        boxSizing:'border-box',
        borderTop:`3px solid ${pal.gold}`,
        borderRight:`1px solid ${pal.border}`,
        borderBottom:`1px solid ${pal.border}`,
        borderLeft:`1px solid ${pal.border}`,
        borderRadius:12,
        padding:'22px 20px 18px',
        fontFamily:'-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
        lineHeight:1.72,
        overflowWrap:'anywhere',
        fontSize:15,
        boxShadow:theme==='navy'?'0 12px 30px rgba(15,27,45,0.28)':'0 8px 24px rgba(20,32,41,0.06)',
      }}>
        <header style={{display:'flex',flexWrap:'wrap',justifyContent:'space-between',alignItems:'center',gap:8,
          borderBottom:`1px solid ${pal.border}`,paddingBottom:12}}>
          <div style={{display:'flex',alignItems:'baseline',gap:8}}>
            <strong style={{fontSize:20,letterSpacing:'0.04em',color:pal.brand,fontFamily:'Georgia, "Songti SC", serif'}}>dakang</strong>
            <span style={{fontSize:11,color:pal.muted,letterSpacing:'0.08em'}}>私享投研观察</span>
          </div>
          <div style={{display:'flex',alignItems:'center',gap:6}}>
            <span style={{fontSize:11,fontWeight:700,color:pal.pillText,backgroundColor:pal.pillBg,
              padding:'2px 8px',borderRadius:999,letterSpacing:'0.03em'}}>
              {isPureDataCard?(phase==='morning'?'盘前数据':phase==='intraday'?'盘中数据':'收盘数据'):phaseLabel}
            </span>
            {meta&&<span style={{fontSize:11.5,color:pal.muted,fontVariantNumeric:'tabular-nums'}}>{meta}</span>}
          </div>
        </header>

        {draft.title.trim() ? (
          <h2 style={{fontSize:21,fontWeight:700,lineHeight:1.42,margin:'16px 0 14px',color:pal.titleColor,letterSpacing:'-0.01em'}}>
            {titleParts.map((part,i)=><React.Fragment key={i}>{i>0&&<br/>}{part}{i<titleParts.length-1?'，':''}</React.Fragment>)}
          </h2>
        ) : (
          <div style={{height:12}}/>
        )}

        {isPureDataCard && data ? (
          <PureDataCardBody phase={phase} data={data} pal={pal}/>
        ) : (
          <>
            {!!parsedFacts.length&&<div style={{
              display:'grid',
              gridTemplateColumns:`repeat(${Math.max(1,gridCols)}, minmax(0, 1fr))`,
              gap:8,
              margin:'12px 0 14px',
            }}>
              {parsedFacts.map((item,i)=><div key={i} style={{
                backgroundColor:pal.tileBg,
                border:`1px solid ${pal.tileBorder}`,
                borderRadius:8,
                padding:'7px 9px',
                minWidth:0,
              }}>
                {item.label&&<div style={{fontSize:11,color:pal.muted,lineHeight:1.3,marginBottom:2,
                  overflow:'hidden',textOverflow:'ellipsis',whiteSpace:'nowrap'}}>{item.label}</div>}
                <div style={{
                  fontSize:13.5,
                  fontWeight:700,
                  lineHeight:1.3,
                  fontVariantNumeric:'tabular-nums',
                  color:item.tone==='up'?pal.up:item.tone==='down'?pal.down:pal.neutral,
                }}>{item.value}</div>
              </div>)}
            </div>}

            {!!freeformNote&&<div style={{
              backgroundColor:pal.leadBg,
              borderLeft:`3.5px solid ${pal.gold}`,
              borderRadius:8,
              padding:'13px 15px',
              margin:'12px 0 4px',
            }}>
              <div style={{fontSize:11,fontWeight:700,color:pal.accent,letterSpacing:'0.08em',marginBottom:6}}>大康手记</div>
              <div style={{fontSize:15,fontWeight:500,lineHeight:1.78,color:pal.titleColor,whiteSpace:'pre-line'}}>{freeformNote}</div>
            </div>}
          </>
        )}

        <footer style={{
          fontSize:11,
          lineHeight:1.5,
          marginTop:16,
          paddingTop:10,
          borderTop:`1px solid ${pal.border}`,
          color:pal.muted,
          display:'flex',
          justifyContent:'space-between',
          alignItems:'center',
          gap:8,
        }}>
          <span>{note}</span>
        </footer>
      </article>

      <ConversionToolkit phase={phase} day={day} at={at} data={data} draft={draft} note={note} ready={ready}/>

      {(signals.length>0||prior.length>0)&&<div style={{marginTop:10,padding:'10px 12px',background:'#F8FAFC',border:'1px solid #E2E8F0',borderRadius:10,fontSize:12,color:'#64748B'}}>
        {signals.map((s,i)=><div key={i}>内部验证 · {s}</div>)}
        {prior.length>0&&<details style={{marginTop:signals.length?6:0}}>
          <summary style={{cursor:'pointer'}}>内部核对 · 此前确认的判断（{prior.length}）</summary>
          {prior.map((p,i)=><p key={i} style={{margin:'6px 0 0'}}>{p.day} {p.label} · {p.view}<br/>{p.signals?.join(' / ')}</p>)}
        </details>}
      </div>}
    </div>
  );

  if(isClientView){
    const savedNote=saved?mergeFreeformNote(saved):'';
    return <div style={{width:'100%',minWidth:0}}>
      {saved&&!gateBlocked&&(
        <div style={{
          background:'#FAF8F3',
          border:'1px solid #DDD7C9',
          borderLeft:'3.5px solid #C6A15B',
          borderRadius:10,
          padding:'10px 14px',
          marginBottom:12,
          display:'flex',
          flexDirection:'column',
          gap:4,
        }}>
          <div style={{display:'flex',flexWrap:'wrap',alignItems:'center',gap:8,fontSize:12,color:'#6E6A60'}}>
            <strong style={{color:'#115E54'}}>大康手记 · {phaseLabel}</strong>
            {meta&&<span>{meta}</span>}
            <span style={{fontWeight:600,color:'#142029'}}>{saved.title}</span>
          </div>
          {savedNote&&<div style={{fontSize:13.5,color:'#243038',lineHeight:1.6,whiteSpace:'pre-line'}}>{savedNote}</div>}
        </div>
      )}
      {children}
    </div>;
  }

  return <div style={{width:'100%',minWidth:0}}>
    <div style={{display:'flex',flexWrap:'wrap',justifyContent:'space-between',alignItems:'center',gap:8,marginBottom:12}}>
      <Segmented
        value={layoutMode}
        onChange={v=>handleLayoutChange(v as LayoutMode)}
        options={[
          {label:'dakang 对客与转化',value:'card'},
          {label:'同屏看盘 + 出稿',value:'split'},
          {label:'完整看盘研究',value:'research'},
        ]}
      />
      {layoutMode!=='research'&&<Segmented
        size="small"
        value={theme}
        onChange={v=>handleThemeChange(v as CardTheme)}
        options={[
          {label:'私行宣纸',value:'warm'},
          {label:'深蓝暗金',value:'navy'},
        ]}
      />}
    </div>

    {layoutMode==='research'?<>{children}</>:layoutMode==='split'?(
      <div style={{display:'grid',gridTemplateColumns:'minmax(0, 1.35fr) minmax(380px, 460px)',gap:18,alignItems:'start'}}>
        <div style={{minWidth:0}}>{children}</div>
        <div style={{position:'sticky',top:14,minWidth:0}}>{clientStudio}</div>
      </div>
    ):clientStudio}
  </div>;
}
