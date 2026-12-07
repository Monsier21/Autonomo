// Tiny UI i18n: flat id -> text catalogs (locales/ru.json, locales/en.json), {name} placeholders.
// tr(id, params) never throws: missing id falls back to the other language, then to the id itself.
import ru from './locales/ru.json';
import en from './locales/en.json';

const CATS = { ru, en };
const KEY = 'gt_lang';

function detect() {
  try {
    const s = localStorage.getItem(KEY);
    if (s === 'ru' || s === 'en') return s;
  } catch { /* storage unavailable */ }
  const n = (typeof navigator !== 'undefined' && navigator.language ? navigator.language : 'en').toLowerCase();
  return n.startsWith('ru') || n.startsWith('uk') ? 'ru' : 'en';
}

let lang = detect();
if (typeof document !== 'undefined') document.documentElement.lang = lang;

export const getLang = () => lang;

// Switching reloads the page: module-level labels and all views are rebuilt in the new language.
export function setLang(l) {
  if (l !== 'ru' && l !== 'en') return;
  try { localStorage.setItem(KEY, l); } catch { /* ignore */ }
  if (typeof window !== 'undefined') window.location.reload();
}

export function tr(id, params) {
  let s = CATS[lang][id] ?? CATS.en[id] ?? CATS.ru[id] ?? id;
  if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? params[k] : m));
  return s;
}

// Locale for Intl / toLocale*String calls
export const locale = () => (lang === 'ru' ? 'ru-RU' : 'en-GB');

// Server-supplied texts (API errors, stored run summaries): the backend speaks English; known messages
// have catalog entries `srv.<key>` (key = lowercase, digits -> n, non-alphanumerics -> _), others pass through.
const skey = (t) => 'srv.' + String(t).toLowerCase().replace(/\d+/g, 'n').replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 90);
export function srv(text) {
  if (typeof text !== 'string' || !text) return text;
  return CATS[lang][skey(text)] ?? text;
}
