"""Приложение ESP UNRAR4.ELF (esp_rar/main/unrar4.cpp) на ПК: DLL tests/esp_rar_dll.cpp, архивы — Rar.exe.

Python играет роль Z80: RBEGIN, потом RPUMP с кусками архива, когда приложение просит вход (кусками
разной длины), решениями о записях (распаковать или пропустить) и признаком «вход кончился». Проверяется:
каждый распакованный файл — байт в байт как исходный, CRC32 и размер в итоге DONE верны, имена (в том
числе русские — UTF-8 или CP866), каталоги, пропуск записей в обычном и непрерывном (solid) архиве,
испорченные и оборванные архивы, нехватка памяти (предел PSRAM).
Архивы: форматы RAR 4.x (-ma4, сжатие 2.9 — LZ и PPMd) и RAR 5.0, методы -m0…-m5, solid, словари,
фильтры E8 (x86) и Delta. RAR 1.5/2.0 нынешний Rar.exe не пишет — этот код UnRAR здесь не проверен.
Нужны: clang (E:/zx/llvm/bin/clang++.exe или CLANGXX), Rar.exe (C:/Program Files/WinRAR или RAR_EXE),
SDK приложений ESP из проекта VDAC4 (VDAC4_SDK).
"""
from __future__ import annotations

import binascii
import ctypes
import os
import random
import shutil
import struct
import subprocess
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / "build" / "esp_rar_dll"
WORK = ROOT / "build" / "rar_tests"
CLANGXX = os.environ.get("CLANGXX", r"E:\zx\llvm\bin\clang++.exe")
RAR_EXE = os.environ.get("RAR_EXE", r"C:\Program Files\WinRAR\Rar.exe")
VDAC4_SDK = os.environ.get("VDAC4_SDK", r"E:\zx\Tang Nano 20k VDAC\VDAC4\ESP32 S3 Zero N8R8\Firmware\modules\sdk\include")
UNRAR = ROOT / "esp_rar" / "third_party" / "unrar"
SOURCES = [HERE / "esp_rar_dll.cpp", ROOT / "esp_rar" / "main" / "unrar4.cpp", ROOT / "esp_rar" / "main" / "unrar_shim" / "rar.hpp"]

CMD_BEGIN, CMD_PUMP, CMD_CTRL, RESP_BEGIN, RESP_PUMP = 0xE2, 0xE3, 0xE4, 0xF6, 0xF7
KIND_NONE, KIND_DATA, KIND_ENTRY, KIND_DONE, KIND_END, KIND_ERROR, KIND_SEEK = range(7)
CAP_SEEK, CTRL_SEEKED = 1, 8
EF_DIR, EF_UTF8, EF_ENCRYPTED, EF_SPLIT, EF_UNSUPPORTED, EF_LINK, EF_NO_CRC = 1, 2, 4, 8, 16, 32, 64


def build_dll() -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    dll = BUILD / "unrar4_esp.dll"
    deps = SOURCES + list(UNRAR.glob("*.?pp"))
    if not dll.exists() or dll.stat().st_mtime < max(p.stat().st_mtime for p in deps):
        cmd = [CLANGXX, "-std=c++17", "-O2", "-shared", "-w", "-D_CRT_SECURE_NO_WARNINGS",
               "-I" + str(ROOT / "esp_rar" / "main" / "unrar_shim"), "-I" + str(UNRAR), "-I" + VDAC4_SDK,
               str(HERE / "esp_rar_dll.cpp"), str(UNRAR / "unpack.cpp"), str(UNRAR / "rarvm.cpp"),
               str(UNRAR / "getbits.cpp"), str(UNRAR / "blake2s.cpp"), "-o", str(dll)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise AssertionError("сборка DLL UNRAR4:\n" + result.stdout + result.stderr)
    return dll


class UnrarApp:
    """Приложение в DLL: загрузить, запустить, кадры, остановить."""

    def __init__(self, dll: ctypes.CDLL, mem_limit: int = 0) -> None:
        self.dll = dll
        dll.u_set_mem_limit(mem_limit)
        assert dll.u_load() >= 1
        assert (dll.u_command_first(), dll.u_command_last()) == (CMD_BEGIN, CMD_CTRL)
        assert dll.u_start() == 0

    def command(self, cmd: int, payload: bytes) -> tuple[int, bytes]:
        code = ctypes.c_uint8()
        out = ctypes.create_string_buffer(1100)
        length = ctypes.c_uint16()
        rc = self.dll.u_command(cmd, payload, len(payload), ctypes.byref(code), out, ctypes.byref(length))
        assert rc == 0, f"command() вернула {rc}"
        return code.value, out.raw[:length.value]

    def stop(self) -> None:
        assert self.dll.u_stop() == 0, "задача разбора не кончилась"


def extract(app: UnrarApp, archive: bytes, *, chunk: int | random.Random = 1024, skip: set[str] = frozenset(),
            piece: int = 504, caps: int | None = CAP_SEEK) -> dict:
    """Пройти архив, как Z80: {'files': {имя: данные}, 'entries': [...], 'done': [...], 'end': bool, 'error': код,
    'seeks': [смещения SEEK]}. caps=None — RBEGIN без байта возможностей, как плагин до SEEK."""
    begin = struct.pack("<H", piece) + (b"" if caps is None else bytes([caps]))
    code, data = app.command(CMD_BEGIN, begin)
    assert (code, data) == (RESP_BEGIN, b"\0"), (code, data)
    pos, need, ctrl, eof_sent = 0, True, 0, False
    files: dict[str, bytes] = {}
    entries, done, seeks = [], [], []
    current, buffer, extracting = None, bytearray(), False
    result = {"files": files, "entries": entries, "done": done, "end": False, "error": None, "seeks": seeks}
    for _ in range(2_000_000):
        # Как плагин (rar.asm): решение — RCTL; вход кончился — RCTL с «конец»; иначе RPUMP с входом.
        if need and pos >= len(archive) and not eof_sent:
            ctrl |= 4
            eof_sent = True
        if ctrl:
            code, reply = app.command(CMD_CTRL, bytes([ctrl]))
            ctrl = 0
        else:
            payload = b""
            if need and pos < len(archive):
                size = chunk.randint(1, 1024) if isinstance(chunk, random.Random) else chunk
                payload = archive[pos:pos + size]
                pos += len(payload)
            code, reply = app.command(CMD_PUMP, payload)
        assert code == RESP_PUMP, hex(code)
        flags = reply[0]
        kind, need = flags >> 4, bool(flags & 1)
        n = reply[1] | reply[2] << 8
        body = reply[3:3 + n]
        assert len(body) == n and n <= max(piece, 600)
        if kind == KIND_DATA:
            assert extracting, "данные без «распаковать»"
            buffer += body
        elif kind == KIND_ENTRY:
            eflags = body[0]
            size, crc, name_len = struct.unpack("<IIH", body[1:11])
            raw = bytes(body[11:11 + name_len])
            name = raw.decode("utf-8") if eflags & EF_UTF8 else raw.decode("cp866")
            current = {"name": name, "flags": eflags, "size": size, "crc": crc}
            entries.append(current)
            extracting = not (eflags & EF_DIR) and name not in skip and not eflags & (EF_ENCRYPTED | EF_SPLIT | EF_UNSUPPORTED | EF_LINK)
            buffer = bytearray()
            ctrl = 1 if extracting else 2
        elif kind == KIND_DONE:
            crc, size, status = struct.unpack("<IIB", body[:9])
            done.append({"name": current["name"], "crc": crc, "size": size, "status": status})
            if extracting:
                assert size == len(buffer), (current["name"], size, len(buffer))
                files[current["name"]] = bytes(buffer)
            extracting = False
        elif kind == KIND_END:
            result["end"] = True
            return result
        elif kind == KIND_ERROR:
            result["error"] = body[0]
            return result
        elif kind == KIND_SEEK:
            # Как плагин (rar_seek): вход — снова с указанного байта, «конец входа» ещё не сказан.
            assert caps is not None and caps & CAP_SEEK, "SEEK плагину, который его не заявил"
            (pos,) = struct.unpack("<I", body[:4])
            assert pos <= len(archive)
            seeks.append(pos)
            eof_sent = False
            ctrl = CTRL_SEEKED
    raise AssertionError("разбор не кончился")


def rar(src: Path, archive: Path, *options: str) -> bytes:
    """Rar.exe a: всё из src (рекурсивно, пути относительно src)."""
    if archive.exists():
        archive.unlink()
    tmp = Path(r"E:\zx\cache\tmp\unzip4\rar_tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp))
    result = subprocess.run([RAR_EXE, "a", "-y", "-idq", "-r", "-ep1", *options, str(archive), str(src) + "\\*"],
                            capture_output=True, env=env)
    if result.returncode != 0:
        raise AssertionError(f"Rar.exe {options}: {result.returncode} {result.stdout!r} {result.stderr!r}")
    return archive.read_bytes()


def make_tree(root: Path) -> dict[str, bytes]:
    """Файлы для архивов: текст (PPMd), случайные байты, нули, «программа x86» (E8), шкала (Delta),
    пустой файл, вложенные и пустые каталоги, русские имена."""
    if root.exists():
        shutil.rmtree(root)
    rnd = random.Random(1234)
    words = ["Wild", "Commander", "VDAC4", "ESP32", "Tang", "ZX", "Evolution", "Spectrum", "плагин", "архив"]
    text = (" ".join(rnd.choice(words) for _ in range(30000)) + "\r\n").encode("cp1251")
    x86 = bytearray()
    for _ in range(30000):
        x86 += rnd.choice([b"\xE8" + rnd.randbytes(4), b"\x8B\x45\xFC", b"\x55\x8B\xEC", b"\xC3", b"\xE9" + rnd.randbytes(4)])
    ramp = b"".join(struct.pack("<HH", (i * 7) & 0xFFFF, (i * 13 + 5) & 0xFFFF) for i in range(40000))
    files = {
        "TEXT.TXT": text,
        "RANDOM.BIN": rnd.randbytes(70000),
        "ZEROS.BIN": bytes(250000),
        "PROG.EXE": bytes(x86),
        "RAMP.WAV": ramp,
        "EMPTY.TXT": b"",
        "DIR1/DIR2/NESTED.TXT": text[:7000],
        "DIR1/ONE.BIN": b"A",
        "Русский/Тест.txt": "Проверка русских имён.\r\n".encode("cp1251") * 40,
    }
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (root / "EMPTYDIR").mkdir()
    return files


class UnrarAppTest(unittest.TestCase):
    dll: ctypes.CDLL
    files: dict[str, bytes]

    @classmethod
    def setUpClass(cls) -> None:
        if not Path(RAR_EXE).exists():
            raise unittest.SkipTest("нет Rar.exe")
        cls.dll = ctypes.CDLL(str(build_dll()))
        cls.dll.u_command.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint16, ctypes.POINTER(ctypes.c_uint8),
                                      ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint16)]
        cls.dll.u_set_mem_limit.argtypes = [ctypes.c_uint32]
        cls.dll.u_mem_peak.restype = ctypes.c_uint32
        WORK.mkdir(parents=True, exist_ok=True)
        cls.files = make_tree(WORK / "src")

    def setUp(self) -> None:
        self.app = UnrarApp(self.dll)

    def tearDown(self) -> None:
        self.app.stop()

    def check_all(self, result: dict, skip: set[str] = frozenset()) -> None:
        self.assertIsNone(result["error"], result["error"])
        self.assertTrue(result["end"])
        for name, data in self.files.items():
            if name in skip:
                self.assertNotIn(name, result["files"])
                continue
            self.assertIn(name, result["files"], name)
            self.assertEqual(result["files"][name], data, name)
        for d in result["done"]:
            if d["name"] in result["files"]:
                entry = next(e for e in result["entries"] if e["name"] == d["name"])
                data = result["files"][d["name"]]
                self.assertEqual(d["status"], 0, d)
                self.assertEqual(d["crc"], binascii.crc32(data), d["name"])
                if not entry["flags"] & EF_NO_CRC:
                    self.assertEqual(entry["crc"], d["crc"], d["name"])
                self.assertEqual(entry["size"], len(data))
        dirs = {e["name"] for e in result["entries"] if e["flags"] & EF_DIR}
        self.assertIn("EMPTYDIR", dirs)
        self.assertIn("DIR1/DIR2", dirs)

    def test_formats_methods_solid(self) -> None:
        cases = [("ma4", ["-ma4"]), ("ma5", ["-ma5"])]
        for fmt, base_opts in cases:
            for method in ("-m0", "-m1", "-m3", "-m5"):
                for solid in (False, True):
                    opts = [*base_opts, method] + (["-s"] if solid else [])
                    name = f"{fmt}{method}{'s' if solid else ''}"
                    with self.subTest(case=name):
                        archive = rar(WORK / "src", WORK / f"{name}.rar", *opts)
                        self.check_all(extract(self.app, archive, chunk=random.Random(len(name))))

    def test_rar4_ppmd_and_filters(self) -> None:
        for opts in (["-ma4", "-m5", "-mct+"], ["-ma4", "-m5", "-s", "-mct+"], ["-ma4", "-m5", "-mce+", "-mcd+"],
                     ["-ma5", "-m5", "-mce+", "-mcd+"], ["-ma4", "-m5", "-md64k"], ["-ma5", "-m5", "-md128k"]):
            with self.subTest(opts=opts):
                archive = rar(WORK / "src", WORK / ("f" + "".join(o.strip("-+") for o in opts) + ".rar"), *opts)
                self.check_all(extract(self.app, archive, chunk=1024))

    def test_rar5_blake2_hash(self) -> None:
        """RAR 5.0 с ключом -htb: у файлов хэш BLAKE2sp вместо CRC32 — его сверяет ESP (итог DONE 4)."""
        archive = rar(WORK / "src", WORK / "blake.rar", "-ma5", "-m3", "-htb")
        result = extract(self.app, archive)
        self.check_all(result)
        self.assertTrue(all(e["flags"] & EF_NO_CRC for e in result["entries"] if not e["flags"] & EF_DIR))
        broken = bytearray(archive)
        pos = broken.index("TEXT.TXT".encode()) + 300            # внутри сжатых данных TEXT.TXT
        broken[pos] ^= 0x21
        self.app.stop()
        self.app = UnrarApp(self.dll)
        result = extract(self.app, bytes(broken))
        done = {d["name"]: d["status"] for d in result["done"]}
        self.assertIn(done.get("TEXT.TXT"), (1, 4), done)

    def test_big_dictionary_rar5_solid(self) -> None:
        """Словарь 32 МБ: окно — по памяти ESP (≤ 4 МиБ); данные меньше окна — распаковка верна."""
        archive = rar(WORK / "src", WORK / "dict32s.rar", "-ma5", "-m5", "-s", "-md32m")
        self.check_all(extract(self.app, archive, chunk=777))
        self.assertLessEqual(self.dll.u_mem_peak(), 6 << 20)

    def test_skip_entries_solid_and_plain(self) -> None:
        skip = {"TEXT.TXT", "DIR1/ONE.BIN", "PROG.EXE"}
        for opts in (["-ma4", "-m3"], ["-ma4", "-m3", "-s"], ["-ma5", "-m3"], ["-ma5", "-m3", "-s"]):
            with self.subTest(opts=opts):
                archive = rar(WORK / "src", WORK / ("skip" + "".join(o.strip("-") for o in opts) + ".rar"), *opts)
                result = extract(self.app, archive, chunk=random.Random(5), skip=skip)
                self.check_all(result, skip)
                statuses = {d["name"]: d["status"] for d in result["done"]}
                for name in skip:
                    self.assertEqual(statuses[name], 3, name)

    def test_names(self) -> None:
        for opts in (["-ma4"], ["-ma5"]):
            archive = rar(WORK / "src", WORK / ("names" + opts[0] + ".rar"), *opts)
            result = extract(self.app, archive)
            self.assertIn("Русский/Тест.txt", result["files"], [e["name"] for e in result["entries"]])

    def test_corrupt_data_gives_crc_mismatch(self) -> None:
        archive = bytearray(rar(WORK / "src", WORK / "bad.rar", "-ma4", "-m3"))
        pos = archive.index(b"TEXT.TXT") + 200       # внутри сжатых данных TEXT.TXT
        archive[pos] ^= 0x55
        result = extract(self.app, bytes(archive))
        bad = [d for d in result["done"] if d["name"] == "TEXT.TXT"]
        entry = next(e for e in result["entries"] if e["name"] == "TEXT.TXT")
        self.assertTrue(bad and (bad[0]["crc"] != entry["crc"] or bad[0]["status"] != 0))

    def test_corrupt_header_is_an_error(self) -> None:
        for fmt in ("-ma4", "-ma5"):
            archive = bytearray(rar(WORK / "src", WORK / f"badh{fmt}.rar", fmt))
            pos = archive.index("RANDOM.BIN".encode()) - 3
            archive[pos] ^= 0x01
            result = extract(self.app, bytes(archive))
            self.assertEqual(result["error"], 1, fmt)

    def test_truncated_archive(self) -> None:
        archive = rar(WORK / "src", WORK / "trunc.rar", "-ma5", "-m3")
        result = extract(self.app, archive[:len(archive) // 2])
        self.assertTrue(result["error"] == 3 or any(d["status"] == 1 for d in result["done"]), result["error"])

    def test_not_rar(self) -> None:
        result = extract(self.app, b"PK\x03\x04" + bytes(100))
        self.assertEqual(result["error"], 2)

    def test_memory_limit_is_an_error_not_a_crash(self) -> None:
        self.app.stop()
        self.app = UnrarApp(self.dll, mem_limit=1 << 20)   # 1 МиБ «PSRAM» на всё
        archive = rar(WORK / "src", WORK / "mem.rar", "-ma4", "-m5", "-s", "-md4m", "-mct+")
        result = extract(self.app, archive)
        bad = result["error"] == 4 or any(d["status"] in (1, 2) for d in result["done"]) or \
            any(d["crc"] != binascii.crc32(result["files"].get(d["name"], b"")) for d in result["done"] if d["name"] in result["files"])
        self.assertTrue(bad or result["end"])

    def test_restart_mid_archive(self) -> None:
        """RBEGIN посреди архива прерывает прежний разбор; новый архив — с начала."""
        archive = rar(WORK / "src", WORK / "restart.rar", "-ma5", "-m3", "-s")
        code, _ = self.app.command(CMD_BEGIN, struct.pack("<H", 504))
        self.app.command(CMD_PUMP, archive[:1024])
        self.app.command(CMD_PUMP, archive[1024:2048])
        self.check_all(extract(self.app, archive))


# --- память ESP: окно меньше словаря, модель PPMd больше PSRAM (UNRAR4 1.1) -------------------------------
# «PSRAM» стенда — предел mem_limit на всё приложение (кольца входа и выхода, распаковщик, окно, кэш).
# Запас RAR_RESERVE (1 МиБ) окно оставляет свободным, поэтому при пределе 4,6 МиБ окну достаётся 3 МиБ
# (RAR 5.0: шаги 4 → 3) или 2 МиБ (RAR 4.x — степени двойки), а 4 МиБ — уже нет.
MIB = 1 << 20
FAR_LIMIT = 4_600_000


def far_file(seed: int, near: int, gap: int, repeat: int) -> bytes:
    """Случайные near байт, ещё gap случайных и в конце повтор первых repeat байт: ссылка назад на near + gap
    байт — дальше окна, если оно меньше. Случайное не сжимается, поэтому RAR берёт именно этот повтор."""
    rnd = random.Random(seed)
    head = rnd.randbytes(near)
    return head + rnd.randbytes(gap) + head[:repeat]


class UnrarMemoryTest(unittest.TestCase):
    dll: ctypes.CDLL

    @classmethod
    def setUpClass(cls) -> None:
        if not Path(RAR_EXE).exists():
            raise unittest.SkipTest("нет Rar.exe")
        cls.dll = ctypes.CDLL(str(build_dll()))
        cls.dll.u_command.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint16, ctypes.POINTER(ctypes.c_uint8),
                                      ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint16)]
        cls.dll.u_set_mem_limit.argtypes = [ctypes.c_uint32]
        cls.dll.u_mem_peak.restype = ctypes.c_uint32
        WORK.mkdir(parents=True, exist_ok=True)

    def setUp(self) -> None:
        self.app: UnrarApp | None = None

    def tearDown(self) -> None:
        if self.app:
            self.app.stop()

    def run_limited(self, archive: bytes, limit: int, **kwargs) -> dict:
        if self.app:
            self.app.stop()
        self.app = UnrarApp(self.dll, mem_limit=limit)
        return extract(self.app, archive, **kwargs)

    @staticmethod
    def tree(name: str, files: dict[str, bytes]) -> Path:
        root = WORK / name
        if root.exists():
            shutil.rmtree(root)
        for fname, data in files.items():
            (root / fname).parent.mkdir(parents=True, exist_ok=True)
            (root / fname).write_bytes(data)
        return root

    def assert_extracted(self, result: dict, files: dict[str, bytes], skip: set[str] = frozenset(),
                         reduced: bool = False) -> None:
        """Всё распаковано верно. reduced — итог 2 «памяти меньше, чем просит архив» допустим: плагин
        принимает файл, если сошлась CRC32 (она сверяется здесь же)."""
        self.assertIsNone(result["error"], result["error"])
        self.assertTrue(result["end"])
        self.assertEqual(sorted(e["name"] for e in result["entries"]), sorted(files))   # каждая запись — один раз
        for name, data in files.items():
            if name in skip:
                self.assertNotIn(name, result["files"])
                continue
            self.assertEqual(result["files"].get(name), data, name)
            d = next(d for d in result["done"] if d["name"] == name)
            self.assertIn(d["status"], (0, 2) if reduced else (0,), d)
            self.assertEqual(d["crc"], binascii.crc32(data), name)

    def test_far_references_take_two_passes(self) -> None:
        """Файл 3,3 МБ, повтор на 3,2 МБ назад, окну досталось меньше: обзор, SEEK к данным файла, второй
        проход с кэшем дальних ссылок — файл верен. RAR 5.0 (окно 3 МиБ) и RAR 4.x (2 МиБ, Unpack29)."""
        files = {"SMALL.TXT": b"before the far file\r\n" * 50, "FAR.BIN": far_file(1, 1_000_000, 2_200_000, 100_000)}
        src = self.tree("far_src", files)
        for fmt in ("-ma5", "-ma4"):
            with self.subTest(fmt=fmt):
                archive = rar(src, WORK / f"far{fmt}.rar", fmt, "-m3", "-md4m")
                result = self.run_limited(archive, FAR_LIMIT)
                self.assert_extracted(result, files)
                self.assertEqual(len(result["seeks"]), 1, result["seeks"])   # SMALL.TXT окну хватило
                self.assertLess(result["seeks"][0], len(archive) - 3_000_000)  # к началу данных FAR.BIN

    def test_far_references_without_seek_are_reported(self) -> None:
        """Плагин без SEEK (до 1.1): одного прохода мало — итог 2 «окна не хватило», данные не те, CRC32
        это покажет (плагин скажет «not enough ESP32 memory»)."""
        files = {"FAR.BIN": far_file(2, 1_000_000, 2_200_000, 100_000)}
        archive = rar(self.tree("far_old_src", files), WORK / "far_old.rar", "-ma5", "-m3", "-md4m")
        result = self.run_limited(archive, FAR_LIMIT, caps=None)
        self.assertIsNone(result["error"])
        self.assertEqual(result["seeks"], [])
        self.assertEqual(result["done"][0]["status"], 2)
        self.assertNotEqual(result["done"][0]["crc"], result["entries"][0]["crc"])

    def test_far_references_in_solid_archive(self) -> None:
        """Непрерывный архив, окно меньше словаря: обзор потока до конца архива без ENTRY, SEEK к первому
        файлу потока, обычный проход с кэшем. Каждая запись сообщается Z80 один раз; пропуск работает."""
        near = random.Random(3).randbytes(1_000_000)
        files = {"A.BIN": near + random.Random(4).randbytes(2_200_000), "B.BIN": near[:100_000],
                 "C.TXT": b"after\r\n" * 100}
        archive = rar(self.tree("far_solid_src", files), WORK / "far_solid.rar", "-ma5", "-m3", "-md4m", "-s")
        for skip in (set(), {"A.BIN"}):
            with self.subTest(skip=sorted(skip)):
                result = self.run_limited(archive, FAR_LIMIT, skip=skip)
                self.assert_extracted(result, files, skip)
                self.assertEqual(len(result["seeks"]), 1, result["seeks"])

    def test_ppmd_model_bigger_than_psram(self) -> None:
        """RAR 4.x, текст сжат PPMd: архив просит модель 40 МБ (у ESP 8 МБ). До 1.1 — ошибка «нет памяти»
        на первом же таком файле; теперь модель меньше, и небольшой текст распаковывается точно."""
        rnd = random.Random(5)
        words = ["Wild", "Commander", "VDAC4", "ESP32", "Tang", "ZX", "Evolution", "Spectrum"]
        files = {"TEXT.TXT": (" ".join(rnd.choice(words) for _ in range(40000)) + "\r\n").encode(),
                 "MORE.TXT": b"PPMd model for small texts\r\n" * 300}
        src = self.tree("ppmd_src", files)
        for opts in (["-ma4", "-m5", "-mct+"], ["-ma4", "-m5", "-mct+", "-s"]):
            with self.subTest(opts=opts):
                archive = rar(src, WORK / "ppmd.rar", *opts)
                self.assert_extracted(self.run_limited(archive, 6 * MIB), files, reduced=True)

    def test_bigger_window_is_not_probed_twice(self) -> None:
        """Первый файл выделил окно 4 МиБ, второму нужно столько же (повтор на 2,2 МБ назад). Окно уже есть
        — Init берёт его же, проба не нужна. До 1.1 проба просила ещё 4 МиБ при занятых 4 — окно урезалось
        до 1,3 МиБ, и второй файл выходил неверным."""
        files = {"A_FIRST.BIN": random.Random(6).randbytes(2_500_000),
                 "B_SECOND.BIN": far_file(7, 1_200_000, 1_000_000, 100_000)}
        archive = rar(self.tree("reuse_src", files), WORK / "reuse.rar", "-ma5", "-m3", "-md4m")
        result = self.run_limited(archive, 5_500_000)
        self.assert_extracted(result, files)
        self.assertEqual(result["seeks"], [])   # окна хватило обоим: двух проходов нет


if __name__ == "__main__":
    unittest.main()
