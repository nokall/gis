from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LasData:
    version: str
    wrap: str
    well: dict[str, str]
    curves: list[dict[str, str]]
    rows: list[list[float | None]]
    null_value: float
    well_units: dict[str, str] = field(default_factory=dict)

    @property
    def depth_unit(self) -> str:
        return (self.curves[0]["unit"] if self.curves else "") or self.well_units.get("STRT", "")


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


_HEADER_RE = re.compile(r"^\s*(?P<mnem>[^.:\s][^.:]*?)\s*\.(?P<unit>\S*)\s*(?P<rest>.*)$")
_DESCRIPTION_RE = re.compile(r"(?<!\d):|:(?!\d)")


def _parse_line(line: str) -> tuple[str, str, str, str] | None:
    if line.lstrip().startswith("#"):
        return None
    parts = _DESCRIPTION_RE.split(line, maxsplit=1)
    match = _HEADER_RE.fullmatch(parts[0])
    if not match:
        return None
    description = parts[1].strip() if len(parts) == 2 else ""
    return (
        match["mnem"].strip().upper(),
        match["unit"].rstrip("."),
        match["rest"].strip(),
        description,
    )


def _parse_curve_line(line: str) -> dict[str, str] | None:
    parsed = _parse_line(line)
    if parsed is None:
        return None
    mnemonic, unit, _, description = parsed
    description = re.sub(r"^\d+(?:\s+|$)", "", description)
    return {"mnemonic": mnemonic, "unit": unit, "description": description}


def read_las(path: str | Path) -> LasData:
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()

    version = ""
    wrap = ""
    well: dict[str, str] = {}
    well_units: dict[str, str] = {}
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
            parsed = _parse_line(line)
            if parsed:
                mnem, unit, value, _ = parsed
                if mnem == "VERS":
                    version = value
                elif mnem == "WRAP":
                    wrap = value.upper()

        elif section == "well":
            parsed = _parse_line(line)
            if parsed:
                mnem, unit, value, _ = parsed
                well[mnem] = value
                well_units[mnem] = unit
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
            if not stripped or stripped.startswith("#"):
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
    if not version.startswith("2"):
        raise LasError(f"Неподдерживаемая версия LAS: {version}.")
    if wrap == "YES":
        raise LasError("Режим WRAP YES не поддерживается.")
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
        well_units=well_units,
    )