"""Parser for RAPID data values as returned by RWS (e.g. robtarget, tooldata, arrays).

RWS returns RAPID values as text such as::

    [[512.3,10.1,700],[0.7071,0,0.7071,0],[0,0,0,0],[9E+09,9E+09,9E+09,9E+09,9E+09,9E+09]]

This module turns such strings into nested Python lists and typed objects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class RapidParseError(ValueError):
    pass


def parse_value(text: str) -> Any:
    """Parse a RAPID value string into nested lists of float / bool / str."""
    parser = _Parser(text)
    value = parser.value()
    parser.skip_ws()
    if parser.pos != len(parser.text):
        raise RapidParseError(f"Unexpected trailing data at {parser.pos}: {text[parser.pos:parser.pos + 20]!r}")
    return value


class _Parser:
    def __init__(self, text: str):
        self.text = text.strip()
        self.pos = 0

    def skip_ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def value(self) -> Any:
        self.skip_ws()
        if self.pos >= len(self.text):
            raise RapidParseError("Unexpected end of input")
        ch = self.text[self.pos]
        if ch == "[":
            return self.array()
        if ch == '"':
            return self.string()
        m = _NUMBER_RE.match(self.text, self.pos)
        if m:
            self.pos = m.end()
            return float(m.group())
        m = _IDENT_RE.match(self.text, self.pos)
        if m:
            self.pos = m.end()
            word = m.group()
            if word.upper() == "TRUE":
                return True
            if word.upper() == "FALSE":
                return False
            return word
        raise RapidParseError(f"Unexpected character {ch!r} at {self.pos}")

    def array(self) -> list:
        assert self.text[self.pos] == "["
        self.pos += 1
        items: list = []
        self.skip_ws()
        if self.pos < len(self.text) and self.text[self.pos] == "]":
            self.pos += 1
            return items
        while True:
            items.append(self.value())
            self.skip_ws()
            if self.pos >= len(self.text):
                raise RapidParseError("Unterminated array")
            ch = self.text[self.pos]
            self.pos += 1
            if ch == "]":
                return items
            if ch != ",":
                raise RapidParseError(f"Expected ',' or ']' at {self.pos - 1}, got {ch!r}")

    def string(self) -> str:
        self.pos += 1
        out = []
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            self.pos += 1
            if ch == '"':
                if self.pos < len(self.text) and self.text[self.pos] == '"':  # "" escape
                    out.append('"')
                    self.pos += 1
                    continue
                return "".join(out)
            out.append(ch)
        raise RapidParseError("Unterminated string")


# --------------------------------------------------------------------------- typed


@dataclass
class RobTarget:
    trans: tuple[float, float, float]
    rot: tuple[float, float, float, float]  # q1..q4 (w, x, y, z)
    robconf: tuple[float, ...]
    extax: tuple[float, ...]

    @classmethod
    def from_value(cls, v: Any) -> "RobTarget":
        if not (isinstance(v, list) and len(v) == 4 and len(v[0]) == 3 and len(v[1]) == 4):
            raise RapidParseError(f"Not a robtarget: {v!r}")
        return cls(tuple(map(float, v[0])), tuple(map(float, v[1])),
                   tuple(map(float, v[2])), tuple(map(float, v[3])))


@dataclass
class ToolData:
    robhold: bool
    trans: tuple[float, float, float]
    rot: tuple[float, float, float, float]
    mass: float
    cog: tuple[float, float, float]
    aom: tuple[float, float, float, float]
    ix: float
    iy: float
    iz: float

    @classmethod
    def from_value(cls, v: Any) -> "ToolData":
        try:
            robhold, tframe, tload = v
            mass, cog, aom, ix, iy, iz = tload
            return cls(bool(robhold), tuple(map(float, tframe[0])), tuple(map(float, tframe[1])),
                       float(mass), tuple(map(float, cog)), tuple(map(float, aom)),
                       float(ix), float(iy), float(iz))
        except (TypeError, ValueError) as exc:
            raise RapidParseError(f"Not a tooldata: {v!r}") from exc

    def to_rapid(self, name: str | None = None, trans_decimals: int = 3) -> str:
        t = ",".join(fmt_num(x, trans_decimals) for x in self.trans)
        value = (
            f"[{'TRUE' if self.robhold else 'FALSE'},[[{t}],[{fmt_list(self.rot)}]],"
            f"[{fmt_num(self.mass)},[{fmt_list(self.cog)}],[{fmt_list(self.aom)}],"
            f"{fmt_num(self.ix)},{fmt_num(self.iy)},{fmt_num(self.iz)}]]"
        )
        if name is None:
            return value
        return f"PERS tooldata {name}:={value};"


def fmt_num(x: float, decimals: int | None = None) -> str:
    """Format a number the way it is usually written in RAPID."""
    if decimals is not None:
        s = f"{x:.{decimals}f}"
    else:
        s = f"{x:.9g}"
        if "e" in s or "E" in s:
            return s.upper()
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s


def fmt_list(values) -> str:
    return ",".join(fmt_num(v) for v in values)


def parse_robtarget_array(text: str) -> list[RobTarget]:
    v = parse_value(text)
    if not isinstance(v, list):
        raise RapidParseError("Expected an array")
    # A single robtarget (not an array) has a list of 3 numbers as first element.
    if len(v) == 4 and isinstance(v[0], list) and v[0] and not isinstance(v[0][0], list):
        return [RobTarget.from_value(v)]
    return [RobTarget.from_value(item) for item in v]


def parse_tooldata(text: str) -> ToolData:
    return ToolData.from_value(parse_value(text))
