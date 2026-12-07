"""Pacing constants (pauses, hover, waits). Overridden by config.ini [speed] without code changes."""


# ---------- pace: all "magic numbers" about speed are here; config.ini [speed] overrides ----------
TUNING = {
    "fresh_sec": 1.5,         # how many seconds after a press the frame counts as "fresh" (do not wait for calm a second time)
    "nap_factor": 0.6,        # pauses RIGHT after a verified press are shortened to this fraction
    "nap_min": 0.4,           # ...but not shorter than, s
    "hover_pre": 0.1,         # mouse hover in game windows: before moving to the button, s
    "hover_post": 0.15,       # and after, s (launchers: 0.25 + 0.45 - unchanged)
    "settle_timeout": 2.5,    # wait for the bag list to settle no longer than, s
    "empty_recheck": 0.8,     # re-check of "empty" in the bag, s
    "packs_ttl_h": 4.0,       # the "cards/souls opened" mark lives no longer than, h (new ones drop from mobs during farming)
}


def configure(cfg):
    """Read [speed] from config.ini (cfg - a ConfigParser). A bad value leaves the default."""
    try:
        if cfg is None or not cfg.has_section("speed"):
            return
        for k, v in cfg.items("speed"):
            if k in TUNING:
                try:
                    TUNING[k] = float(v)
                except ValueError:
                    pass
    except Exception:
        pass
