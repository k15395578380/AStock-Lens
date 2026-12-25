const React=require('react'), {renderToStaticMarkup}=require('react-dom/server')
const {buildSync}=require('esbuild'), assert=require('node:assert/strict')
const base={stage_verdict:'今日判断样本',key_variables:'本轮核心变量',watch_signals:['验证依据样本']}
const previous_views=[{day:'2026-12-11',label:'收盘',view:'前一阶段样本。'}]
for (const [page, name, props, after] of [
  ['morning','MorningClientCard',{ws:{previous_views,drafts:{card_spec:base}},pickedNewsItems:[],watchSignalsText:'',wechatCopy:''},'昨夜今晨重点政策'],
  ['intraday','IntradayFlashCard',{instantBrief:{...base,previous_views,curve_date:'2026-12-14',breadth_summary:{up_count:2000,down_count:3000}}},'领涨主线'],
  ['review','ReviewClientCard',{data:{previous_views,date:'2026-12-14',client_card:{...base,headline:'缩量横盘，承接仍待验证',key_points:[{tag:'交投',title:'缩量'}]}}},'板块强弱风向标']
]) {
 const mod={exports:{}}
 const out=buildSync({entryPoints:['src/pages/'+page+'/'+name+'.tsx'],bundle:true,write:false,format:'cjs',platform:'node',packages:'external',loader:{'.css':'empty'}})
 new Function('module','require',out.outputFiles[0].text)(mod,require)
 const html=renderToStaticMarkup(React.createElement(mod.exports[name],props))
 const pos=html.indexOf('今日判断样本')
 assert(pos>=0 && html.includes('dakang') && html.includes('复制微信短文'),name)
 assert(!html.includes('前一阶段样本') && !html.includes('老虎'))
 if (process.argv[2]) {
    const fs=require('node:fs')
    if(page==='morning') Object.assign(props.ws,{today_date:'2026-12-15',ai_headline:'外围科技反弹，先看银行能否稳住',overseas_intraday:[{code:'example',name:'外盘科技',pct:1.2}],drafts:{card_spec:{stage_verdict:'昨天银行走强时，科技回落。今天就算科技高开，我也不急着上调预期。',key_variables:'如果科技一起来，银行马上回落，可能还是原来的资金在换方向。',watch_signals:['看银行能否稳住，再看成交能否超过昨天同期。']}}})
    if(page==='intraday') Object.assign(props.instantBrief,{snapshot_time:'11:30',polished_headline:'科技高开回落，接力还没出现',stage_verdict:'早上关注的两个方向里，只有银行稳住了。科技核心股回吐涨幅，我暂时维持震荡判断。',key_variables:'指数还红着，但下跌的股票更多。',watch_signals:['下午看科技回踩时有没有资金接。'],indices_summary:[{name:'上证指数',pct:0.26}],breadth_summary:{up_count:1830,down_count:3216},volume_summary:{current_turnover_yi:7280}})
    if (page==='review') Object.assign(props,{data:JSON.parse(fs.readFileSync(process.argv[2])),cardTitle:'盘后复盘',authorTag:'老虎'})
    const markup=renderToStaticMarkup(React.createElement(mod.exports[name],props))
    fs.writeFileSync('/tmp/ast-'+page+'.html', '<!doctype html><meta charset="utf-8"><style>*{box-sizing:border-box}body{margin:0;font-family:sans-serif;width:390px}</style>'+markup+
     `<script>let card=document.querySelector('#clean-morning-card,#clean-review-card,#intraday-flash-card');document.body.replaceChildren(card);document.title='size'+card.scrollWidth+'x'+card.scrollHeight</script>`)
 }
 console.log(name,'ok')
}
