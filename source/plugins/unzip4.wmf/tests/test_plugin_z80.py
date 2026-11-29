"""Сквозной тест UNZIP4.WMF: Z80, шина SPI платы VDAC4 и настоящие приложения ESP (ZIP и RAR).

Что исполняется:
  * Z80 — эмулятор (пакет z80) исполняет обе страницы плагина: build/code.bin в окне #8000 и
    build/page1.bin, которую плагин сам ставит в окно #C000 функцией WC MNGC_PL (API 0);
  * Wild Commander — модель VirtualWC из тестов UNZIP.WMF (../unzip.wmf/tests/test_plugin_z80.py) с
    добавкой: служебный поток WC (STREAM #FD) и папка /WC/ESP/ с модулями UNZIP4.ELF и UNRAR4.ELF, а
    также TENTRY. Все сценарии UNZIP.WMF (замена файлов, Yes/No/All/Esc, data descriptor, временные
    файлы…) прогоняются здесь заново — уже с Deflate на ESP;
  * шина SPI — модель общего буфера ESP32-S3 и портов #57/#77 TS-Config из проекта VDAC4
    (Network/tests/spi_link_model.py), с DMA блоками по 512 байт в обе стороны;
  * ESP — «прошивка» на Python (кэш модулей MOD_*, APP_START/APP_STOP), а команды приложения она отдаёт
    настоящим esp/main/app.c (ZIP, #E0/#E1, tests/esp_dll.c) и esp_rar/main/unrar4.cpp (RAR, #E2/#E3,
    tests/esp_rar_dll.cpp), собранным clang в DLL.

Строгость модели: любой вызов WC, кроме MNGC_PL, ставит в окно #C000 «экран WC» (так делают функции
вывода текста) — плагин обязан вернуть туда страницу 1 сам перед каждым обменом с ESP; код, случайно
исполненный в чужой странице, попадает на RST 0 и ловится. Вариант «VDAC4 VFS» (SD Tang, USB Flash)
вдобавок на каждом файловом вызове WC изображает резидент VFS: его обмены с той же ESP по той же шине,
причём последний номер обмена резидента — ровно следующий номер плагина (худший случай: без нового
сеанса ESP приняла бы запрос плагина за повтор и вернула ответ резиденту).

Нужны: сборка build.ps1, clang (E:/zx/llvm/bin/clang.exe и clang++.exe), проект VDAC4 (VDAC4_ESP —
папка «ESP32 S3 Zero N8R8»: SDK приложений и модель шины), пакет z80; для RAR — Rar.exe (RAR_EXE).
"""
from __future__ import annotations

import ctypes
import importlib.util
import io
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

import z80

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / "build"
CODE = BUILD / "code.bin"
PAGE1 = BUILD / "page1.bin"
SYM = BUILD / "code.sym"
ZIP_ELF = ROOT / "esp" / "UNZIP4.ELF"
RAR_ELF = ROOT / "esp_rar" / "UNRAR4.ELF"
CLANG = os.environ.get("CLANG", r"E:\zx\llvm\bin\clang.exe")
VDAC4_ESP = Path(os.environ.get("VDAC4_ESP", r"E:\zx\Tang Nano 20k VDAC\VDAC4\ESP32 S3 Zero N8R8"))
VDAC4_SDK = VDAC4_ESP / "Firmware" / "modules" / "sdk" / "include"
VDAC4_MODEL = VDAC4_ESP / "Network" / "tests"
UNZIP_TESTS = ROOT.parent / "unzip.wmf" / "tests" / "test_plugin_z80.py"

for need in (CODE, PAGE1, SYM, ZIP_ELF, RAR_ELF, UNZIP_TESTS, VDAC4_MODEL / "spi_link_model.py",
             VDAC4_SDK / "zm_app.h"):
    if not need.exists():
        raise unittest.SkipTest(f"нет {need}")

sys.path.insert(0, str(VDAC4_MODEL))
sys.path.insert(0, str(HERE))
from spi_link_model import (CHUNK, FLAG_DROP, FLAG_SESSION, EspSide, SlaveHd,  # noqa: E402
                            SpiPorts, request)
import test_unrar_app as unrar_host  # noqa: E402  (DLL UNRAR4, Rar.exe, образцы файлов)

# Тесты UNZIP.WMF — под своим именем: их сценарии наследуются, а сами они здесь не запускаются.
_spec = importlib.util.spec_from_file_location("unzip_wmf_plugin_tests", UNZIP_TESTS)
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
_make_archive = base.make_archive
# Образец архива из make_test_zip пишется в build — наш, а не соседнего плагина.
base.make_archive = lambda path=BUILD / "unzip-test.zip": _make_archive(path)

WC_API = base.WC_API
RETURN_SENTINEL = base.RETURN_SENTINEL
# Флаг события «точка останова»: в разных выпусках пакета z80 он разный (1 << 0 или 1 << 1).
BREAKPOINT_HIT = getattr(z80.Z80Machine, "_BREAKPOINT_HIT", 1 << 1)
TRAP = 0x0000                 # «экран WC» заполнен RST 0: код в чужой странице приходит сюда
WC_PAGE2, WC_PAGE3 = 0x6002, 0x6003
# Физические страницы ОЗУ (их номера видит DMA TS-Config)
PAGE0_PHYS, PAGE1_PHYS, SCREEN_PHYS, FONT_PHYS = 0x21, 0x22, 0x10, 0x11
# Файловые функции WC: LOAD512, SAVE512, FENTRY, GFILE, GDIR, MKfile, MKDIR, RENAME, DELFL, APPEND, FILEX
FILE_APIS = {48, 49, 59, 62, 63, 72, 73, 74, 75, 76, 77}
CMD_MOD_QUERY, CMD_MOD_PUT, CMD_MOD_COMMIT, CMD_APP_START, CMD_APP_STOP = 0x69, 0x6A, 0x6B, 0x6C, 0x6D
VDISK_READ = 0x16             # команда резидента VFS (для изображения его обмена)
MODULE_STAMP = (0x6000, ((2026 - 1980) << 9) | (11 << 5) | 28)   # время и дата файлов модулей (FAT)


def symbols() -> dict[str, int]:
    text = SYM.read_text(encoding="utf-8", errors="replace")
    return {name: int(value, 16) for name, value in re.findall(r"^([\w.]+):\s+EQU\s+0x([0-9A-Fa-f]+)", text, re.M)}


SYMBOLS = symbols()


def frame(command: int, payload: bytes = b"") -> bytes:
    """Кадр [5A][команда][длина LE16][данные][XOR команды, длины и данных]."""
    check = command ^ (len(payload) & 0xFF) ^ (len(payload) >> 8)
    for byte in payload:
        check ^= byte
    return bytes([0x5A, command]) + struct.pack("<H", len(payload)) + payload + bytes([check])


def take_frames(stream: bytearray) -> list[tuple[int, bytes]]:
    """Забрать из потока Z80 → ESP целые кадры (как в тестах VDAC4, test_spi_link_z80.py)."""
    frames = []
    while len(stream) >= 5:
        if stream[0] == 0xA6:         # кадр «media» (данные блоком DMA): [A6][команда][длина][данные]
            length = int.from_bytes(stream[2:4], "little")
            if len(stream) < 4 + length:
                break
            frames.append((stream[1], bytes(stream[4:4 + length])))
            del stream[:4 + length]
            continue
        assert stream[0] == 0x5A, "кадр должен начинаться с SYNC"
        length = stream[2] | stream[3] << 8
        if len(stream) < 5 + length:
            break
        check = 0
        for byte in stream[1:4 + length]:
            check ^= byte
        assert stream[4 + length] == check, "контрольная сумма кадра"
        frames.append((stream[1], bytes(stream[4:4 + length])))
        del stream[:5 + length]
    return frames


# --- приложения ESP: настоящие app.c и unrar4.cpp ---------------------------------------------------
_DLLS: dict[str, ctypes.CDLL] = {}


def zip_dll() -> ctypes.CDLL:
    if "zip" not in _DLLS:
        out = BUILD / "esp_dll"
        out.mkdir(parents=True, exist_ok=True)
        dll = out / "unzip4_esp.dll"
        sources = [HERE / "esp_dll.c", ROOT / "esp" / "main" / "app.c"]
        if not dll.exists() or dll.stat().st_mtime < max(s.stat().st_mtime for s in sources):
            result = subprocess.run([CLANG, "-std=c11", "-O2", "-Wall", "-Wextra", "-Wno-unused-function", "-shared",
                                     "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(VDAC4_SDK), str(HERE / "esp_dll.c"),
                                     "-o", str(dll)], capture_output=True, text=True)
            if result.returncode != 0:
                raise AssertionError("сборка DLL UNZIP4:\n" + result.stdout + result.stderr)
        lib = ctypes.CDLL(str(dll))
        u8p, u16p = ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint16)
        lib.u4_command.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint16, u8p, ctypes.c_char_p, u16p]
        _DLLS["zip"] = lib
    return _DLLS["zip"]


def rar_dll() -> ctypes.CDLL:
    if "rar" not in _DLLS:
        lib = ctypes.CDLL(str(unrar_host.build_dll()))
        u8p, u16p = ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint16)
        lib.u_command.argtypes = [ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint16, u8p, ctypes.c_char_p, u16p]
        lib.u_set_mem_limit.argtypes = [ctypes.c_uint32]
        lib.u_set_mem_limit(0)
        _DLLS["rar"] = lib
    return _DLLS["rar"]


class EspApp:
    """Приложение ESP в DLL: загрузить (main → описание), start, кадры, stop."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        if kind == "zip":
            self.dll = zip_dll()
            self.p = "u4_"
            self.range = (0xE0, 0xE1)
        else:
            self.dll = rar_dll()
            self.p = "u_"
            self.range = (0xE2, 0xE4)

    def fn(self, name: str):
        return getattr(self.dll, self.p + name)

    def start(self) -> int:
        assert self.fn("load")() >= 1
        assert (self.fn("command_first")(), self.fn("command_last")()) == self.range
        return self.fn("start")()

    def command(self, cmd: int, payload: bytes) -> tuple[int, bytes]:
        code = ctypes.c_uint8()
        out = ctypes.create_string_buffer(1100)
        length = ctypes.c_uint16()
        result = self.fn("command")(cmd, payload, len(payload), ctypes.byref(code), out, ctypes.byref(length))
        assert result == 0, f"command() вернула {result}"
        return code.value, out.raw[:length.value]

    def stop(self) -> None:
        rc = self.fn("stop")()
        if self.kind == "rar":                    # u_stop — сколько задач ещё работает (u4_stop — void)
            assert not rc, "задача приложения не кончилась"


MODULE_KINDS = {"UNZIP4.ELF": "zip", "UNRAR4.ELF": "rar"}


class EspFirmware:
    """Прошивка ESP за шиной: кэш модулей (MOD_*), приложение (APP_*), его кадры — в DLL."""

    def __init__(self, *, start_fail: bool = False, die_after_pumps: int | None = None) -> None:
        self.cache: dict[str, tuple[int, bytes]] = {}   # имя → (метка времени, содержимое)
        self.expected: dict[str, bytes] = {}           # модули в /WC/ESP модели WC (их ставит run_plugin)
        self.start_fail = start_fail
        self.die_after_pumps = die_after_pumps
        self.board: Board | None = None
        self.app: EspApp | None = None
        self.reset_counters()

    def reset_counters(self) -> None:
        self.commands: list[int] = []
        self.query = None
        self.data = bytearray()
        self.puts = 0
        self.started: list[str] = []
        self.stops = 0
        self.pumps = 0
        self.inputs: list[int] = []               # длины кусков входа в PUMP/RPUMP
        self.max_reply = 0                        # самый длинный ответ приложения
        self.app_frames_while_stopped = 0

    @property
    def running(self) -> bool:
        return self.app is not None

    def stop_app(self) -> None:
        if self.app is not None:
            self.app.stop()
            self.app = None
            self.stops += 1

    def __call__(self, command: int, payload: bytes) -> bytes:
        self.commands.append(command)
        if command == CMD_MOD_QUERY:
            flags, length, stamp = payload[0], *struct.unpack("<II", payload[1:9])
            name = payload[9:payload.index(0, 9)].decode()
            self.query = (flags, length, stamp, name)
            self.data = bytearray()
            cached = self.cache.get(name)
            status = 0 if cached and cached[0] >= stamp and len(cached[1]) == length else 1
            return frame(CMD_MOD_QUERY | 0x80, bytes([status]) + struct.pack("<I", 1 << 20))
        if command == CMD_MOD_PUT:
            offset = struct.unpack("<I", payload[:4])[0]
            assert offset == len(self.data), f"кусок ELF с {offset}, ждали {len(self.data)}"
            self.data += payload[4:]
            self.puts += 1
            return frame(CMD_MOD_PUT | 0x80, b"\1" + struct.pack("<I", len(self.data)))
        if command == CMD_MOD_COMMIT:
            assert self.query is not None
            assert len(self.data) == self.query[1], "передано не столько, сколько объявлено"
            self.cache[self.query[3]] = (self.query[2], bytes(self.data))
            return frame(CMD_MOD_COMMIT | 0x80, b"\1")
        if command == CMD_APP_START:
            name = payload[:payload.index(0)].decode()
            cached = self.cache.get(name)
            assert name in MODULE_KINDS, name
            assert cached is not None and cached[1] == self.expected.get(name), \
                "APP_START без модуля в кэше или модуль не байт в байт как файл /WC/ESP"
            self.stop_app()                       # прошлое приложение снимает сама прошивка
            app = EspApp(MODULE_KINDS[name])
            result = -2 if self.start_fail else app.start()
            if result == 0:
                self.app = app
                self.started.append(name)
            elif not self.start_fail:
                app.stop()
            return frame(CMD_APP_START | 0x80, bytes([result & 0xFF]) + payload + b"1.0\0")
        if command == CMD_APP_STOP:
            self.stop_app()
            return frame(CMD_APP_STOP | 0x80, b"\1")
        if 0xE0 <= command <= 0xE4:
            if self.app is None or not self.app.range[0] <= command <= self.app.range[1]:
                self.app_frames_while_stopped += 1
                return frame(0xEE, b"no application")
            if command in (0xE1, 0xE3):
                self.pumps += 1
                if payload:
                    self.inputs.append(len(payload))
                if self.die_after_pumps is not None and self.pumps > self.die_after_pumps:
                    self.board.link.die()          # ESP перезапустилась посреди распаковки:
                    self.stop_app()                # приложения на ней больше нет
                    return b""
            code, data = self.app.command(command, payload)
            self.max_reply = max(self.max_reply, len(data))
            return frame(code, data)
        return frame(0xEE, b"unsupported")


class Unzip4WC(base.VirtualWC):
    """VirtualWC UNZIP.WMF и том WC с папкой /WC/ESP: служебный поток (STREAM #FD) и TENTRY."""

    def __init__(self, *args, esp_modules: dict[str, bytes] | None = None, escape_after: int | None = None,
                 **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.escape_after = escape_after          # Esc нажат с этого по счёту опроса (API 23); None — нет
        self.escape_polls = 0
        if esp_modules is None:
            esp_modules = {"UNZIP4.ELF": ZIP_ELF.read_bytes(), "UNRAR4.ELF": RAR_ELF.read_bytes()}
        self.esp_modules = dict(esp_modules)
        self.service: dict | None = None          # служебный поток, пока он выбран
        self.module_sectors = 0
        self.load_none_sectors = 0                # LOADNONE (перемотка архива по SEEK)

    def handle(self, machine: z80.Z80Machine) -> None:
        api = machine.a
        if api == 61 and self.service is None:   # LOADNONE: поток вперёд на B секторов, данные не копируются
            stream = self.streams[self.current]
            assert isinstance(stream["file"], tuple), "LOADNONE без GFILE"
            stream["position"] += machine.b * 512
            self.load_none_sectors += machine.b
            machine.a = 0
            self.set_flags(machine)
            self.return_from_call(machine)
            return
        if api == 57:
            if machine.d == 0xFD:                 # служебный поток в каталоге WC
                self.service = {"path": ("WC",), "found": None, "file": None, "position": 0}
                self.set_flags(machine, zero=True)
                self.return_from_call(machine)
                return
            self.service = None
            if machine.d == 0xFF:                 # корень тома активного потока
                self.streams[self.current]["path"] = ()
                self.set_flags(machine, zero=True)
                self.return_from_call(machine)
                return
        if self.service is not None and api in (48, 51, 59, 62, 63):
            self.service_call(machine)
            self.return_from_call(machine)
            return
        if api == 23 and self.escape_after is not None:   # ESC: нажат ли Esc (NZ — да)
            self.escape_polls += 1
            self.set_flags(machine, zero=self.escape_polls < self.escape_after)
            self.return_from_call(machine)
            return
        if api == 51:                             # TENTRY в обычных потоках: запись без времени
            machine.memory[machine.de:machine.de + 32] = bytes(32)
            self.set_flags(machine, zero=True)
            self.return_from_call(machine)
            return
        super().handle(machine)

    def service_call(self, machine: z80.Z80Machine) -> None:
        s, memory, api = self.service, machine.memory, machine.a
        if api == 59:                             # FENTRY: имена FAT — без учёта регистра
            kind = memory[machine.hl]
            name = base.read_cstring(memory, machine.hl + 1).decode("ascii").upper()
            candidate = s["path"] + (name,)
            found = None
            if kind == 0x10:
                found = candidate if candidate == ("WC", "ESP") else None
            elif candidate[:2] == ("WC", "ESP") and len(candidate) == 3 and name in self.esp_modules:
                found = candidate
            s["found"] = found
            if found is None:
                self.set_flags(machine, zero=True)
            else:
                size = len(self.esp_modules[name]) if kind == 0 else 0
                machine.hl = size & 0xFFFF
                machine.de = size >> 16
                self.set_flags(machine)
        elif api == 63:                           # GDIR
            assert s["found"] is not None
            s["path"] = s["found"]
            self.set_flags(machine, zero=True)
        elif api == 62:                           # GFILE
            s["file"], s["position"] = s["found"], 0
            self.set_flags(machine, zero=True)
        elif api == 48:                           # LOAD512
            data = self.esp_modules[s["file"][2]]
            length = machine.b * 512
            chunk = data[s["position"]:s["position"] + length]
            memory[machine.hl:machine.hl + length] = chunk.ljust(length, b"\0")
            s["position"] += length
            self.module_sectors += machine.b
            machine.a = 0
            self.set_flags(machine)
        elif api == 51:                           # TENTRY: время и дата файла — в +22 и +24
            entry = bytearray(32)
            entry[22:26] = struct.pack("<HH", *MODULE_STAMP)
            memory[machine.de:machine.de + 32] = entry
            self.set_flags(machine, zero=True)


# Сценарии UNZIP.WMF создают свою модель WC по имени VirtualWC из модуля base: пусть это будет наша.
base.VirtualWC = Unzip4WC


class Board:
    """Окно #C000 со страницами, шина SPI и ESP за ней, резидент VFS по желанию."""

    def __init__(self, machine: z80.Z80Machine, firmware: EspFirmware, *, vfs: bool = False,
                 esp_alive: bool = True) -> None:
        self.machine = machine
        self.memory = machine.memory
        self.firmware = firmware
        firmware.board = self
        self.vfs = vfs
        self.pages = {PAGE1_PHYS: bytearray(PAGE1.read_bytes().ljust(0x4000, b"\0")),
                      SCREEN_PHYS: bytearray(b"\xC7" * 0x4000),   # RST 0
                      FONT_PHYS: bytearray(b"\xC7" * 0x4000)}
        self.c000: int | None = None
        self.memory[WC_PAGE2] = PAGE0_PHYS
        self.map_c000(SCREEN_PHYS)
        self.slave = SlaveHd()
        self.link = EspSide(self.slave)
        self.ports = SpiPorts(self.slave)
        self.ports.memory = self.memory
        self.ports.locate = self.locate
        self.rx = bytearray()
        self.tx = bytearray()
        self.link.rx = self.rx
        self.link.tx = self.tx
        self.stream = bytearray()
        self.slave.on_read = self._read_started
        self.slave.on_written = self._written
        self.resident_turns = 0
        self.pending_at_wc = 0                      # ESP держала данные для плагина во время вызова WC
        if not esp_alive:
            self.link.die()
        machine.set_input_callback(self.port_in)
        machine.set_output_callback(self.port_out)

    # --- окно #C000 ---------------------------------------------------------------------------------
    def map_c000(self, page: int) -> None:
        if page == self.c000:
            return
        if self.c000 is not None:
            self.pages[self.c000][:] = self.memory[0xC000:0x10000]
        self.memory[0xC000:0x10000] = bytes(self.pages[page])
        self.c000 = page
        self.memory[WC_PAGE3] = page

    def mngc_pl(self, value: int) -> None:
        """MNGC_PL: A' — страница плагина 0..63, #FE — экран WC, #FF — шрифт."""
        if value == 1:
            self.map_c000(PAGE1_PHYS)
        elif value == 0xFE:
            self.map_c000(SCREEN_PHYS)
        elif value == 0xFF:
            self.map_c000(FONT_PHYS)
        else:
            raise AssertionError(f"MNGC_PL {value}: у UNZIP4 страниц только 0 (в #8000) и 1")

    def locate(self, page: int, offset: int) -> tuple:
        """DMA TS-Config: физическая страница, стоит она в окне или нет."""
        if page == self.c000:
            return self.memory, 0xC000 + offset
        if page == PAGE0_PHYS:
            return self.memory, 0x8000 + offset
        if page in self.pages:
            return self.pages[page], offset
        raise AssertionError(f"DMA в неизвестную страницу #{page:02X}")

    def page1_byte(self, address: int) -> int:
        if self.c000 == PAGE1_PHYS:
            return self.memory[address]
        return self.pages[PAGE1_PHYS][address - 0xC000]

    # --- шина и прошивка ----------------------------------------------------------------------------
    def _run_app(self) -> None:
        if not self.link.alive:
            return
        self.link.pump()
        self.stream += self.tx
        self.tx.clear()
        for command, payload in take_frames(self.stream):
            self.rx += self.firmware(command, payload)
        self.link.pump()

    def _written(self) -> None:
        self.link._written()
        self._run_app()

    def _read_started(self, address: int) -> None:
        self._run_app()
        self.link._read_started(address)

    def port_in(self, port: int) -> int:
        value = self.ports.read(port)
        if value is not None:
            return value
        if port & 0xFF == 0xEF:
            raise AssertionError(f"сборка для VDAC4 читает порт ZiFi #{port:04X}")
        return 0xFF

    def port_out(self, port: int, value: int) -> None:
        if not self.ports.write(port, value) and port & 0xFF == 0xEF:
            raise AssertionError(f"сборка для VDAC4 пишет в порт ZiFi #{port:04X}")

    def resident_io(self) -> None:
        """Резидент VDAC4 VFS читает или пишет сектор через ту же ESP (D_RDDSE/D_SDDSE): начало сеанса,
        кадр VDISK, ответ. Последний номер его обмена — следующий номер плагина: худший случай."""
        if not self.link.alive:
            return
        core = self.link.core
        if core.to_z80:
            self.pending_at_wc += 1                # данные плагина пропали бы: сеанс резидента их сбросит
        tid = (self.page1_byte(SYMBOLS["SpiReq"] + 1) + 1) & 0xFF
        core.handle_request(request((tid - 2) & 0xFF, flags=FLAG_SESSION | FLAG_DROP))
        core.handle_request(request((tid - 1) & 0xFF, frame(VDISK_READ, bytes(5))))
        core.read()                                 # кадр VDISK забрала служба VFS прошивки
        core.write(frame(VDISK_READ | 0x80, bytes(8)))
        core.handle_request(request(tid, frame(VDISK_READ, bytes(5)), room=CHUNK))
        core.read()
        assert not core.to_z80
        self.link.publish_state()
        self.resident_turns += 1


class Unzip4PluginZ80Tests(base.PluginZ80Tests):
    """Все сценарии UNZIP.WMF — на UNZIP4.WMF с Deflate на ESP; плюс свои: модули, DMA, RAR."""

    vfs = False                                     # изображать резидент VDAC4 VFS

    def setUp(self) -> None:
        self.firmware: EspFirmware | None = None    # тест может дать свою «прошивку» (кэш между запусками)
        self.board_options: dict = {}
        self.board: Board | None = None

    def tearDown(self) -> None:
        fw = self.firmware or (self.board.firmware if self.board else None)
        if fw is not None:
            fw.stop_app()

    def run_plugin(self, wc, archive_name: bytes, archive: bytes) -> z80.Z80Machine:
        machine = z80.Z80Machine()
        memory = machine.memory
        machine.set_memory_block(0x8000, CODE.read_bytes())
        memory[SYMBOLS["wc_wait_frame"]] = 0xC9      # кадровое ожидание не нужно (как в тестах UNZIP)
        memory[base.NAME_ADDRESS:base.NAME_ADDRESS + len(archive_name) + 1] = archive_name + b"\x00"
        machine.hl = len(archive) & 0xFFFF
        machine.de = len(archive) >> 16
        machine.bc = base.NAME_ADDRESS
        machine.ix = base.PANEL_ADDRESS
        machine.sp = base.STACK_ADDRESS
        base.put16(memory, base.STACK_ADDRESS, RETURN_SENTINEL)
        machine.pc = 0x8000
        firmware = self.firmware or EspFirmware()
        firmware.expected = dict(wc.esp_modules)
        board = Board(machine, firmware, vfs=self.vfs, **self.board_options)
        self.board = board
        for address in (WC_API, RETURN_SENTINEL, TRAP):
            machine.set_breakpoint(address)

        for _ in range(400000):
            machine.ticks_to_stop = 10_000_000
            event = machine.run()
            if not event & BREAKPOINT_HIT:
                continue                            # кончились такты или кадр — дальше
            if machine.pc == WC_API:
                api = machine.a
                if api == 0:
                    board.mngc_pl(machine.alt_a)
                    machine.f = 0x40
                    base.VirtualWC.return_from_call(machine)
                    continue
                board.map_c000(SCREEN_PHYS)        # функции WC ставят в #C000 своё
                if board.vfs and api in FILE_APIS:
                    board.resident_io()
                wc.handle(machine)
                continue
            if machine.pc == RETURN_SENTINEL:
                break
            if machine.pc == TRAP:
                self.fail("код исполнен в чужой странице (RST 0 «экрана WC» в #C000)")
            self.fail(f"неожиданный breakpoint #{machine.pc:04X}")
        else:
            self.fail(f"превышен лимит Z80, PC=#{machine.pc:04X}")
        # Общее для всех сценариев: приложение ESP снято, кадров ему без приложения не было,
        # во время вызовов WC ESP не держала для плагина недочитанных данных.
        self.assertFalse(firmware.running, "приложение ESP не остановлено в конце")
        self.assertEqual(firmware.app_frames_while_stopped, 0)
        self.assertEqual(board.pending_at_wc, 0)
        if board.link.alive and firmware.inputs:
            self.assertLessEqual(max(firmware.inputs), 1024)
        return machine

    # Тот же сценарий, что в UNZIP.WMF, но заголовок окна свой: «ZIP unpacker ESP32».
    def test_recursive_extraction_and_progress(self) -> None:
        archive_path, expected = base.make_archive()
        archive = archive_path.read_bytes()
        archive_name = b"TEST.ZIP"
        legitimate_tmp = (b"WCUZ0000.TMP",)
        wc = Unzip4WC(archive_name, archive, initial_files={legitimate_tmp: b"legitimate user TMP file"})
        machine = self.run_plugin(wc, archive_name, archive)

        self.assertEqual(machine.a, 3)
        self.assertEqual(machine.ix, base.PANEL_ADDRESS)
        self.assertFalse(wc.window_open)
        self.assertEqual(wc.window_descriptor[0], 0x81)
        self.assertEqual(wc.window_title, b"\x0e\x09 ZIP unpacker ESP32 ")
        self.assertTrue(wc.window_restored)
        for name, data in expected.items():
            self.assertEqual(wc.files[self.encoded_path(name)], data, name)
        self.assertEqual(wc.files[(archive_name,)], archive)
        self.assertEqual(wc.files[legitimate_tmp], b"legitimate user TMP file")
        self.assert_no_temporary_files(wc)
        lines = [text.rstrip() for _, _, text in wc.prints]
        self.assertTrue(any(line.strip().startswith(b"100%") for line in lines))
        self.assertTrue(any(line.startswith(b"unziping: done") for line in lines))
        if self.vfs:
            self.assertGreater(self.board.resident_turns, 0)

    # --- свои сценарии: ZIP ---------------------------------------------------------------------------
    @staticmethod
    def zip_of(entries: list[tuple[str, bytes]], compression: int = zipfile.ZIP_DEFLATED, level: int = 6) -> bytes:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=compression, compresslevel=level, allowZip64=False) as z:
            for name, data in entries:
                z.writestr(name, data)
        return stream.getvalue()

    def printed(self, wc) -> bytes:
        return b"\n".join(text for _, _, text in wc.prints)

    def test_module_goes_to_esp_once_and_then_from_cache(self) -> None:
        payload = b"VDAC4 " * 3000
        archive = self.zip_of([("A.TXT", payload)])
        self.firmware = EspFirmware()
        wc = Unzip4WC(b"A.ZIP", archive)
        self.assertEqual(self.run_plugin(wc, b"A.ZIP", archive).a, 3)
        fw = self.firmware
        self.assertEqual(wc.files[(b"A.TXT",)], payload)
        self.assertEqual(fw.cache["UNZIP4.ELF"][1], ZIP_ELF.read_bytes(), "ELF дошёл до ESP не байт в байт")
        self.assertEqual(fw.cache["UNZIP4.ELF"][0], MODULE_STAMP[0] | MODULE_STAMP[1] << 16, "метка — время файла")
        self.assertGreater(fw.puts, 0)
        self.assertEqual(fw.commands[0], CMD_APP_STOP, "сначала — снять прежнее приложение")
        self.assertEqual((fw.started, fw.stops), (["UNZIP4.ELF"], 1))
        self.assertNotIn("UNRAR4.ELF", fw.cache, "модуль RAR для ZIP не нужен")
        # Второй запуск: ELF уже в кэше ESP с той же меткой — не передаётся.
        fw.reset_counters()
        wc = Unzip4WC(b"A.ZIP", archive)
        self.assertEqual(self.run_plugin(wc, b"A.ZIP", archive).a, 3)
        self.assertEqual(fw.puts, 0)
        self.assertNotIn(CMD_MOD_PUT, fw.commands)
        self.assertEqual(wc.files[(b"A.TXT",)], payload)

    def test_missing_module_is_reported(self) -> None:
        archive = self.zip_of([("A.TXT", b"x" * 100)])
        wc = Unzip4WC(b"A.ZIP", archive, esp_modules={"UNRAR4.ELF": RAR_ELF.read_bytes()})
        self.run_plugin(wc, b"A.ZIP", archive)
        self.assertIn(b"missing /wc/esp/UNZIP4.ELF", self.printed(wc))
        self.assertEqual(set(wc.files), {(b"A.ZIP",)})

    def test_big_mixed_files_go_through_dma(self) -> None:
        rnd = random.Random(4)
        text = b" ".join(rnd.choice([b"Wild", b"Commander", b"VDAC4", b"ESP32", b"Tang"]) for _ in range(60000))
        entries = [("TEXT.TXT", text), ("RANDOM.BIN", rnd.randbytes(70000)), ("ZEROS.BIN", bytes(250000)),
                   ("DIR/MIX.BIN", text[:30000] + rnd.randbytes(20000) + bytes(30000))]
        archive = self.zip_of(entries, level=9)
        wc = Unzip4WC(b"BIG.ZIP", archive)
        machine = self.run_plugin(wc, b"BIG.ZIP", archive)
        self.assertEqual(machine.a, 3)
        for name, data in entries:
            self.assertEqual(wc.files[self.encoded_path(name)], data, name)
        self.assert_no_temporary_files(wc)
        fw, core = self.board.firmware, self.board.link.core
        self.assertEqual(fw.max_reply, 3 + 504, "кадр ответа (8 + 504 байта) — один блок DMA")
        self.assertGreater(core.bulk_blocks, 100, "ответы ESP идут блоками DMA")
        self.assertEqual(core.bulk_bad, 0)
        self.assertGreater(core.put_blocks, 50, "сжатые данные к ESP идут блоками DMA")
        self.assertEqual(max(fw.inputs), 1024)

    def test_corrupt_deflate_stream_is_an_error_and_leaves_nothing(self) -> None:
        payload = b"Corrupted Deflate stream test. " * 400
        archive = bytearray(self.zip_of([("BAD.TXT", payload)]))
        start = 30 + len("BAD.TXT")
        archive[start] |= 0x06                     # тип блока 3 — такого в Deflate нет
        archive = bytes(archive)
        wc = Unzip4WC(b"BAD.ZIP", archive)
        self.run_plugin(wc, b"BAD.ZIP", archive)
        self.assertIn(b"invalid Deflate stream", self.printed(wc))
        self.assertNotIn((b"BAD.TXT",), wc.files)
        self.assert_no_temporary_files(wc)

    def test_crc_from_esp_is_checked(self) -> None:
        payload = b"CRC32 comes from the ESP. " * 300
        archive = bytearray(self.zip_of([("CRC.TXT", payload)]))
        archive[14] ^= 0x01                        # CRC32 в локальном заголовке
        central = archive.index(b"PK\x01\x02")
        archive[central + 16] ^= 0x01              # и в центральном каталоге
        archive = bytes(archive)
        wc = Unzip4WC(b"CRC.ZIP", archive)
        self.run_plugin(wc, b"CRC.ZIP", archive)
        self.assertIn(b"CRC32 mismatch", self.printed(wc))
        self.assertNotIn((b"CRC.TXT",), wc.files)
        self.assert_no_temporary_files(wc)

    def test_no_esp_board_says_so_and_writes_nothing(self) -> None:
        archive = self.zip_of([("A.TXT", b"no esp" * 100)])
        self.board_options = {"esp_alive": False}
        wc = Unzip4WC(b"A.ZIP", archive)
        self.run_plugin(wc, b"A.ZIP", archive)
        self.assertIn(b"ESP32 does not answer", self.printed(wc))
        self.assertEqual(set(wc.files), {(b"A.ZIP",)})

    def test_app_start_failure_is_reported(self) -> None:
        archive = self.zip_of([("A.TXT", b"start" * 100)])
        self.firmware = EspFirmware(start_fail=True)
        wc = Unzip4WC(b"A.ZIP", archive)
        self.run_plugin(wc, b"A.ZIP", archive)
        self.assertIn(b"cannot start ESP32 module", self.printed(wc))
        self.assertEqual(set(wc.files), {(b"A.ZIP",)})

    def test_board_test_archives(self) -> None:
        """Архивы проверки на плате (tools/make_board_test.py) — сначала здесь: те же байты."""
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import make_board_test
        finally:
            sys.path.pop(0)
        for archive_name, (archive, files) in make_board_test.archives().items():
            with self.subTest(archive=archive_name):
                wc = Unzip4WC(archive_name.encode(), archive)
                self.assertEqual(self.run_plugin(wc, archive_name.encode(), archive).a, 3)
                for name, data in files.items():
                    self.assertEqual(wc.files[self.encoded_path(name)], data, name)
                if archive_name.endswith(".ZIP"):
                    self.assertIn(self.encoded_path("DIR1/DIR2") if archive_name == "BOARD4.ZIP"
                                  else self.encoded_path("SDIR"), wc.directories)
                self.assert_no_temporary_files(wc)

    def test_board_test_rar_archives(self) -> None:
        """RAR-архивы проверки на плате (make_board_test.py, Rar.exe): те же файлы, что в BOARD4.ZIP."""
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import make_board_test
        finally:
            sys.path.pop(0)
        if not Path(make_board_test.RAR_EXE).exists():
            self.skipTest("нет Rar.exe")
        out = BUILD / "board_rar_test"
        files = make_board_test.archives()["BOARD4.ZIP"][1]
        for name, data in files.items():
            path = out / "src" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for path in make_board_test.rar_archives(out / "src", out):
            with self.subTest(archive=path.name):
                archive = path.read_bytes()
                wc = Unzip4WC(path.name.encode(), archive)
                self.assertEqual(self.run_plugin(wc, path.name.encode(), archive).a, 3, self.printed(wc)[-200:])
                for name, data in files.items():
                    self.assertEqual(wc.files[self.encoded_path(name)], data, name)
                self.assert_no_temporary_files(wc)

    # --- имена в разных кодировках -----------------------------------------------------------------
    @staticmethod
    def zip_raw(entries: list[tuple[bytes, bytes, int, bytes]]) -> bytes:
        """ZIP «руками»: имя — байты как есть. Запись: (имя, данные, флаги, блоки extra); сжатие Deflate,
        размеры в заголовке (без data descriptor). Так пишутся имена без флага UTF-8 (CP866, CP1251, UTF-8
        Linux/macOS) и блок #7075 — zipfile Python сам так не умеет."""
        import zlib
        out, central = bytearray(), bytearray()
        for name, data, flags, extra in entries:
            packer = zlib.compressobj(6, zlib.DEFLATED, -15)
            packed = packer.compress(data) + packer.flush()
            crc = zlib.crc32(data)
            offset = len(out)
            out += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, flags, 8, 0, 0x21, crc, len(packed), len(data),
                               len(name), len(extra)) + name + extra + packed
            central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flags, 8, 0, 0x21, crc, len(packed),
                                   len(data), len(name), len(extra), 0, 0, 0, 0, offset) + name + extra
        eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries), len(central), len(out), 0)
        return bytes(out + central + eocd)

    @staticmethod
    def unicode_path(utf8: bytes, header_name: bytes, crc_of: bytes | None = None) -> bytes:
        """Блок #7075 Info-ZIP: версия 1, CRC32 имени из заголовка (или crc_of — «чужого» имени), имя UTF-8."""
        import zlib
        body = struct.pack("<BI", 1, zlib.crc32(header_name if crc_of is None else crc_of)) + utf8
        return struct.pack("<HH", 0x7075, len(body)) + body

    def test_cyrillic_names_in_every_encoding(self) -> None:
        """Имя в архиве: UTF-8 с флагом и без (Linux), разложенный UTF-8 macOS, CP866 (Проводник, WinRAR),
        CP1251 (программы Windows), KOI8-R (Unix), украинские буквы и знаки, блок #7075 — в WC всегда
        правильный CP866."""
        import unicodedata
        utf8, nfd = (lambda s: s.encode("utf-8")), (lambda s: unicodedata.normalize("NFD", s).encode("utf-8"))
        cases = [  # (имя в архиве, флаги, extra, ожидаемое имя в CP866)
            (utf8("Папка/Ёжик и йод.txt"), 0x800, b"", "Папка/Ёжик и йод.txt"),
            (utf8("Отчёт за год.txt"), 0, b"", "Отчёт за год.txt"),                      # Linux: без флага
            (nfd("Йошкар-Ола, ёлка и йогурт.txt"), 0, b"", "Йошкар-Ола, ёлка и йогурт.txt"),  # macOS
            ("Проверка CP866.txt".encode("cp866"), 0, b"", "Проверка CP866.txt"),
            ("раб.txt".encode("cp866"), 0, b"", "раб.txt"),     # байты как у знака UTF-8 U+0821 — это CP866
            ("ЁЛКИ ПАЛКИ.txt".encode("cp866"), 0, b"", "ЁЛКИ ПАЛКИ.txt"),
            ("Привет, мир.txt".encode("cp1251"), 0, b"", "Привет, мир.txt"),
            ("привет всем.txt".encode("cp1251"), 0, b"", "привет всем.txt"),   # строчные: «р..я» = #F0..#FF
            ("Документы/Ёлка.txt".encode("cp1251"), 0, b"", "Документы/Ёлка.txt"),
            ("ДОКУМЕНТ.TXT".encode("cp1251"), 0, b"", "ДОКУМЕНТ.TXT"),             # одни заглавные
            ("дед.txt".encode("cp1251"), 0, b"", "дед.txt"),                       # одни «а..п»
            # KOI8-R (архивы Unix): mythos.zip на плате 29.11.2026 — «пТЗБОЙЪБГЙС РБНСФЙ.pdf»
            ("ZX05/doc/Организация памяти.pdf".encode("koi8_r"), 0, b"", "ZX05/doc/Организация памяти.pdf"),
            ("документ в кои.txt".encode("koi8_r"), 0, b"", "документ в кои.txt"),  # одни строчные
            ("ЧИТАЙ МЕНЯ.TXT".encode("koi8_r"), 0, b"", "ЧИТАЙ МЕНЯ.TXT"),
            (utf8("Їжак і Ґанок №5 — тест.txt"), 0x800, b"", "Їжак i Ганок №5 - тест.txt"),
            (utf8("Їжак і Ґанок №6.txt"), 0, b"", "Їжак i Ганок №6.txt"),       # без флага — тоже UTF-8
            (b"????.txt", 0, self.unicode_path(utf8("Тест.txt"), b"????.txt"), "Тест.txt"),          # WinZip
            (b"Data.txt", 0, self.unicode_path(utf8("Чужое.txt"), b"Data.txt", b"x"), "Data.txt"),  # CRC не та
            (utf8("Смайл 😀.txt"), 0x800, b"", "Смайл _.txt"),
        ]
        entries = [(name, f"Файл {i}\r\n".encode("cp866") * (i + 3), flags, extra)
                   for i, (name, flags, extra, _) in enumerate(cases)]
        archive = self.zip_raw(entries)
        wc = Unzip4WC(b"NAMES.ZIP", archive)
        self.assertEqual(self.run_plugin(wc, b"NAMES.ZIP", archive).a, 3, self.printed(wc)[-300:])
        for (_, data, _, _), (raw, _, _, expected) in zip(entries, cases):
            self.assertEqual(wc.files.get(self.encoded_path(expected)), data,
                             f"{raw!r} → {expected}; есть: {sorted(wc.files)}")
        self.assertIn(self.encoded_path("Папка"), wc.directories)
        self.assertIn(self.encoded_path("Документы"), wc.directories)
        self.assertIn(self.encoded_path("ZX05/doc"), wc.directories)
        self.assert_no_temporary_files(wc)

    def test_utf8_flag_on_cp866_name_falls_back(self) -> None:
        """Флаг UTF-8 при имени в CP866 (ошибка архиватора): имя не «плохое», а в CP866."""
        archive = self.zip_raw([("Флаг врёт.txt".encode("cp866"), b"data" * 10, 0x800, b"")])
        wc = Unzip4WC(b"FLAG.ZIP", archive)
        self.assertEqual(self.run_plugin(wc, b"FLAG.ZIP", archive).a, 3, self.printed(wc)[-300:])
        self.assertEqual(wc.files[self.encoded_path("Флаг врёт.txt")], b"data" * 10)

    def test_esp_lost_mid_stream_leaves_no_partial_file(self) -> None:
        archive = self.zip_of([("BIG.BIN", random.Random(9).randbytes(40000))], level=1)
        self.firmware = EspFirmware(die_after_pumps=20)
        wc = Unzip4WC(b"A.ZIP", archive)
        self.run_plugin(wc, b"A.ZIP", archive)
        self.assertIn(b"ESP32 does not answer", self.printed(wc))
        self.assertNotIn((b"BIG.BIN",), wc.files)
        self.assert_no_temporary_files(wc)

    # --- свои сценарии: RAR ---------------------------------------------------------------------------
    rar_files: dict[str, bytes] | None = None

    def rar_archive(self, name: str, *options: str) -> bytes:
        if not Path(unrar_host.RAR_EXE).exists():
            self.skipTest("нет Rar.exe")
        work = unrar_host.WORK
        if Unzip4PluginZ80Tests.rar_files is None:
            work.mkdir(parents=True, exist_ok=True)
            Unzip4PluginZ80Tests.rar_files = unrar_host.make_tree(work / "src_z80")
        return unrar_host.rar(work / "src_z80", work / name, *options)

    def check_rar(self, wc, archive_name: bytes, archive: bytes, skip: set[str] = frozenset()) -> None:
        machine = self.run_plugin(wc, archive_name, archive)
        self.assertEqual(machine.a, 3, self.printed(wc)[-300:])
        for name, data in self.rar_files.items():
            if name in skip:
                continue
            self.assertIn(self.encoded_path(name), wc.files, name)
            self.assertEqual(wc.files[self.encoded_path(name)], data, name)
        self.assertIn(self.encoded_path("EMPTYDIR"), wc.directories)
        self.assertIn(self.encoded_path("DIR1/DIR2"), wc.directories)
        self.assert_no_temporary_files(wc)
        self.assertEqual(wc.window_title, b"\x0e\x09 RAR unpacker ESP32 ")

    def test_rar_formats(self) -> None:
        for name, opts in (("z4m3", ["-ma4", "-m3"]), ("z4m5s", ["-ma4", "-m5", "-s", "-mct+"]),
                           ("z4m0", ["-ma4", "-m0"]), ("z5m3", ["-ma5", "-m3"]), ("z5m5s", ["-ma5", "-m5", "-s"])):
            with self.subTest(case=name):
                archive = self.rar_archive(name + ".rar", *opts)
                wc = Unzip4WC(b"ARC.RAR", archive)
                self.check_rar(wc, b"ARC.RAR", archive)
                self.assertEqual(self.board.firmware.started, ["UNRAR4.ELF"])
                self.assertLessEqual(self.board.firmware.max_reply, 3 + 504)

    def test_rar_far_references_take_two_passes(self) -> None:
        """Словарь файла больше памяти ESP: «PSRAM» стенда 1,65 МБ, окну досталось 432 КиБ, а повтор в FAR.BIN —
        на 500 КБ назад. ESP просит SEEK, плагин перематывает архив (FENTRY, GFILE, LOADNONE 128 + остаток),
        второй проход отдаёт файл верным. Первая запись (случайные 70 КБ) — чтобы перемотка шла через секторы."""
        if not Path(unrar_host.RAR_EXE).exists():
            self.skipTest("нет Rar.exe")
        files = {"A.BIN": random.Random(10).randbytes(70_000),
                 "FAR.BIN": unrar_host.far_file(11, 200_000, 300_000, 20_000)}
        root = unrar_host.WORK / "far_z80"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        for name, data in files.items():
            (root / name).write_bytes(data)
        archive = unrar_host.rar(root, unrar_host.WORK / "far_z80.rar", "-ma5", "-m3", "-md1m")
        dll = rar_dll()
        dll.u_set_mem_limit(1_650_000)
        try:
            wc = Unzip4WC(b"ARC.RAR", archive)
            machine = self.run_plugin(wc, b"ARC.RAR", archive)
        finally:
            dll.u_set_mem_limit(0)
        self.assertEqual(machine.a, 3, self.printed(wc)[-300:])
        for name, data in files.items():
            self.assertEqual(wc.files[self.encoded_path(name)], data, name)
        self.assertGreater(wc.load_none_sectors, 128)    # перемотка дошла до данных FAR.BIN за A.BIN
        self.assert_no_temporary_files(wc)

    def test_rar_existing_file_no_skips_it_in_solid_archive(self) -> None:
        archive = self.rar_archive("z5s_no.rar", "-ma5", "-m3", "-s")
        old = b"old text"
        wc = Unzip4WC(b"ARC.RAR", archive, initial_files={(b"TEXT.TXT",): old}, keys=b"n")
        self.check_rar(wc, b"ARC.RAR", archive, skip={"TEXT.TXT"})
        self.assertEqual(wc.files[(b"TEXT.TXT",)], old)
        self.assertEqual(wc.replace_prompts, 1)

    def test_rar_existing_file_yes_replaces_it(self) -> None:
        archive = self.rar_archive("z4_yes.rar", "-ma4", "-m3")
        wc = Unzip4WC(b"ARC.RAR", archive, initial_files={(b"RANDOM.BIN",): b"old"}, keys=b"y")
        self.check_rar(wc, b"ARC.RAR", archive)

    def test_rar_encrypted_is_reported(self) -> None:
        for name, opts in (("enc_files.rar", ["-ma5", "-pSECRET"]), ("enc_head.rar", ["-ma4", "-hpSECRET"])):
            with self.subTest(case=name):
                archive = self.rar_archive(name, *opts)
                wc = Unzip4WC(b"ARC.RAR", archive)
                self.run_plugin(wc, b"ARC.RAR", archive)
                self.assertIn(b"encrypted archive is unsupported", self.printed(wc))
                self.assert_no_temporary_files(wc)

    def test_rar_corrupt_data_is_an_error_and_leaves_nothing(self) -> None:
        archive = bytearray(self.rar_archive("z4_bad.rar", "-ma4", "-m3"))
        pos = archive.index(b"TEXT.TXT") + 200
        archive[pos] ^= 0x55
        wc = Unzip4WC(b"ARC.RAR", bytes(archive))
        self.run_plugin(wc, b"ARC.RAR", bytes(archive))
        text = self.printed(wc)
        self.assertTrue(b"CRC32 mismatch" in text or b"invalid RAR data" in text, text[-200:])
        self.assertNotIn((b"TEXT.TXT",), wc.files)
        self.assert_no_temporary_files(wc)

    def test_rar_blake2_hash_is_checked(self) -> None:
        """RAR 5.0 с ключом -htb: файлы проверяет хэш BLAKE2sp (на ESP); испорчен — ошибка, файла нет."""
        archive = self.rar_archive("z5_blake.rar", "-ma5", "-m3", "-htb")
        wc = Unzip4WC(b"ARC.RAR", archive)
        self.check_rar(wc, b"ARC.RAR", archive)
        broken = bytearray(archive)
        broken[broken.index(b"TEXT.TXT") + 300] ^= 0x21
        wc = Unzip4WC(b"ARC.RAR", bytes(broken))
        self.run_plugin(wc, b"ARC.RAR", bytes(broken))
        text = self.printed(wc)
        self.assertTrue(b"CRC32 mismatch" in text or b"invalid RAR data" in text, text[-200:])
        self.assertNotIn((b"TEXT.TXT",), wc.files)
        self.assert_no_temporary_files(wc)

    def test_rar_escape_while_esp_is_busy(self) -> None:
        """Пропуск большого файла непрерывного архива ESP считает «вхолостую» — долго; Esc отменяет."""
        archive = self.rar_archive("z5_esc.rar", "-ma5", "-m5", "-s")
        wc = Unzip4WC(b"ARC.RAR", archive, escape_after=3,
                      initial_files={(b"ZEROS.BIN",): b"old", (b"TEXT.TXT",): b"old"}, keys=b"nn")
        machine = self.run_plugin(wc, b"ARC.RAR", archive)
        self.assertGreaterEqual(wc.escape_polls, 3)
        self.assertNotIn(b"ERROR:", self.printed(wc), "отмену пользователь видел сам — без сообщения")
        self.assert_no_temporary_files(wc)
        self.assertLess(len(wc.files), 8, "после Esc распаковка не продолжалась")

    def test_rar_missing_module_is_reported(self) -> None:
        archive = self.rar_archive("z4_mod.rar", "-ma4", "-m3")
        wc = Unzip4WC(b"ARC.RAR", archive, esp_modules={"UNZIP4.ELF": ZIP_ELF.read_bytes()})
        self.run_plugin(wc, b"ARC.RAR", archive)
        self.assertIn(b"missing /wc/esp/UNRAR4.ELF", self.printed(wc))

    def test_zip_then_rar_each_module_delivered_once(self) -> None:
        self.firmware = EspFirmware()
        fw = self.firmware
        zip_archive = self.zip_of([("Z.TXT", b"zip" * 1000)])
        rar_archive = self.rar_archive("z5_once.rar", "-ma5", "-m3")
        for archive_name, archive in ((b"A.ZIP", zip_archive), (b"B.RAR", rar_archive),
                                      (b"A.ZIP", zip_archive), (b"B.RAR", rar_archive)):
            wc = Unzip4WC(archive_name, archive)
            self.run_plugin(wc, archive_name, archive)
        self.assertEqual(fw.started, ["UNZIP4.ELF", "UNRAR4.ELF", "UNZIP4.ELF", "UNRAR4.ELF"])
        elf_puts = (len(ZIP_ELF.read_bytes()) + 511) // 512 + (len(RAR_ELF.read_bytes()) + 511) // 512
        self.assertEqual(fw.puts, elf_puts, "каждый модуль передан один раз")


class Unzip4VfsPluginZ80Tests(Unzip4PluginZ80Tests):
    """То же, но SD2 — карта Tang или флешка ESP через VDAC4 VFS: резидент ходит к той же ESP."""

    vfs = True


if __name__ == "__main__":
    unittest.main()
