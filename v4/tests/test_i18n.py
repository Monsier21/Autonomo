"""Message catalog: ru and en have the same ids and the same parameters; T() renders; journal records catalog ids as codes."""
import glob
import os
import string

import pytest

from autonomo import i18n
from autonomo.i18n import T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fields(tpl):
    return {x[1] for x in string.Formatter().parse(tpl) if x[1]}


def test_ru_and_en_catalogs_match():
    ru, en = i18n.catalog("ru"), i18n.catalog("en")
    assert set(ru) == set(en), (sorted(set(ru) ^ set(en))[:10])
    bad = [k for k in ru if _fields(ru[k][0]) != _fields(en[k][0])]
    assert not bad, bad[:10]


def test_every_catalog_template_formats():
    for lang in ("ru", "en"):
        for k, (tpl, _) in i18n.catalog(lang).items():
            tpl.format(**{f: 1 for f in _fields(tpl)})


@pytest.fixture
def lang():
    old = i18n.get_lang()
    yield i18n.set_lang
    i18n.set_lang(old)


def test_t_languages_and_fallback(lang):
    ids = list(i18n.catalog("ru"))
    k = next(i for i in ids if not _fields(i18n.catalog("ru")[i][0]))
    lang("ru")
    assert T(k) == i18n.catalog("ru")[k][0].replace("{{", "{").replace("}}", "}")
    lang("en")
    assert T(k) == i18n.catalog("en")[k][0].replace("{{", "{").replace("}}", "}")
    assert T("no.such.id") == "no.such.id"          # never raises, falls back to the id
    assert T(k).id == k


def test_journal_records_catalog_id(tmp_path):
    import json
    from autonomo.platform.log import Log
    log = Log(str(tmp_path))
    ids = [i for i in i18n.catalog("ru") if not _fields(i18n.catalog("ru")[i][0])]
    log(T(ids[0]))
    day = [f for f in os.listdir(tmp_path / "logs") if f.endswith(".jsonl")][0]
    rec = json.loads((tmp_path / "logs" / day).read_text(encoding="utf-8").splitlines()[-1])
    assert rec["code"] == ids[0] and ids[0] in rec["codes"]
