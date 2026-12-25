import React from 'react';
import { Button, Checkbox, Input, Tag } from 'antd';

export function MemoryCenter({ center, change, save, saving }: any) {
  const notes = center.notes || {};
  const fields = {long:'长期环境与前提', stage:'阶段判断与改判条件', short:'短期计划与待验证信号', sectors:'板块跟踪与去弱留强'};
  const off:string[] = notes.off || [];
  return <div>
    <div style={{maxHeight:'54vh',overflowY:'auto',paddingRight:10}}>
      <p>以下笔记持续用于盘前、盘中和收盘分析。计划变化时可改写或清空。</p>
      {Object.entries(fields).map(([key,title])=><label key={key} style={{display:'block',marginBottom:12}}>
        <strong>{title}</strong>
        <Input.TextArea maxLength={500} autoSize={{minRows:2,maxRows:6}} value={notes[key] || ''}
          onChange={e=>change({...notes,[key]:e.target.value})}/>
      </label>)}
      <h4>按行情匹配的文章案例</h4>
      {(center.cases||[]).map(([name,tag,logic]:string[]) =>
        <div key={name} style={{marginBottom:12}}>
          <Checkbox checked={!off.includes(name)} onChange={e=>change({...notes,off:e.target.checked ? off.filter(x=>x!==name) : [...off,name]})}>
            <Tag>{tag}</Tag>{name}
          </Checkbox>
          <div style={{paddingLeft:24,color:'#58687b'}}>{logic}</div>
        </div>)}
      <h4>近期判断与验证条件</h4>
      {(center.history||[]).map((x:any,i:number)=><div key={i} style={{borderTop:'1px solid #ccd5df',padding:'10px 0'}}>
        <strong>{x.date} · {({morning:'盘前',intraday:'盘中',review:'收盘'} as any)[x.part]}</strong>
        <p>{x.view}</p>
        {(x.signals||[]).map((s:string,j:number)=><div key={j}>{s}</div>)}
        {x.change && <div>改判依据 · {x.change}</div>}
      </div>)}
    </div>
    <Button type="primary" style={{marginTop:12}} onClick={save} loading={saving}>保存笔记与案例选择</Button>
  </div>;
}
