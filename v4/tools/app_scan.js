// Scan app JS/JSX for Cyrillic: comments vs string literals vs JSX text.
// usage: NODE_PATH=<dir with acorn, acorn-jsx> node tools/app_scan.js OUT.json FILES...
const fs = require('fs');
const acorn = require('acorn');
const jsx = require('acorn-jsx');
const P = acorn.Parser.extend(jsx());
const CY = /[А-Яа-яЁё]/;
const [out, ...files] = process.argv.slice(2);
const items = [];
function walk(n, f, visit) {
  if (!n || typeof n.type !== 'string') return;
  visit(n);
  for (const k of Object.keys(n)) {
    const v = n[k];
    if (Array.isArray(v)) v.forEach((c) => c && c.type && walk(c, f, visit));
    else if (v && typeof v.type === 'string') walk(v, f, visit);
  }
}
for (const f of files) {
  const src = fs.readFileSync(f, 'utf8');
  const comments = [];
  let ast;
  try {
    ast = P.parse(src, { ecmaVersion: 'latest', sourceType: 'module', locations: true, onComment: comments });
  } catch (e) { console.error('PARSE FAIL', f, e.message); continue; }
  for (const c of comments) if (CY.test(c.value)) items.push({ file: f, kind: 'comment', start: c.start, end: c.end, line: c.loc.start.line, text: src.slice(c.start, c.end), block: c.type === 'Block' });
  walk(ast, f, (n) => {
    if (n.type === 'Literal' && typeof n.value === 'string' && CY.test(n.value)) items.push({ file: f, kind: 'str', start: n.start, end: n.end, line: n.loc.start.line, text: src.slice(n.start, n.end) });
    else if (n.type === 'TemplateElement' && CY.test(n.value.raw)) items.push({ file: f, kind: 'tpl', start: n.start, end: n.end, line: n.loc.start.line, text: n.value.raw });
    else if (n.type === 'JSXText' && CY.test(n.value)) items.push({ file: f, kind: 'jsx', start: n.start, end: n.end, line: n.loc.start.line, text: n.value });
  });
}
fs.writeFileSync(out, JSON.stringify(items, null, 1));
const c = {};
for (const i of items) { c[i.file] = c[i.file] || {}; c[i.file][i.kind] = (c[i.file][i.kind] || 0) + 1; }
console.log(JSON.stringify(c, null, 1));
