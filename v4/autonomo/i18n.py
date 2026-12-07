"""Message catalog: `T("id", name=value, ...)` -> text in the configured language (config.ini [ui] lang, default "ru").

Catalogs are yaml files `locales/<lang>.yaml`: the platform's in autonomo/locales/, every plugin's in plugins/**/locales/.
An entry is a template (str.format with named parameters) or {t: template, codes: [event codes]}. `codes` are read from the
Russian file (they do not depend on the language). A missing entry in the chosen language falls back to ru, then to the id.
`T` returns a `Msg` (a str subclass that remembers its id), so the journal records `code = id` for it, and
parameters named in `PARAM_KEYS` go into the record (analysts read them, see autonomo/platform/events.py)."""
import glob
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LANG = "ru"
PARAM_KEYS = ("secs", "n", "att", "title", "client_no", "screen")
_lang = (os.environ.get("AUTONOMO_LANG") or DEFAULT_LANG).strip().lower()  # tests run the whole suite under en
_cat = {}          # lang -> {id: (template, codes)}
_loaded = False


class Msg(str):
    """Text of a catalog message that remembers where it came from."""
    id = ""
    codes = ()
    params = {}

    def __new__(cls, text, id="", codes=(), params=None):
        o = str.__new__(cls, text)
        o.id, o.codes, o.params = id, tuple(codes), params or {}
        return o


def _files(lang):
    pats = [os.path.join(_ROOT, "autonomo", "locales", lang + ".yaml"),
            os.path.join(_ROOT, "plugins", "**", "locales", lang + ".yaml")]
    out = []
    for p in pats:
        out += sorted(glob.glob(p, recursive=True))
    return out


def _load(lang):
    import yaml
    d = {}
    for f in _files(lang):
        with open(f, encoding="utf-8") as fh:
            for k, v in (yaml.safe_load(fh) or {}).items():
                if isinstance(v, dict):
                    d[k] = (str(v.get("t", "")), tuple(v.get("codes") or ()))
                else:
                    d[k] = (str(v), ())
    return d


def reload():
    global _loaded
    _cat.clear()
    _loaded = False


def catalog(lang):
    if lang not in _cat:
        _cat[lang] = _load(lang)
    return _cat[lang]


def set_lang(lang):
    global _lang
    _lang = (lang or DEFAULT_LANG).strip().lower()


def get_lang():
    return _lang


def T(id, **kw):
    """The message `id` in the current language, formatted with kw. Never raises."""
    ru = catalog(DEFAULT_LANG).get(id)
    ent = catalog(_lang).get(id) if _lang != DEFAULT_LANG else ru
    tpl = (ent or ru or (id, ()))[0] or (ru[0] if ru else id)
    codes = (ru[1] if ru else ()) or (ent[1] if ent else ())
    try:
        text = tpl.format(**kw)
    except (KeyError, IndexError, ValueError, AttributeError):
        text = tpl + (" " + repr(kw) if kw else "")
    return Msg(text, id, codes, {k: v for k, v in kw.items() if k in PARAM_KEYS})
