"""Статические проверки UNZIP4.WMF: заголовок, две страницы, карта памяти, модули ESP."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WMF = PROJECT_ROOT / "build" / "UNZIP4.WMF"
CODE = PROJECT_ROOT / "build" / "code.bin"
PAGE1 = PROJECT_ROOT / "build" / "page1.bin"
SYM = PROJECT_ROOT / "build" / "code.sym"
MODULES = {"UNZIP4.ELF": PROJECT_ROOT / "esp" / "UNZIP4.ELF",
           "UNRAR4.ELF": PROJECT_ROOT / "esp_rar" / "UNRAR4.ELF"}


def symbols() -> dict[str, int]:
    text = SYM.read_text(encoding="utf-8", errors="replace")
    return {name: int(value, 16) for name, value in re.findall(r"^([\w.]+):\s+EQU\s+0x([0-9A-Fa-f]+)", text, re.M)}


class WmfContractTests(unittest.TestCase):
    def test_header_two_pages_and_extension_launch(self) -> None:
        data = WMF.read_bytes()
        code_blocks = (CODE.stat().st_size + 511) // 512
        page1_blocks = (PAGE1.stat().st_size + 511) // 512
        self.assertEqual(data[0:16], bytes(16))
        self.assertEqual(data[16:32], b"WildCommanderMDL")
        self.assertEqual(data[32], 0x10)
        self.assertEqual(data[34], 2, "страниц: код и обмен с ESP")
        self.assertEqual(data[35], 0, "в #8000 — страница 0")
        self.assertEqual(data[36:40], bytes((0, code_blocks, 1, page1_blocks)))
        self.assertEqual(data[40:48], bytes(8))
        self.assertEqual(data[63], 1)
        self.assertEqual(data[64:70], b"ZIPRAR", "по Enter — .ZIP и .RAR")
        self.assertEqual(data[70:160], bytes(90))
        self.assertEqual(data[165:187], b"ZIP/RAR unpacker ESP32")
        self.assertEqual(data[197], 0)
        self.assertEqual(len(data), 512 + (code_blocks + page1_blocks) * 512)
        self.assertEqual(data[512:512 + CODE.stat().st_size], CODE.read_bytes())
        start = 512 + code_blocks * 512
        self.assertEqual(data[start:start + PAGE1.stat().st_size], PAGE1.read_bytes())

    def test_memory_map(self) -> None:
        s = symbols()
        self.assertEqual(s["plugin_entry"], 0x8000)
        self.assertLessEqual(s["data_end"], 0xC000, "страница 0 — #8000..#BFFF")
        self.assertEqual(s["esp_page1_start"], 0xC000)
        self.assertLessEqual(s["esp_page1_end"], 0x10000, "страница 1 — #C000..#FFFF")
        # Буферы для файловых функций WC — только в #4000..#BFFF (страница 0)
        for name in ("input_buffer", "staging_buffer"):
            self.assertLess(s[name], 0xC000, name)
        # Код, который зовёт WC (доставка модуля, RAR), — в странице 0: WC ставит в #C000 своё
        for name in ("esp_load_module", "mod_find", "extract_rar", "rar_entry", "rar_done"):
            self.assertLess(s[name], 0xC000, name)
        # DMA TS-Config знает страницы только окон #8000/#C000; кадры ESP — в странице 1
        self.assertGreaterEqual(s["ProtoBuf"], 0xC000)
        self.assertEqual(s["staging_buffer"] % 2, 0, "MOD_PUT идёт DMA прямо из staging_buffer: адрес чётный")

    def test_modules_are_esp_elf_files_not_inside_the_plugin(self) -> None:
        page1 = PAGE1.read_bytes()
        code = CODE.read_bytes()
        for name, path in MODULES.items():
            elf = path.read_bytes()
            self.assertEqual(elf[:4], b"\x7fELF", name)
            self.assertEqual(elf[18], 94, f"{name}: машина Xtensa")
            self.assertNotIn(elf[:64], page1 + code, f"{name} не должен лежать в плагине")
            self.assertIn(name.encode() + b"\0", code, f"плагин ищет {name} в /WC/ESP")

    def test_sources_are_utf8_without_bom(self) -> None:
        suffixes = {".c", ".cpp", ".h", ".hpp", ".asm", ".ps1", ".md", ".py", ".txt"}
        for path in PROJECT_ROOT.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            if "build" in path.relative_to(PROJECT_ROOT).parts or "third_party" in path.parts:
                continue
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), str(path))
            raw.decode("utf-8", errors="strict")


if __name__ == "__main__":
    unittest.main()
