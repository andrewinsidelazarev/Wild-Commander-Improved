"""GSPLAYER (Sound Player) KOSHI из исходника в WC Improved.

- Заголовок: формат #10 (у KOSHI #12 / #13), версия, расширения.
- 0.998: в начале работы GS получает мягкий сброс (#F3), после аппаратного
  сброса NGS (OUT #33,#80) две паузы HALT.
- Проверка SD на NGS (DEVCHE): WC Improved не читает флаги +61/+62 заголовка
  #13 KOSHI, поэтому MOD / WAV / MP3 с SD на NGS (тип устройства 2 в +29
  дескриптора файла в IX) плагин не играет сам, как до 0.997; MIDI / DMM и с
  другого устройства идут дальше. Исполняется собранный код от входа PLUGIN;
  вызовы WC через #6006 — заглушка RET.

    test_gsplayer.py --out Build      (GSPLAYER.WMF и GSPLAYER.sym сборки)
"""
import argparse
import re
import sys
import unittest
from pathlib import Path

import z80

VERSION = b'0.998'
BINAR, CODOFF = 0x200, 0x8000
CALLER, DESC, STACK = 0x7000, 0x7100, 0x5F00
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
OUT = Path('Build')


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


class GsPlayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wmf = (OUT / 'GSPLAYER.WMF').read_bytes()
        cls.sym = symbols(OUT / 'GSPLAYER.sym')

    def test_header(self):
        w = self.wmf
        self.assertEqual(w[16:32], b'WildCommanderMDL')
        self.assertEqual(w[32], 0x10)
        self.assertEqual(w[0x40:0x58], b'MODWAVMP3MIDDMMMWMMWKMFM')
        self.assertIn(b'Sound Player v' + VERSION, w[0x80:0xD0])

    def code(self, label, n):
        a = self.sym[label] - CODOFF + BINAR
        return self.wmf[a:a + n]

    def test_gs_resets(self):
        snd = self.sym['SNDCOM']
        self.assertEqual(self.code('GLOBAL_INITS', 5), bytes((0x3E, 0xF3, 0xCD, snd & 255, snd >> 8)))
        self.assertEqual(self.code('GSFET', 6), bytes((0x3E, 0x80, 0xD3, 0x33, 0x76, 0x76)))

    def run_plugin(self, ext, device):
        """PLUGIN with extension number ext, file on device type device: where it stops."""
        s = self.sym
        cpu = z80.Z80Machine()
        cpu.set_memory_block(CODOFF, self.wmf[BINAR:BINAR + 0x4000])
        cpu.set_memory_block(0x6006, b'\xC9')                  # WLD: RET
        cpu.set_memory_block(DESC + 29, bytes((device,)))
        # LD A,ext : EX AF,AF' : LD IX,DESC : CALL PLUGIN
        cpu.set_memory_block(CALLER, bytes((0x3E, ext, 0x08, 0xDD, 0x21, DESC & 255, DESC >> 8,
                                            0xCD, s['PLUGIN'] & 255, s['PLUGIN'] >> 8)))
        stops = {CALLER + 10: 'return', s['DEVCHE']: 'devche', s['MIDIMUZ']: 'midi',
                 s['DMMMUZ']: 'dmm', s['GSFET']: 'gs', s['GLOBAL_INITS']: 'gs', s['NOGS']: 'gs'}
        for a in stops:
            cpu.set_breakpoint(a)
        cpu.pc, cpu.sp = CALLER, STACK
        seen = []
        for _ in range(50):
            cpu.ticks_to_stop = 100000
            cpu.run()
            if cpu.pc in stops:
                seen.append(stops[cpu.pc])
                if stops[cpu.pc] != 'devche':
                    return seen, cpu.f & 0x40
                cpu.clear_breakpoint(cpu.pc)
        self.fail(f'Z80 did not stop, PC=#{cpu.pc:04X}')

    def test_mod_wav_mp3_not_from_sd_on_ngs(self):
        for ext in (0, 1, 2):
            with self.subTest(ext=ext):
                self.assertEqual(self.run_plugin(ext, 2), (['devche', 'return'], 0x40))

    def test_mod_wav_mp3_from_other_devices(self):
        for ext in (0, 1, 2):
            for device in (0, 1, 3):
                with self.subTest(ext=ext, device=device):
                    self.assertEqual(self.run_plugin(ext, device)[0], ['devche', 'gs'])

    def test_midi_dmm_any_device(self):
        self.assertEqual(self.run_plugin(3, 2)[0], ['midi'])
        self.assertEqual(self.run_plugin(4, 2)[0], ['dmm'])


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)
