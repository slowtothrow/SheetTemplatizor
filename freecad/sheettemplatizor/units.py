# SPDX-License-Identifier: MIT
"""Unit preferences, conversions, grid/snap presets, and safe length parsing."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import List, Tuple


@dataclass
class UnitPreferences:
    system: str = "Metric"
    metric_unit: str = "mm"
    imperial_mode: str = "decimal"
    decimals: int = 2
    denominator: int = 16


def unit_suffix(preferences: UnitPreferences) -> str:
    if preferences.system == "Metric":
        return f" {preferences.metric_unit}"
    return '"'


def mm_per_display_unit(preferences: UnitPreferences) -> float:
    if preferences.system == "Metric":
        return 10.0 if preferences.metric_unit == "cm" else 1.0
    return 25.4


def mm_to_display(value_mm: float, preferences: UnitPreferences) -> float:
    return value_mm / mm_per_display_unit(preferences)


def display_to_mm(value: float, preferences: UnitPreferences) -> float:
    return value * mm_per_display_unit(preferences)


def grid_presets(preferences: UnitPreferences) -> List[Tuple[str, float]]:
    """Return unit-native (label, step_mm) grid & snap options."""
    if preferences.system == "Metric":
        if preferences.metric_unit == "cm":
            return [
                ("0.1 cm", 1.0),
                ("0.25 cm", 2.5),
                ("0.5 cm", 5.0),
                ("1 cm", 10.0),
                ("2.5 cm", 25.0),
                ("5 cm", 50.0),
            ]
        return [
            ("0.5 mm", 0.5),
            ("1 mm", 1.0),
            ("2 mm", 2.0),
            ("5 mm", 5.0),
            ("10 mm", 10.0),
            ("25 mm", 25.0),
        ]
    if preferences.imperial_mode == "fractional":
        return [
            ('1/16"', 25.4 / 16.0),
            ('1/8"', 25.4 / 8.0),
            ('1/4"', 25.4 / 4.0),
            ('1/2"', 25.4 / 2.0),
            ('1"', 25.4),
        ]
    return [
        ('0.0625"', 25.4 * 0.0625),
        ('0.125"', 25.4 * 0.125),
        ('0.25"', 25.4 * 0.25),
        ('0.5"', 25.4 * 0.5),
        ('1.0"', 25.4),
    ]


def default_grid_index(preferences: UnitPreferences) -> int:
    if preferences.system == "Metric":
        return 3 if preferences.metric_unit == "mm" else 2  # 5 mm / 0.5 cm
    return 2  # 1/4" or 0.25"


def nudge_steps_mm(preferences: UnitPreferences) -> Tuple[float, float]:
    """Return (normal_step_mm, fine_step_mm) for keyboard nudging when snap is off."""
    if preferences.system == "Metric":
        return (1.0, 0.1)
    if preferences.imperial_mode == "fractional":
        return (25.4 / 16.0, 25.4 / 64.0)
    return (25.4 * 0.1, 25.4 * 0.01)


def parse_length(value: str, preferences: UnitPreferences) -> float:
    """Return millimetres, accepting metric suffixes, decimal, and fractional imperial notation."""
    raw = value.strip().lower()
    if not raw:
        raise ValueError("A length is required.")

    explicit_unit = None
    if raw.endswith("mm"):
        explicit_unit = "mm"
        text = raw[:-2].strip()
    elif raw.endswith("cm"):
        explicit_unit = "cm"
        text = raw[:-2].strip()
    elif raw.endswith("in"):
        explicit_unit = "in"
        text = raw[:-2].strip()
    elif raw.endswith('"'):
        explicit_unit = "in"
        text = raw[:-1].strip()
    else:
        text = raw.replace('"', "").replace("in", "").strip()

    if not text:
        raise ValueError("A length is required.")

    if explicit_unit == "mm":
        return float(text)
    if explicit_unit == "cm":
        return float(text) * 10.0

    if explicit_unit == "in" or preferences.system != "Metric":
        sign = 1.0
        if text.startswith("-"):
            sign = -1.0
            text = text[1:].strip()
        elif text.startswith("+"):
            text = text[1:].strip()
        parts = text.replace("-", " ").split()
        if not parts:
            raise ValueError("A length is required.")
        try:
            number = sum(float(Fraction(part)) for part in parts)
        except (ValueError, ZeroDivisionError) as error:
            raise ValueError("Enter an imperial length such as 1 1/2 or 0.375.") from error
        return sign * number * 25.4

    number = float(text)
    return number * (10.0 if preferences.metric_unit == "cm" else 1.0)


def format_length(value_mm: float, preferences: UnitPreferences, fine: bool = False) -> str:
    """Format a millimetre length in the active unit preferences.

    When fine=True (used for line thickness and small text heights), extra precision is
    preserved so thin CAD widths never round down to zero in cm or imperial modes.
    """
    if preferences.system == "Metric":
        if preferences.metric_unit == "cm":
            value = value_mm / 10.0
            decimals = max(preferences.decimals, 3) if fine else preferences.decimals
            return f"{value:.{decimals}f} cm"
        decimals = max(preferences.decimals, 2) if fine else preferences.decimals
        return f"{value_mm:.{decimals}f} mm"

    value = value_mm / 25.4
    if fine:
        if preferences.imperial_mode == "fractional" and abs(value) >= 1.0 / 64.0:
            return _format_fractional_inches(value, max(preferences.denominator, 64))
        decimals = max(preferences.decimals + 1, 3)
        return f'{value:.{decimals}f}"'

    if preferences.imperial_mode == "fractional":
        return _format_fractional_inches(value, preferences.denominator)
    return f'{value:.{preferences.decimals}f}"'


def _format_fractional_inches(value_in: float, denominator: int) -> str:
    sign = "-" if value_in < 0 else ""
    mag = abs(value_in)
    denom = max(int(denominator), 1)
    ticks = int(round(mag * denom))
    whole, rem = divmod(ticks, denom)
    if rem == 0:
        if whole == 0:
            return '0"'
        return f'{sign}{whole}"'
    fraction = Fraction(rem, denom)
    if whole:
        return f'{sign}{whole} {fraction.numerator}/{fraction.denominator}"'
    return f'{sign}{fraction.numerator}/{fraction.denominator}"'
