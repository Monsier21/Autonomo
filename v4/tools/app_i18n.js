// Frontend UI string migration to tr(id, params).
//   NODE_PATH=<acorn dir> node tools/app_i18n.js extract OUT.json FILES...
//   node tools/app_i18n.js show OUT.json A B
//   node tools/app_i18n.js put OUT.json LINES.txt CATALOG_DIR
// put lines:  N|English text          (auto id; template params keep the names `show` prints)
//             N|=                     (keep as is: data, comparison, key...)
//             N|!|js expression       (replace the node, or its whole `+` chain, by an expression)
//             +|id|RU|EN              (catalog-only entry, for pieces used inside `!` expressions)
const fs = require('fs');
const path = require('path');
const CY = /[А-Яа-яЁё]/;
const cmd = process.argv[2];

function parents(ast) {
  const out = new Map();
  (function w(n, p) {
    if (!n || typeof n.type !== 'string') return;
    out.set(n, p);
    for (const k of Object.keys(n)) {
      const v = n[k];
      if (Array.isArray(v)) v.forEach((c) => c && c.type && w(c, n));
      else if (v && typeof v.type === 'string') w(v, n);
    }
  })(ast, null);
  return out;
}
const FN = new Set(['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression']);

function extract() {
  const acorn = require('acorn');
  const P = acorn.Parser.extend(require('acorn-jsx')());
  const [out, ...files] = process.argv.slice(3);
  const items = [];
  for (const f of files) {
    const src = fs.readFileSync(f, 'utf8');
    const ast = P.parse(src, { ecmaVersion: 'latest', sourceType: 'module', locations: true });
    const par = parents(ast);
    const tags = (n) => {
      const t = [];
      let p = par.get(n);
      if (p && p.type === 'JSXAttribute') t.push('attr:' + (p.name.name || ''));
      if (p && p.type === 'Property' && p.key === n) t.push('KEY');
      if (p && p.type === 'MemberExpression' && p.property === n) t.push('KEY');
      if (p && p.type === 'BinaryExpression' && /^[!=]=/.test(p.operator)) t.push('CMP');
      if (p && p.type === 'SwitchCase') t.push('CMP');
      if (p && p.type === 'CallExpression' && p.callee.type === 'MemberExpression' && /^(includes|indexOf|startsWith|endsWith|test|match|replace|split)$/.test(p.callee.property.name || '')) t.push('CMP');
      let a = par.get(n), inFn = false;
      while (a) { if (FN.has(a.type)) { inFn = true; break; } a = par.get(a); }
      if (!inFn) t.push('MODULE');
      a = par.get(n);
      while (a) { if (a.type === 'CallExpression' && a.callee.type === 'MemberExpression' && a.callee.object.name === 'console') { t.push('CONSOLE'); break; } a = par.get(a); }
      return t;
    };
    const chain = (n) => {
      let top = null, p = par.get(n);
      while (p && p.type === 'BinaryExpression' && p.operator === '+') { top = p; p = par.get(p); }
      return top ? { start: top.start, end: top.end, src: src.slice(top.start, top.end) } : null;
    };
    const base = path.basename(f).replace(/\.(jsx?|js)$/, '');
    const visit = (n) => {
      if (!n || typeof n.type !== 'string') return;
      if (n.type === 'TemplateLiteral') {
        if (n.quasis.some((q) => CY.test(q.value.cooked || ''))) {
          const names = [], used = new Set();
          n.expressions.forEach((e, i) => {
            let nm = e.type === 'Identifier' ? e.name : e.type === 'MemberExpression' && !e.computed ? e.property.name : 'p' + i;
            while (used.has(nm)) nm += i;
            used.add(nm); names.push(nm);
          });
          let ru = '';
          n.quasis.forEach((q, i) => { ru += q.value.cooked; if (i < names.length) ru += '{' + names[i] + '}'; });
          items.push({ file: f, base, kind: 'tpl', start: n.start, end: n.end, line: n.loc.start.line, ru, params: names.map((nm, i) => [nm, src.slice(n.expressions[i].start, n.expressions[i].end), n.expressions[i].start, n.expressions[i].end]), tags: tags(n), chain: chain(n) });
        }
        n.expressions.forEach(visit);
        return;
      }
      if (n.type === 'Literal' && typeof n.value === 'string' && CY.test(n.value)) {
        items.push({ file: f, base, kind: 'str', start: n.start, end: n.end, line: n.loc.start.line, ru: n.value, tags: tags(n), chain: chain(n) });
        return;
      }
      if (n.type === 'JSXText' && CY.test(n.value)) {
        const raw = src.slice(n.start, n.end);
        const lead = raw.length - raw.trimStart().length, trail = raw.length - raw.trimEnd().length;
        items.push({ file: f, base, kind: 'jsx', start: n.start + lead, end: n.end - trail, line: n.loc.start.line, ru: n.value.replace(/\s+/g, ' ').trim(), tags: raw.includes('&') ? ['ENTITY'] : [] });
        return;
      }
      for (const k of Object.keys(n)) {
        const v = n[k];
        if (Array.isArray(v)) v.forEach((c) => c && c.type && visit(c));
        else if (v && typeof v.type === 'string') visit(v);
      }
    };
    visit(ast);
  }
  items.forEach((it, i) => { it.i = i; });
  fs.writeFileSync(out, JSON.stringify(items, null, 1));
  console.log(items.length, 'items;', items.filter((x) => x.tags.includes('MODULE')).length, 'module-level');
}

function show() {
  const items = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const [a, b] = [+process.argv[4], +process.argv[5]];
  for (const it of items.slice(a, b)) {
    const tg = it.tags.length ? ' [' + it.tags.join(',') + ']' : '';
    const ch = it.chain ? ' CHAIN{' + it.chain.src.replace(/\s+/g, ' ').slice(0, 160) + '}' : '';
    console.log(`${it.i}|${it.kind}${tg}|${it.base}:${it.line}|${it.ru.slice(0, 200)}${it.params ? '  <' + it.params.map((p) => p[0]).join(',') + '>' : ''}${ch}`);
  }
}

function slug(en) {
  const w = en.toLowerCase().replace(/\{\w+\}/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim().split(' ').filter(Boolean).slice(0, 5);
  return (w.join('_') || 'text').slice(0, 40);
}

function put() {
  const items = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const lines = fs.readFileSync(process.argv[4], 'utf8').split('\n').filter((l) => l.trim());
  const dir = process.argv[5];
  const ruP = path.join(dir, 'ru.json'), enP = path.join(dir, 'en.json');
  const ru = JSON.parse(fs.readFileSync(ruP, 'utf8')), en = JSON.parse(fs.readFileSync(enP, 'utf8'));
  const edits = {}; // file -> [{start,end,rep}]
  const addCat = (id, r, e) => { ru[id] = r; en[id] = e; };
  const mkId = (base, enText, ruText) => {
    let id = base + '.' + slug(enText), n = 2;
    while (ru[id] !== undefined && (ru[id] !== ruText || en[id] !== enText)) id = base + '.' + slug(enText) + '_' + n++;
    return id;
  };
  for (const ln of lines) {
    const parts = ln.split('|');
    if (parts[0] === '+') { addCat(parts[1], parts[2].replace(/⏎/g, '\n'), parts[3].replace(/⏎/g, '\n')); continue; }
    const it = items[+parts[0]];
    if (!it) { console.error('bad idx', parts[0]); continue; }
    let rep, s = it.start, e = it.end;
    if (parts[1] === '=') continue;
    if (parts[1] === '!') {
      rep = ln.split('|').slice(2).join('|');
      if (it.chain) { s = it.chain.start; e = it.chain.end; }
      else if (it.kind === 'jsx') rep = '{' + rep + '}';
    } else {
      const enText = parts.slice(1).join('|').replace(/⏎/g, '\n');
      const id = mkId(it.base, enText, it.ru);
      addCat(id, it.ru, enText);
      const call = it.params && it.params.length ? `tr(${JSON.stringify(id)}, { ${it.params.map((p) => p[0] === p[1] ? p[0] : `${p[0]}: ${p[1]}`).join(', ')} })` : `tr(${JSON.stringify(id)})`;
      const attr = it.tags.some((t) => t.startsWith('attr:')) && it.kind === 'str';
      rep = it.kind === 'jsx' || attr ? '{' + call + '}' : call;
      var tpl = it.params && it.params.length ? { id, params: it.params, wrap: it.kind === 'jsx' || attr } : null;
    }
    (edits[it.file] = edits[it.file] || []).push({ s, e, rep, tpl: parts[1] === '!' ? null : tpl });
    var tpl = null;
  }
  for (const [f, list] of Object.entries(edits)) {
    let src = fs.readFileSync(f, 'utf8');
    list.sort((a, b) => a.s - b.s || b.e - a.e);
    // edits nested inside another edit: a `!` edit swallows them; a template edit applies them inside its params
    const apply = (lo, hi, group) => { // apply edits of group (all inside [lo,hi]) to src[lo..hi]
      let out = '', pos = lo;
      for (const x of group) {
        if (x.s < pos) continue; // swallowed
        const kids = list.filter((y) => y !== x && y.s >= x.s && y.e <= x.e && !(y.s === x.s && y.e === x.e));
        out += src.slice(pos, x.s);
        if (x.tpl) {
          const ps = x.tpl.params.map((p) => {
            const inner = kids.filter((y) => y.s >= p[2] && y.e <= p[3]);
            const text = inner.length ? apply(p[2], p[3], inner) : p[1];
            return p[0] === text ? p[0] : `${p[0]}: ${text}`;
          });
          const call = `tr(${JSON.stringify(x.tpl.id)}, { ${ps.join(', ')} })`;
          out += x.tpl.wrap ? '{' + call + '}' : call;
        } else out += x.rep;
        pos = x.e;
      }
      return out + src.slice(pos, hi);
    };
    const top = list.filter((x) => !list.some((y) => y !== x && y.s <= x.s && y.e >= x.e && !(y.s === x.s && y.e === x.e && list.indexOf(y) > list.indexOf(x))));
    src = apply(0, src.length, top);
    if (!/from '(\.\.?\/)+i18n'/.test(src)) {
      const rel = path.relative(path.dirname(f), path.join('frontend/src', 'i18n')).replace(/\\/g, '/');
      const imp = `import { tr } from '${rel.startsWith('.') ? rel : './' + rel}';\n`;
      const m = [...src.matchAll(/^import .*;\s*$/gm)].pop();
      src = m ? src.slice(0, m.index + m[0].length) + '\n' + imp.trimEnd() + src.slice(m.index + m[0].length) : imp + src;
    } else if (!/\btr\b[^;]*from '(\.\.?\/)+i18n'/.test(src)) {
      console.error('WARN: i18n import without tr in', f);
    }
    fs.writeFileSync(f, src);
  }
  const sorted = (o) => Object.fromEntries(Object.keys(o).sort().map((k) => [k, o[k]]));
  fs.writeFileSync(ruP, JSON.stringify(sorted(ru), null, 2) + '\n');
  fs.writeFileSync(enP, JSON.stringify(sorted(en), null, 2) + '\n');
  console.log('applied', lines.length, 'lines in', Object.keys(edits).length, 'files');
}
// Backend: replace Russian literals by English in place; register `srv.<key>` catalog entries (ru original -> en)
// so the frontend can show server messages in the user's language (see srv() in frontend/src/i18n.js).
function skey(t) { return 'srv.' + String(t).toLowerCase().replace(/\d+/g, 'n').replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 90); }
function be() {
  const items = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const lines = fs.readFileSync(process.argv[4], 'utf8').split('\n').filter((l) => l.trim());
  const dir = process.argv[5];
  const ruP = path.join(dir, 'ru.json'), enP = path.join(dir, 'en.json');
  const ru = JSON.parse(fs.readFileSync(ruP, 'utf8')), en = JSON.parse(fs.readFileSync(enP, 'utf8'));
  const edits = {};
  for (const ln of lines) {
    const k = ln.indexOf('|');
    const it = items[+ln.slice(0, k)];
    const text = ln.slice(k + 1);
    if (!it || text === '=') continue;
    let rep;
    if (it.kind === 'str') {
      const q = fs.readFileSync(it.file, 'utf8')[it.start];
      rep = q + text.replace(/\\/g, '\\\\').split(q).join('\\' + q) + q;
      if (!it.tags.includes('CONSOLE') && !it.tags.includes('MODULE')) {
        const key = skey(text);
        if (ru[key] !== undefined && ru[key] !== it.ru) console.error('CONFLICT', key, ru[key], '/', it.ru);
        ru[key] = it.ru; en[key] = text;
      }
    } else if (it.kind === 'tpl') {
      const src = Object.fromEntries(it.params.map((p) => [p[0], p[1]]));
      rep = '`' + text.replace(/`/g, '\\`').replace(/\{(\w+)\}/g, (m, n) => '${' + (src[n] || n) + '}') + '`';
    } else continue;
    (edits[it.file] = edits[it.file] || []).push({ s: it.start, e: it.end, rep });
  }
  for (const [f, list] of Object.entries(edits)) {
    let src = fs.readFileSync(f, 'utf8');
    list.sort((a, b) => b.s - a.s);
    for (const x of list) src = src.slice(0, x.s) + x.rep + src.slice(x.e);
    fs.writeFileSync(f, src);
  }
  const sorted = (o) => Object.fromEntries(Object.keys(o).sort().map((k) => [k, o[k]]));
  fs.writeFileSync(ruP, JSON.stringify(sorted(ru), null, 2) + '\n');
  fs.writeFileSync(enP, JSON.stringify(sorted(en), null, 2) + '\n');
  console.log('applied', lines.length);
}
({ extract, show, put, be })[cmd]();
