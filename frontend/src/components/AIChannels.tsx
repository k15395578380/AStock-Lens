import React,{useState,useEffect} from 'react';
import {Alert,Button,Card,InputNumber,Progress,Select,Space,Table,Typography,message} from 'antd';
import {apiFetch} from '../api';

const base='/api/settings/channels';
const names:Record<string,string>={smart:'按任务智能分配',subscription:'仅订阅',api:'仅 API',api_first:'API 优先',subscription_first:'订阅优先'};
const choices=(obj:Record<string,string>)=>Object.entries(obj).map(([value,label])=>({value,label}));
export default function AIChannels({providers}:{providers:any}){
 const [mp,setMp]=useState<any>();
 const [mpError,setMpError]=useState('');
 async function discover(){
   try{setMpError('');setMp(await apiFetch(base+'/magpie'))}
   catch(e:any){setMp(undefined);setMpError(e.message)}
 }
 const [config,setConfig]=useState<any>();
 const [labels,setLabels]=useState<any>({});
 const [status,setStatus]=useState<any>();
 const [summary,setSummary]=useState<any[]>([]);
 const [busy,setBusy]=useState('');
 const [err,setErr]=useState('');
 const [model,setModel]=useState('gemini-4-hydrogen-low');
 const [local,setLocal]=useState(true);
 async function run(kind:string){
  setBusy(kind);setErr('');
  try{
   if(kind==='load'||kind==='stats')setSummary(await apiFetch(base+'/summary'));
   if(kind==='stats')return;
   if(kind==='load'){
    const data=await apiFetch(base);
    setConfig(data.config);setLabels(data.names);setLocal(data.local);if(data.local)void discover();
   }else if(kind==='save'){
    setConfig(await apiFetch(base,{method:'PUT',body:JSON.stringify(config)}));
    message.success('三通道设置已保存');
   }else if(kind==='test'){
    await apiFetch(base+'/test',{method:'POST',body:JSON.stringify({model})});
    message.success(model+' 已通过测试');
   }else setStatus(await apiFetch(base+'/status'));
  }catch(e:any){setErr(e.message||'操作失败');if(kind==='status')setStatus(undefined)}
  finally{setBusy('')}
 }
 useEffect(()=>{run('load')},[]);
 if(!config)return <Alert type={err?'error':'info'} message={err||'正在读取三通道设置'} action={<Button onClick={()=>run('load')}>重试</Button>}/>;
 const update=(key:string,patch:any)=>setConfig({...config,tasks:{...config.tasks,[key]:{...config.tasks[key],...patch}}});
 const models:string[]=status?.models||Array.from(new Set([model,config.reviewer,...Object.values(config.tasks).map((t:any)=>t.model)]));
 const modelList=models.map(value=>({value,label:value}));
 const apiOptions=[{label:'停止并提示',value:''},...Object.keys(providers||{}).map(value=>({value,label:providers[value].label||value}))];
 return <Card title="AI 三通道管理中心" extra={<Button type="primary" disabled={!local||!!busy} onClick={()=>run('save')}>保存调度规则</Button>}>
  <Space direction="vertical" style={{width:'100%'}} size={14}>
    {err&&<Alert type="warning" message={err}/>}
    {!local&&<Alert type="info" message="多租户服务已禁用本机订阅"/>}
    <Space wrap>
      调用模式 <Select disabled={!local} style={{width:180}} options={choices(names)} value={config.mode} onChange={mode=>setConfig({...config,mode})}/>
      额度保护线 <InputNumber min={0} max={90} value={config.reserve} onChange={n=>setConfig({...config,reserve:n??10})}/> %
      <Button loading={busy==='status'} disabled={!local||!!busy} onClick={()=>run('status')}>刷新登录、模型和额度</Button>
    </Space>
    <Typography.Text type="secondary">订阅使用本机 agy 登录。保存后全局模式优先于任务通道。仅订阅时禁止备用 API。选择备用服务商即允许订阅失败后按 API 预算付费。请在 agy 中核对额外积分开关。</Typography.Text>
    {local&&<Card size="small" title="Magpie · 本机订阅" extra={<Button onClick={discover}>重新发现</Button>}>
     {mpError?<Alert type="warning" message={mpError}/>:mp?<strong>{mp.url} · 已发现 {mp.count} 个配置，开放 {mp.models.length} 个订阅候选</strong>:'正在读取本机模型…'}
     <p>仅列出 Codex、Gemini Web 与 Monk 直连候选。列表可见不代表授权、额度或可用性已验证。Magpie 不提供统一剩余额度，保护线仅用于 AGY。</p>
     <div>订阅任务按 Magpie → AGY → 已指定备用 API 的顺序处理。仅 API 模式不走订阅。双模型复核使用 AGY。</div>
    </Card>}
    {status&&<>
      <strong>agy {status.version} · 已连接 · {models.length} 个可选配置</strong>
      {Object.entries(status.pools).map(([family,items]:[string,any])=><div key={family}><b>{family==='claude'?'Claude / GPT':'Gemini'}</b>
       {items.map((b:any)=><div key={b.window}>{b.window==='weekly'?'每周':'5 小时'}剩余
       <Progress style={{maxWidth:280,marginInline:14}} percent={Number(b.left.toFixed(2))}/>
       {b.reset?'重置于 '+new Date(b.reset).toLocaleString():'未返回重置时间'}</div>)}</div>)}
      <Space wrap><Select showSearch value={model} onChange={setModel} options={modelList} style={{width:270}}/>
       <Button disabled={!!busy} loading={busy==='test'} onClick={()=>run('test')}>测试该模型（消耗订阅额度）</Button></Space>
    </>}
    <Space wrap><b>本月通道用量</b><Button size="small" onClick={()=>run('stats')}>更新统计</Button></Space>
    <Space wrap>{summary.map(row=><Card size="small" key={row.name} title={row.name==='antigravity'?'本机订阅':row.name}>
      成功 {row.success} / {row.count} 次 · 平均 {row.seconds} 秒<br/>
      {row.name==='magpie'?'网关计费请在 Magpie 核对':row.name==='antigravity'?'按订阅额度核算':'API 估算 ¥'+row.cost}
    </Card>)}</Space>
    <Space wrap>内部研究复核模型 <Select style={{width:245}} options={modelList.filter(x=>x.value.startsWith('claude'))} value={config.reviewer} onChange={reviewer=>setConfig({...config,reviewer})}/>
     <Typography.Text type="secondary">双模型分别分析，再由首选模型综合，共三次调用。仅 Gemini 任务由 Carbon 或 Neon 复核，纯 API 模式暂停这类写作。</Typography.Text></Space>
    <Table rowKey="key" size="small" pagination={{pageSize:8}} scroll={{x:1260}}
     dataSource={Object.entries(config.tasks).map(([key,val]:[string,any])=>({...val,key}))}
     columns={[
      {title:'研究任务',render:(_,r:any)=>(labels[r.key]||r.key)+(r.gemini_only?' · 仅 Gemini':''),width:170},
      {title:'智能模式首选',render:(_,r:any)=><Select style={{width:116}} disabled={r.gemini_only} value={r.channel} options={choices({subscription:'订阅优先',api:'仅 API',api_first:'API 优先'})} onChange={channel=>update(r.key,{channel})}/>},
      {title:'Magpie 首选',render:(_,r:any)=><Select showSearch disabled={!local} style={{width:220}} value={r.magpie||''}
       options={[{label:'直接使用 AGY',value:''},...(mp?.models||[]).filter((x:string)=>!r.gemini_only||x.startsWith('gemini-web/')).map((value:string)=>({value,label:value}))]}
       onChange={magpie=>update(r.key,{magpie})}/>},
      {title:'AGY 模型',render:(_,r:any)=><Select showSearch style={{width:232}} value={r.model} options={modelList.filter(x=>!r.gemini_only||x.value.startsWith('gemini-'))} onChange={model=>update(r.key,{model})}/>},
      {title:'订阅失败后',render:(_,r:any)=><Select style={{width:150}} disabled={r.gemini_only} options={apiOptions} value={r.backup} onChange={backup=>update(r.key,{backup})}/>},
      {title:'订阅研究深度',render:(_,r:any)=><Select style={{width:125}} value={r.depth} options={choices({single:'单模型',auto:'重大行情双研',double:'双模型'})} onChange={depth=>update(r.key,{depth})}/>},
      {title:'每次超时（秒）',render:(_,r:any)=><InputNumber min={10} max={600} value={r.timeout} onChange={n=>update(r.key,{timeout:n??90})}/>}
     ]}/>
    <Typography.Text type="secondary">重大行情依据本次材料中的主要指数涨跌幅绝对值 ≥3%、涨停 ≥200 家或跌停 ≥100 家。材料缺失时可手动选择双模型。API 首选及其预算在下方配置。</Typography.Text>
  </Space>
 </Card>;
}
