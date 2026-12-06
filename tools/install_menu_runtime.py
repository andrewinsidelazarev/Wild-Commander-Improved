"""Установить MENU.WMF и добавить его строку в [PLUGINS] сразу после FILE_CR.WMF.

MENU.WMF — меню F2 из wc.mnu и его редактор в F10 (тип +197 = #11). До
2026-12-06 меню F2 давал FILE_CR.WMF; теперь FILE_CR только создаёт файлы
(тип #03), и F2 без строки MENU.WMF в wc.ini не работает. Ниже PLM.WMF: код
читается при первом F2 или выборе в F10.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

NAME = b"MENU.WMF"
ANCHOR = b"FILE_CR.WMF"


def detect_newline(line: bytes) -> bytes | None:
    if line.endswith(b"\r\n"):
        return b"\r\n"
    if line.endswith(b"\r"):
        return b"\r"
    if line.endswith(b"\n"):
        return b"\n"
    return None


def section_of(stripped: bytes) -> bytes | None:
    """Имя раздела строки «[ИМЯ]» заглавными; иначе None."""
    if stripped.startswith(b"[") and stripped.endswith(b"]"):
        return stripped[1:-1].strip().upper()
    return None


def plugin_token(stripped: bytes) -> tuple[bool, bytes]:
    """Строка [PLUGINS]: (выключена ли «;», имя плагина заглавными). Имя —
    до пробела, табуляции или «;» (дальше параметры и комментарий)."""
    off = stripped.startswith(b";")
    text = stripped[1:].lstrip() if off else stripped
    end = len(text)
    for sep in (b" ", b"\t", b";"):
        i = text.find(sep)
        if 0 <= i < end:
            end = i
    return off, text[:end].upper()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plugin", type=Path, required=True)
    parser.add_argument("--wc-dir", type=Path, required=True)
    args = parser.parse_args()

    plugin = args.plugin.resolve()
    wc_dir = args.wc_dir.resolve()
    ini_path = wc_dir / "wc.ini"
    if not plugin.is_file():
        raise FileNotFoundError(f"Плагин MENU не найден: {plugin}")
    if not ini_path.is_file():
        raise FileNotFoundError(f"Конфигурация WC не найдена: {ini_path}")
    data = plugin.read_bytes()
    if data[16:32] != b"WildCommanderMDL" or data[197] != 0x11:
        raise RuntimeError("MENU.WMF: ожидался плагин типа #11 (F2 и F10)")
    file_cr = wc_dir / "FILE_CR.WMF"
    if file_cr.is_file() and file_cr.read_bytes()[197] != 0x03:
        raise RuntimeError("FILE_CR.WMF ещё с меню F2: F2 досталось бы ему, а не MENU.WMF")

    # Исторический OEM-файл обрабатывается как байты, кодировка не меняется.
    # Трогается только раздел [PLUGINS]: в нём убираются прежние строки
    # MENU.WMF (и выключенные «;MENU.WMF»), новая встаёт за FILE_CR.WMF того
    # же раздела. Имена сравниваются целиком; остальные строки — как были.
    lines = ini_path.read_bytes().splitlines(keepends=True)
    filtered: list[bytes] = []
    sections = 0
    current: bytes | None = None
    anchor: int | None = None
    manager: int | None = None
    newline: bytes | None = None
    for line in lines:
        if newline is None:
            newline = detect_newline(line)
        stripped = line.strip()
        section = section_of(stripped)
        if section is not None:
            current = section
            sections += section == b"PLUGINS"
        elif current == b"PLUGINS" and stripped:
            off, token = plugin_token(stripped)
            if token == NAME:
                continue
            if not off and token == b"PLM.WMF" and manager is None:
                manager = len(filtered)
            elif not off and token == ANCHOR and anchor is None:
                anchor = len(filtered)
        filtered.append(line)
    if sections == 0:
        raise RuntimeError("В wc.ini отсутствует раздел [PLUGINS]")
    if sections > 1:
        raise RuntimeError("В wc.ini два раздела [PLUGINS]: какой из них читает WC — неясно")
    if anchor is None:
        raise RuntimeError("В [PLUGINS] нет строки FILE_CR.WMF — некуда поставить MENU.WMF")
    if manager is not None and anchor < manager:
        raise RuntimeError("FILE_CR.WMF выше PLM.WMF: MENU.WMF занял бы пул постоянно")

    newline = newline or b"\r"                  # перевод строки WC
    if detect_newline(filtered[anchor]) is None:
        filtered[anchor] += newline             # FILE_CR.WMF — последняя строка файла
    filtered.insert(anchor + 1, NAME + detect_newline(filtered[anchor]))
    ini_path.write_bytes(b"".join(filtered))
    shutil.copyfile(plugin, wc_dir / "MENU.WMF")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
