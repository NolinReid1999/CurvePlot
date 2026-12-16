"""Shared display dependencies for the four axis controls and renderers."""


def axis_display(config):
    """Return effective line, tick, tick text and title visibility."""
    line = config["visible"] and config.get("line_visible", True)
    ticks = (
        line
        and config.get("ticks_visible", True)
        and max(config["tick_length"], config["minor_length"]) > 0
    )
    return line, ticks, ticks and config["labels"], line and config["title_visible"]


def hide_ticks(config):
    lengths = [config["tick_length"], config["minor_length"]]
    if max(lengths) > 0:
        config["saved_tick_lengths"] = lengths
    config.update(ticks_visible=False, labels=False, tick_length=0, minor_length=0)
