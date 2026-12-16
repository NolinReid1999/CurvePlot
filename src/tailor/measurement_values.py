"""Physical-coordinate calculations used by the measurement inspector."""

import math
import re

from tailor.fit_presets import get_preset


LEVELS = (3, 1, 2, 6, 10)


def fit_kind(record):
    key = record.get("settings", {}).get("preset")
    if key == "linear":
        return "slope"
    try:
        if key and get_preset(key).peak:
            return "peak"
    except ValueError:
        pass
    return None


def db_axis(unit, title):
    return bool(re.search(r"(?<![A-Za-z])dB(?:m|W|µV|uV)?(?![A-Za-z])",
                          f"{unit} {title}", re.IGNORECASE))


def peak_widths(record, level, in_db):
    """Analytic crossings for Curve's native Gaussian and Lorentzian peaks."""
    key = record["settings"]["preset"]
    features = record["features"]
    baseline = record["parameters"].get("offset", {}).get("value", 0)
    results = []
    for name, width in features.items():
        if not name.endswith("fwhm"):
            continue
        prefix = name.removesuffix("fwhm")
        height = features[prefix + "height"]
        center = features[prefix + "center"]
        if not all(math.isfinite(v) for v in (width, height, center, baseline)) or width <= 0 or not height:
            continue
        ratio = (height - level) / height if in_db else .5 if level == 3 else 10 ** (-level / 10)
        if not 0 < ratio < 1:
            continue
        scale = math.sqrt(1 / ratio - 1) if "lorentzian" in key else math.sqrt(-math.log2(ratio))
        number = int(prefix[1:-1]) if prefix else 1
        results.append((number, center, width * scale, baseline + height * ratio))
    return sorted(results)


def number(value):
    return f"{value:.7g}"
