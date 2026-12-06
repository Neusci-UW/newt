"""Numbers typed with units: "500 mV", "0.2 s", "1.5 kHz", "5 SD".

A field has a base unit; any SI prefix of it (and of any other unit it accepts)
is converted to it. No Qt here, so the analysis code can use it too.
"""
from __future__ import annotations

import re

# SI prefixes a typed unit may carry ("u" for people without a µ key).
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}
_QUANTITY = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(\S*)\s*$", re.IGNORECASE)


def _split_unit(u: str) -> tuple[float, str]:
    """'mV' -> (0.001, 'v'); 'V' -> (1, 'v'). Bases compare without case."""
    if len(u) > 1 and u[0] in _PREFIX:
        return _PREFIX[u[0]], u[1:].lower()
    return 1.0, u.lower()


def unit_factor(typed: str, target: str) -> float | None:
    """How many `target` one `typed` is, if they're the same kind of unit with
    different SI prefixes: unit_factor('s', 'ms') == 1000. None if they differ."""
    if typed == target:
        return 1.0
    (pt, bt), (pg, bg) = _split_unit(typed), _split_unit(target)
    return pt / pg if bt == bg else None


def _tidy_unit(typed: str, family: str) -> str:
    """How to show a typed unit: its prefix (u -> µ) and the family's spelling of the
    base, so 'S' shows as 's', 'us' as 'µs' and 'mv' as 'mV'."""
    base = family[1:] if len(family) > 1 and family[0] in _PREFIX else family
    prefix = typed[0] if len(typed) > 1 and typed[0] in _PREFIX else ""
    return {"u": "µ", "μ": "µ"}.get(prefix, prefix) + base


def _converter(families):
    """convert(unit) -> factor to the base unit, for `families`: [(unit, how many base
    units one of it is)]. Any SI prefix of a family's unit is accepted, and a prefix alone
    is one of the field's own unit: "10k" in an Ω field is 10 kΩ, "1u" in an F field 1 µF."""
    def convert(typed):
        for fam, k in families:
            f = unit_factor(typed, fam)
            if f is not None:
                return f * k
        if typed in _PREFIX:
            for fam, k in families:
                base = fam[1:] if len(fam) > 1 and fam[0] in _PREFIX else fam
                f = unit_factor(typed + base, fam)
                if f is not None:
                    return f * k
        return None
    return convert


def _same_kind(unit: str):
    """For a field in `unit`: accept that unit with any SI prefix (ms, s, µs; Hz, kHz)."""
    return _converter([(unit, 1.0)])


# Ohm and Ohms written Ω (with any prefix: kOhm is kΩ), and Greek letters spelled out (tau, Delta,
# sigma) written as letters, wherever they're typed. A capital name gives the capital letter where it
# doesn't look like a Latin one (Delta Δ, Sigma Σ, Omega Ω); the rest give the small letter (Tau τ,
# Alpha α), as a capital starting a sentence.
_OHM = r"(?<![A-Za-z])([pnuµμmkMG]?)[Oo][Hh][Mm][Ss]?"
_GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η",
          "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
          "omicron": "ο", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ",
          "chi": "χ", "psi": "ψ", "omega": "ω"}
_GREEK_CAPITAL = {"Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
                  "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω"}
_GREEK_NAME = r"(?<![A-Za-z0-9_])(" + "|".join(f"[{n[0].upper()}{n[0]}]{n[1:]}" for n in _GREEK) + ")"


def _greek(m: re.Match) -> str:
    return _GREEK_CAPITAL.get(m.group(1)) or _GREEK[m.group(1).lower()]


# a u written for µ: before a unit, at the start of a unit's word (uA, uF, us, uV/s, 10 uA)
_MICRO = r"(?<![A-Za-z])u(?=(?:V|A|F|s|S|Ω|Hz|m|g|L|l|W|C|T|N|Pa|mol|[Oo]hm))"
# in any other text, a u only where it is plainly a prefix: after a number ("10 uA", "1uF") or opening a
# unit in brackets or after a slash ("(us)", "[uV]", "mV/us"), the unit a whole word: "use" stays "use"
_MICRO_TEXT = (r"(?:(?<=\d)|(?<=\d )|(?<=[(\[/]))u"
               r"(?=(?:V|A|F|s|S|Ω|Hz|m|g|L|l|W|C|T|N|Pa|mol|[Oo]hms?)(?![A-Za-z]))")


def symbols(text: str, typing: bool = False, unit: bool = False) -> str:
    """text with Ohm(s) as Ω, a Greek letter's name as the letter (tau τ, Delta Δ; whole words only)
    and a u prefix as µ: in any text only a plain prefix (10 uA, 1uF, (us)); in a unit field (unit)
    any u starting a unit, uA as µA. typing: only a word already ended (something typed after it),
    so "Ohms", "taut" and "alphabet" can still be typed out."""
    end_ohm, end_greek = (r"(?=[^A-Za-z])", r"(?=[^A-Za-z0-9])") if typing else (r"(?![A-Za-z])", r"(?![A-Za-z0-9])")
    text = re.sub(_OHM + end_ohm, r"\1Ω", text)
    micro = _MICRO if unit else (_MICRO_TEXT.replace("(?![A-Za-z])", "(?=[^A-Za-z])") if typing else _MICRO_TEXT)
    text = re.sub(micro, "µ", text)
    return re.sub(_GREEK_NAME + end_greek, _greek, text)


def parse_quantity(text: str, convert, default_unit: str = "") -> tuple[float, str]:
    """'500 mV' -> (the number in base units, 'mV'), using convert(unit) -> factor or None.
    A bare number is in `default_unit` ('' = base units). "10 kOhm" is read as 10 kΩ.
    Raises ValueError."""
    m = _QUANTITY.match(symbols(text).replace(",", ""))
    if not m:
        raise ValueError(f"{text.strip()!r} isn't a number")
    unit = m.group(2) or default_unit
    factor = 1.0 if not unit else convert(unit)
    if factor is None:
        raise ValueError(f"{unit!r} isn't a unit this field understands")
    return float(m.group(1)) * factor, unit


def best_prefix(v: float, unit: str, prefixes=("µ", "m", "")) -> tuple[float, str]:
    """v (in `unit`, which may itself have a prefix) shown with the largest prefix that
    keeps it at least 1: (0.0374, "V") -> (37.4, "mV"). 0 stays as it is."""
    base = unit[1:] if len(unit) > 1 and unit[0] in _PREFIX else unit
    in_base = v * (unit_factor(unit, base) or 1.0)
    if in_base == 0:
        return v, unit
    factor = {p: (_PREFIX[p] if p else 1.0) for p in prefixes}
    fits = [p for p in prefixes if abs(in_base) >= factor[p] * (1 - 1e-9)]
    p = max(fits, key=factor.get) if fits else min(prefixes, key=factor.get)
    return in_base / factor[p], p + base


def whole(v: float, unit: str = "Hz") -> str:
    """v (in `unit`) as text, with the largest prefix that still gives a whole number:
    10000 Hz -> "10 kHz", 25000 -> "25 kHz", 2000000 -> "2 MHz"; 44100 stays "44,100 Hz"
    and 0.5 stays "0.5 Hz"."""
    def is_whole(x):
        return abs(x - round(x)) < 1e-9 * max(1.0, abs(x))
    p, f = "", 1.0
    for q, g in (("k", 1e3), ("M", 1e6)):
        if abs(v) >= g and is_whole(v / g):
            p, f = q, g
    x = v / f
    return f"{round(x):,} {p}{unit}" if is_whole(x) else f"{x:,g} {p}{unit}"
