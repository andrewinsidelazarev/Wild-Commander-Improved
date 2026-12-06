"""Установить FIND.WMF и добавить его строку в [PLUGINS] после FILE_CR.WMF.

Поиск файлов вызывается по F9 (тип +197 = #17), как FILE_CR по F4, — его
строка рядом. Ниже PLM.WMF: код читается при первом F9.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

NAME = b"FIND.WMF"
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
        raise FileNotFoundError(f"Плагин FIND не найден: {plugin}")
    if not ini_path.is_file():
        raise FileNotFoundError(f"Конфигурация WC не найдена: {ini_path}")
    data = plugin.read_bytes()
    if data[16:32] != b"WildCommanderMDL" or data[197] != 0x17:
        raise RuntimeError("FIND.WMF: ожидался плагин типа #17 (F9)")

    # Исторический OEM-файл обрабатывается как байты, кодировка не меняется.
    # Трогается только раздел [PLUGINS]: в нём убираются прежние строки
    # FIND.WMF (и выключенные «;FIND.WMF»), новая встаёт за FILE_CR.WMF того
    # же раздела. Имена сравниваются целиком (прежде «FIND.WMF2» и
    # «FILE_CR.WMF.BAK» сходили за свои, а строки FIND.WMF в чужих разделах
    # удалялись); остальные строки — как были.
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
        raise RuntimeError("В [PLUGINS] нет строки FILE_CR.WMF — некуда поставить FIND.WMF")
    if manager is not None and anchor < manager:
        raise RuntimeError("FILE_CR.WMF выше PLM.WMF: FIND.WMF занял бы пул постоянно")

    newline = newline or b"\r"                  # перевод строки WC
    if detect_newline(filtered[anchor]) is None:
        filtered[anchor] += newline             # FILE_CR.WMF — последняя строка файла
    filtered.insert(anchor + 1, NAME + detect_newline(filtered[anchor]))
    ini_path.write_bytes(b"".join(filtered))
    shutil.copyfile(plugin, wc_dir / "FIND.WMF")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
