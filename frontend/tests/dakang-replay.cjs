// Read-only replay. Compare the original full canvas and V2 for the same dated inputs.
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const {buildSync}=require('esbuild'), assert=require('node:assert/strict');
const fs=require('fs');
function load(entry,legacy=false){
 const mod={exports:{}};
 const code=buildSync({entryPoints:[entry],bundle:true,write:false,format:'cjs',platform:'node',packages:'external',loader:{'.css':'empty'}}).outputFiles[0].text;
 // Render the internal research branch without changing app defaults.
 const rendered=legacy?code.replace(/(function Dakang\(props\) \{)/,'$1 return props.children;'):code;
 new Function('module','require',rendered)(mod,require);
 return mod.exports;
}
const path='src/pages/review/ReviewClientCard.tsx';
const before=load(path,true).ReviewClientCard,after=load(path).ReviewClientCard;
const {compose,shortCopy,marketFacts}=load('src/components/dakangDraft.ts');
assert.deepEqual(marketFacts('morning',{breadth:{up:3000}}),[]);
assert.equal(shortCopy({view:'缩量企稳。反转尚未确认。',reason:'',watch:''}),'缩量企稳。反转尚未确认。');
const sample=compose('intraday','回落','谨慎。','成交缩量。',['一','二','三']);
assert.equal(sample.watch,'一\n二');
const reports=JSON.parse(fs.readFileSync(0,'utf8'));
for(const {data,legacy} of reports){
 const props={data,cardTitle:'盘后复盘',authorTag:'dakang'};
 function size(component,isOld){
   const html=renderToStaticMarkup(React.createElement(component,props));
   const block=html.split('id="clean-review-card"')[1];
   assert(block);
   if(!isOld) assert(block.includes('</article>'));
   const content=block.split(isOld?'<!--end-->':'</article>')[0];
   // Find closing tag of original root.
   let depth=1,stop=content.length;
   if(isOld) for(const m of content.matchAll(/<\/?div\b[^>]*>/g)){
     depth+=m[0].startsWith('</')?-1:1;
     if(!depth){stop=m.index;break;}
   }
   return content.slice(content.indexOf('>')+1,stop).replace(/<[^>]+>|\s/g,'').length;
 }
 const old=size(before,true),current=size(after,false);
 console.log(JSON.stringify({date:data.date,legacy,old,current,reduction:Math.round((1-current/old)*100)}));
}
