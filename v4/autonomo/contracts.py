"""Contracts between the platform and game plugins.

A game plugin describes WHAT to do in one game; the platform decides HOW it is run, journaled, approved and verified.
The platform never imports a concrete game: it only talks to these interfaces.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional


@dataclass
class Account:
    """One game account as configured by the user (never hard-coded in plugins)."""
    game: str
    nick: str
    launcher: str = ""          # launcher plugin id, e.g. "purple"
    profile: str = ""           # launcher profile / slot
    enabled: bool = True
    extra: dict = field(default_factory=dict)


@dataclass
class Verdict:
    """Result of Skill.verify: did the skill reach its goal on screen."""
    ok: bool
    detail: str = ""
    retry: bool = False         # the skill asks the platform to run it once more (policy decides)


@dataclass
class SkillContext:
    """Everything a skill may use. Platform services are passed in; skills do not import them."""
    game: str
    account: Account
    window: Any                 # platform window handle
    platform: Any               # facade: click / read_text / find / wait / journal / approve
    state: dict = field(default_factory=dict)   # per-run scratch shared by skills of one window


class Skill(ABC):
    """One unit of work in a game window: when -> run -> verify."""
    id: str = ""
    title: str = ""

    @abstractmethod
    def when(self, ctx: SkillContext) -> bool:
        """Should the skill run now (red dot, schedule, setting)."""

    @abstractmethod
    def run(self, ctx: SkillContext) -> int:
        """Do the work. Returns how many things were collected/done."""

    @abstractmethod
    def verify(self, ctx: SkillContext) -> Verdict:
        """Check the goal on screen. Mandatory: an unverified skill is a bug."""


class GamePlugin(ABC):
    """A game = a plugin folder. Adding a game must not require platform changes."""
    id: str = ""
    title: str = ""
    launcher: str = ""          # default launcher plugin id
    client_size: tuple = (1280, 720)   # fixed client area the platform sets for every window

    @abstractmethod
    def detect(self, screen: Any, window: Any) -> Optional[str]:
        """Name of the screen state (world, menu, sleep, login...) or None."""

    @abstractmethod
    def wake(self, ctx: SkillContext) -> bool:
        """Bring the window from power-saving to the game world."""

    @abstractmethod
    def sleep(self, ctx: SkillContext) -> bool:
        """Put the window back to power-saving / farming."""

    @abstractmethod
    def skills(self) -> Iterable[Skill]:
        """Skills in run order."""

    def read_currency(self, ctx: SkillContext) -> Optional[int]:
        return None

    # --- transitional runner facade (the agent's current Runner calls these instead of `if game == ...`) ---
    # Read the premium currency of one window and report it to the app. Returns the agent's log line
    # ("... отправлено: N ..." / "... НЕ РАСПОЗНАНО ..."). inline=True: the window has just reached farming.
    diamonds_defer_unseen_inline = False     # "not recognised" during the launch cycle -> retry at the end, quietly
    diamonds_settle_after_inline = True      # after an inline read put the window back to power-saving

    def read_diamonds(self, runner: Any, idx: int, game: str, nick: str, h: Any, inline: bool = False) -> str:
        return ""

    # Sleep / wake: what differs between games when a window is woken up, put back to power-saving and checked.
    wake_swipe = 0.25                  # swipe length (share of window width) that wakes the window
    sleep_is_dark = False              # the sleeping screen is just dark
    sleep_anchors: tuple = ()          # anchors of sleeping screens that are not dark
    sleep_beats_world = False          # a sleep anchor wins over "world" (the sleep hint also matches a world anchor)
    log_settle_state = True            # log the recognised screen before putting the window to sleep
    unknown_state_runs_client = True   # screen not recognised after a read -> drive the window to sleep the usual way

    def on_wake_asleep(self, runner: Any, h: Any) -> None:
        """The window is asleep and about to be woken: look at the sleeping screen first if it tells something."""

    def settle_fast(self, runner: Any, h: Any) -> Optional[bool]:
        """Cheap check right after a read (window in front): result of putting it to sleep, or None - go the usual way."""
        return None

    def settle_by_state(self, runner: Any, h: Any, state: str, what: Any) -> Optional[bool]:
        """Game-specific way to sleep from a recognised screen: result, or None - go the usual way."""
        return None

    # Menu, sections, back to the world.
    not_menu_words: tuple = ()         # words of an open SECTION that also contains two menu words
    close_menu_blind = False           # close the menu by its button without checking that it is open
    exit_direct = False                # leave a section by the exit button straight away (no Esc / popup tries)
    retry_section = None               # section to visit again at the end of the window if its dot stays/appears

    def menu_pos(self, col: Any, h: Any) -> Optional[tuple]:
        """Screen point of the menu button, or None - the common layout table."""
        return None

    def exit_pos(self, col: Any, h: Any) -> Optional[tuple]:
        """Screen point of the section exit button, or None - the common layout table."""
        return None

    def label_on(self, col: Any, label: str) -> Optional[bool]:
        """Is the menu section enabled, or None - by its skill."""
        return None

    def safe_nav(self, key: str) -> bool:
        """Navigation that only looks (spends nothing) - allowed without approval."""
        return False

    def popup(self, col: Any, h: Any, lines: Any, txt: str) -> Optional[bool]:
        """Game-specific popup handled (True) or None."""
        return None

    def crawl_extra(self, col: Any, g: str, h: Any, lines: Any, where: str) -> bool:
        """Something game-specific claimed while crawling a section."""
        return False

    def drop_reason(self, txt: str) -> str:
        """Why the client was dropped (game-specific screens), '' - not dropped."""
        return ""

    def recover_drop(self, col: Any, why: str, nick: str) -> bool:
        """Try to get back into the game after a drop; True - back, run the account again."""
        return False

    def claim_section(self, col: Any, g: str, h: Any, nick: str, label: str) -> Optional[int]:
        """Claim inside an opened menu section the game's way; None - the common crawl."""
        return None

    def after_claim(self, col: Any, label: str) -> None:
        """Something was claimed in this section."""

    # Offline farming: the exact on-screen words of the game's offline flow (never "Yes/Exit/Quit").
    off_open: tuple = ()               # button that opens the offline dialog
    off_go: tuple = ()                 # button in the dialog that starts offline mode
    off_dialog: tuple = ()             # words that tell the offline dialog is open
    off_confirm: tuple = ()            # final confirmation
    off_need: tuple = ()               # steps that must be learned before offline runs unattended
    off_by_cross = False               # the dialog opens by the window's close cross (already open after prepare)
    off_single_button = False          # one button both opens and starts offline (no separate "go")
    off_left_on_screen = False         # time left is shown on the screen itself, not only in the dialog

    def offline_prepare(self, col: Any, h: Any, nick: str, where: str) -> Any:
        """Screen lines to look for the offline button on; None - stop (the reason is logged)."""
        return col.words(self.id, h)

    def read_offline_left(self, col: Any, h: Any, nick: str) -> Optional[int]:
        """Offline time left read in the game window (minutes), None - this game has no such read."""
        return None

    # Which window is whose and in what state.
    short = ""                         # short name for messages
    app_name = ""                      # game name as the companion app writes it
    title_has_nick = True              # the window title carries the character name
    window_map = True                  # windows can be found by the launch map (nick -> window)
    ordered_by_nick = False            # windows go in the configured character order
    windows_appear_late = False        # new windows show up some time after the launcher
    second_window_distinct = False     # the second account's window must differ from the first one's
    cycle_limit_min = 15               # default time limit of one game in the full cycle, minutes
    watch_label = "открываю сам"       # label of "accounts I open myself" in messages
    report_unknown_check = True        # an unrecognised screen on the health check is reported with a shot
    launch_by_profile_slots = False    # missing windows are launched per launcher profile slot
    good_screens: tuple = ()           # anchors: all works (asleep / farming)
    bad_screens: tuple = ()            # anchors: dropped / woke up - needs the usual run
    good_text: tuple = ()              # screen text: all works (checked before the bad text)
    bad_text: tuple = ()
    why: dict = {}                     # screen -> plain explanation for messages

    def nick_from_title(self, title: str) -> Optional[str]:
        """Character name from the window title; None - the title has no name in it."""
        return None

    def state_from_text(self, runner: Any, txt: str) -> Optional[tuple]:
        """("ok"|"bad", what) decided by the screen text before the common tables, or None."""
        return None

    def check_fix(self, runner: Any, h: Any, name: str, state: str, what: Any) -> Optional[tuple]:
        """Health check, game's own fix: ("ready", message) or ("todo", explanation), None - the common way."""
        return None

    def can_launch_missing(self, runner: Any) -> bool:
        """The agent itself launches accounts whose windows are missing."""
        return False

    def launch_missing(self, runner: Any, missing: list, why: str, **kw: Any) -> Any:
        return None

    def before_run_client(self, runner: Any, h: Any) -> None:
        """Before the screen engine drives the window."""

    def after_run_client(self, runner: Any, h: Any) -> None:
        """The screen engine brought the window to farming."""

    def launch(self, runner: Any, want: Any, need: Any = None, names: Any = None) -> bool:
        """Open the game's windows with its launcher."""
        return False

    # Agent level (tray, app commands, schedules).
    offline_hours_default = 8          # offline farming hours when the game did not show the time left
    reads_offline_left = False         # the agent reads the offline time left in the game window
    launch_picks_by_nick = False       # windows picked in the app are launched by character name (not by profile slot)

    def on_registry(self, runner: Any, registry: Any) -> None:
        """Accounts from the app are known: wire game-specific checks (e.g. the launcher's main account is offline)."""

    def launch_picked(self, runner: Any, missing: list) -> Any:
        """Launch windows picked in the app (by character name)."""
        return None

    def offline_left(self, ctx: SkillContext) -> Optional[int]:
        """Offline farming time left, minutes."""
        return None

    def news_sources(self) -> list:
        """Official announcement URLs for the scout service."""
        return []
