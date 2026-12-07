// Apply translated comments: usage: node tools/app_comments.js SCAN.json TRANSLATIONS.txt   (lines "idx|english text")
const fs = require('fs');
const [scan, tr] = process.argv.slice(2);
const items = JSON.parse(fs.readFileSync(scan, 'utf8'));
const byFile = {};
let n = 0;
for (const ln of fs.readFileSync(tr, 'utf8').split('\n')) {
  if (!ln.trim()) continue;
  const k = ln.indexOf('|');
  const i = +ln.slice(0, k);
  let en = ln.slice(k + 1);
  const it = items[i];
  if (!it || it.kind !== 'comment') { console.error('bad idx', i); continue; }
  en = en.replace(/^\/\*\s*/, '').replace(/\s*\*\/$/, '');
  const rep = it.block ? '/* ' + en + ' */' : '// ' + en;
  (byFile[it.file] = byFile[it.file] || []).push({ s: it.start, e: it.end, rep });
  n++;
}
for (const [f, list] of Object.entries(byFile)) {
  let src = fs.readFileSync(f, 'utf8');
  list.sort((a, b) => b.s - a.s);
  for (const x of list) src = src.slice(0, x.s) + x.rep + src.slice(x.e);
  fs.writeFileSync(f, src);
}
console.log('applied', n, 'in', Object.keys(byFile).length, 'files');
