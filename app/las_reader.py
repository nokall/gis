from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class LasData:
    version: str
    wrap: str
    well: dict[str, str]
    curves: list[dict[str, str]]
    rows: list[list[float | None]]
    null_value: float


class LasError(ValueError):
    pass


_SECTION_RE = re.compile(r"^~([A-Za-z])", re.IGNORECASE)

_SECTION_NAMES = {
    "V": "version",
    "W": "well",
    "C": "curve",
    "P": "param",
    "O": "other",
    "A": "ascii",
}


def _parse_header_line(line: str) -> tuple[str, str, str] | None:
    """Строка ~W / ~V: MNEM.UNIT  VALUE  :COMMENT."""
    raw = line.rstrip()
    if not raw.strip() or raw.lstrip().startswith("#"):
        return None
    before, _, _ = raw.partition(":")
    parts = before.split(maxsplit=2)
    
    if not parts:
        return None
        
    mnem = parts[0].upper().rstrip(".")
    
    if len(parts) == 1:
        return mnem, "", ""
    elif len(parts) == 2:
        # Обработка случая, когда единица измерения отсутствует: "VERS. 2.0"
        if parts[1].startswith("."):
            return mnem, parts[1].lstrip("."), ""
        else:
            return mnem, "", parts[1].strip()
    else:
        unit = parts[1].lstrip(".")
        value = parts[2].strip()
        return mnem, unit, value


def _parse_curve_line(line: str) -> dict[str, str] | None:
    """Строка ~C: MNEM.UNIT  :CODE  DESCRIPTION."""
    raw = line.rstrip()
    if not raw.strip() or raw.lstrip().startswith("#"):
        return None
    before, _, after = raw.partition(":")
    left = before.split()
    if not left:
        return None
    mnem = left[0].upper()
    unit = left[1].strip(".") if len(left) > 1 else ""
    after_parts = after.split(None, 1)
    desc = after_parts[1].strip() if len(after_parts) > 1 else ""
    return {"mnemonic": mnem, "unit": unit, "description": desc}


def read_las(path: str | Path) -> LasData:
    text = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()

    version = ""
    wrap = ""
    well: dict[str, str] = {}
    curves: list[dict[str, str]] = []
    rows: list[list[float | None]] = []
    null_value = -999.25
    section = None

    for line in text:
        m = _SECTION_RE.match(line.strip())
        if m:
            section = _SECTION_NAMES.get(m.group(1).upper(), "other")
            continue

        if section == "version":
            parsed = _parse_header_line(line)
            if parsed:
                mnem, _unit, value = parsed
                if mnem == "VERS":
                    version = value
                elif mnem == "WRAP":
                    wrap = value

        elif section == "well":
            parsed = _parse_header_line(line)
            if parsed:
                mnem, _unit, value = parsed
                well[mnem] = value
                if mnem == "NULL":
                    try:
                        null_value = float(value)
                    except ValueError:
                        pass

        elif section == "curve":
            curve = _parse_curve_line(line)
            if curve:
                curves.append(curve)

        elif section == "ascii":
            stripped = line.strip()
            if not stripped:
                continue
            row: list[float | None] = []
            for tok in stripped.split():
                try:
                    v = float(tok)
                except ValueError:
                    row.append(None)
                    continue
                row.append(None if v == null_value else v)
            rows.append(row)

    if not version:
        raise LasError("секция ~V не найдена или VERS не указан")
    if not curves:
        raise LasError("секция ~C не найдена или не содержит кривых")
    if not rows:
        raise LasError("секция ~A не найдена или не содержит данных")

    return LasData(
        version=version,
        wrap=wrap,
        well=well,
        curves=curves,
        rows=rows,
        null_value=null_value,
    )