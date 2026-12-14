// Local SSR smoke test. No browser, filesystem output or network.
const {buildSync} = require('esbuild');
const React = require('react');
const {renderToStaticMarkup} = require('react-dom/server');
const assert = require('node:assert/strict');
const out = buildSync({
  entryPoints:['src/pages/periodic/JianweiIssue.tsx'], bundle:true,
  write:false, format:'cjs', platform:'node', packages:'external', loader:{'.css':'text'},
});
const entry = {exports:{}};
new Function('module','require',out.outputFiles[0].text)(entry,require);
const data = {
  period_start:'2026-12-07', as_of:'2026-12-11', quality:{limits:[],expected:5},
  evidence:[], report:{executive_summary:'PRIVATE'}, sim_note:'PRIVATE',
  research:{title:'投资周刊', headline:'广度变化', series:[['12-07',0,5]], scenarios:[['基准','情景推演']],
    companies:[], announcements:[{title:'PRIVATE'}]},
};
for (const edition of ['internal','public','brief']) {
  const html = renderToStaticMarkup(React.createElement(entry.exports.JianweiIssue,{edition,data}));
  assert.match(html,/见微/);
  assert.match(html,/广度变化/);
  assert.equal(html.includes('PRIVATE'), edition==='internal');
  assert.equal(html.includes('情景推演'), edition!=='brief');
  assert.doesNotMatch(html,/NaN|Infinity/);
}
console.log('PASS internal, public, brief');

// Optional local Chrome fixture. Only render the public projection.
if (process.argv[2]) {
  const fs = require('node:fs');
  const issues = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const articles = issues.map(data => {
    assert.equal(data.edition, 'public');
    const markup = renderToStaticMarkup(React.createElement(entry.exports.JianweiIssue,{edition:'public',data}));
    return markup.slice(0,markup.indexOf('</article>')+10).replaceAll('<details>', '<details open>');
  });
  fs.writeFileSync(process.argv[3], `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <style>body{margin:0}article{break-before:page}</style>${articles.join('')}
    <script>
      for (const width of [320,390,430]) {
        const frame = document.createElement('iframe');
        frame.style.cssText='position:absolute;left:-2000px;border:0;width:'+width+'px;height:844px';
        document.body.append(frame);
        const doc = frame.contentDocument;
        doc.body.style.margin='0';
        document.querySelectorAll('style,article').forEach(x=>doc.body.append(x.cloneNode(true)));
        document.body.setAttribute('data-w'+width,doc.body.scrollWidth);
        frame.remove();
      }
      document.body.dataset.width=[innerWidth,document.body.scrollWidth,document.querySelectorAll('article').length].join(',')</script>`);
}
