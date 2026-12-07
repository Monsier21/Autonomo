"""Event codes for the journal.

Every journal record carries `codes` (a list, the first one is also `code`) and parsed parameters (secs, n, title, att...).
Analysts (metrics, LogReader, step log) work with the codes, never with message wording - so message text can be
translated or reworded without breaking them. One table below is the only place that knows how a message maps to a code.
Records written before this module existed have no codes: `codes_of` classifies them from the text on the fly.
Stage 4 (message catalog) replaces the patterns by catalog ids; the codes stay the same."""
import re

# (code, pattern). One message may get several codes (e.g. an AI Operator line that also says "learned").
RULES = [
    ("guess.blind", r"вслепую"),
    ("guess.retry", r"попытка [2-9] из|с \d-й попытки|повторю|вторая попытка|ещё раз"),
    ("guess.unknown_screen", r"экран не узнан"),
    ("guess.ai", r"^ИИ Оператор:"),
    ("guess.by_text", r"по тексту\)"),
    ("client.fail", r"ПРОВАЛ"),
    ("client.failed", r"^(?P<title>.+?) клиент (?P<client_no>\d+): ПРОВАЛ"),
    ("client.ready", r"^(?P<title>.+?) клиент (?P<client_no>\d+): ГОТОВО за (?P<secs>\d+) с"),
    ("client.attempt", r"^--- (?P<title>.+?): попытка (?P<att>\d+) из"),
    ("client.dead", r"^(?P<title>.+?) клиент (?P<client_no>\d+): экран '(?P<screen>l2m_dead|v_dead)'"),
    ("learn.new", r"предложил новую картинку|связь исправлена|выучил|выучен|запомнил"),
    ("learn.reused", r"как вы ответили в прошлый раз|из памяти|по прошлому опыту"),
    ("human.asked", r"жду вашего ответа|спрашиваю вас"),
    ("human.manual", r"вручную|сами\b|зайдите"),
    ("run.stopped", r"прогон остановлен"),
    ("run.cycle_end", r"ПОЛНЫЙ ЦИКЛ( v3)? закончен"),
    ("collector.start", r"СБОРЩИК НАГРАД начат"),
    ("collector.end", r"СБОРЩИК НАГРАД закончен"),
    ("diamonds.start", r"^алмазы: (читаю|\d+ прочитаны во время цикла)"),
    ("diamonds.done", r"^алмазы: отправлено \d+ из"),
    ("diamonds.result", r"алмазы.*(отправлено|НЕ РАСПОЗНАНО)"),
    ("alch.spin", r"золотая цель выпала за (?P<secs>\d+) с"),
    ("alch.cycles", r"алхимий: (?P<n>\d+)"),
    ("alch.no_items", r"для алхимии не хватает предметов"),
    ("shop.skipped", r"магазин уже обработан"),
    ("film.summary", r"плёнка: прогон"),
    ("scout.maintenance", r"техработ"),
    ("src.tester", r"Тестировщик"),
    ("src.scout", r"Разведчик"),
    ("src.deploy", r"деплой"),
    ("verify.outcome", r"^проверка итога"),
]
_COMPILED = [(c, re.compile(p)) for c, p in RULES]


def classify(msg):
    """Message text -> ([codes], {params}). Params come from the named groups of the first rule that has them."""
    codes, params = [], {}
    for code, rx in _COMPILED:
        m = rx.search(msg or "")
        if m:
            codes.append(code)
            for k, v in m.groupdict().items():
                if v is not None and k not in params:
                    params[k] = int(v) if v.isdigit() else v
    return codes, params


def codes_of(e):
    """Codes of a journal record: the written ones, or (old records) classified from the text."""
    c = e.get("codes")
    return c if c is not None else classify(str(e.get("msg", "")))[0]


def param(e, name, default=None):
    """A parsed parameter of a record (written or, for old records, parsed from the text)."""
    if name in e:
        return e[name]
    return classify(str(e.get("msg", "")))[1].get(name, default)


def has(e, code):
    return code in codes_of(e)
