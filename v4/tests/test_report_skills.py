"""Report line (owner 09.12): skills applied to accounts as emoji with done/total."""
from core.collector import Collector


def _c():
    c = Collector.__new__(Collector)
    c.stats = {}
    return c


def test_skills_line_counts_accounts_once_and_orders():
    c = _c()
    for nick in ("a", "b", "a"):
        c.mark_skill("l2m", nick, "🛒")
    c.mark_skill("l2m", "a", "📩")
    assert c.skills_line("l2m", 9) == "  ·  📩 1/9 | 🛒 2/9"


def test_skills_line_empty_when_nothing_applied():
    assert _c().skills_line("rf", 2) == ""


def test_label_emoji_map():
    E = Collector.SKILL_EMOJI
    assert E["почта"] == "📩" and E["бонусы"] == E["событие"] == "🏆" and E["рынок"] == E["аукцион"] == "⚖️"


def test_offline_groups_per_game_with_marks():
    c = _c()
    t = c._offline_groups(["RF Brinisbar", "L2M Муха"], ["L2M Brinisbar"])
    assert t == "\n\nRF - Brinisbar✅\n\nL2M - Муха✅, Brinisbar❌"
