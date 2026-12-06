"""tools/install_menu_runtime.py: строка MENU.WMF в [PLUGINS] wc.ini за FILE_CR.WMF.

Установщик правит только раздел [PLUGINS], имена сравнивает целиком, прочие
строки оставляет как были; при отказе wc.ini не меняется.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
TOOL = ROOT / 'tools' / 'install_menu_runtime.py'
PLUGIN = HERE.parent / 'build' / 'MENU.WMF'


def fake_wmf(kind):
    data = bytearray(512)
    data[16:32] = b'WildCommanderMDL'
    data[197] = kind
    return bytes(data)


class Installer(unittest.TestCase):
    def setUp(self):
        if not PLUGIN.exists():
            raise unittest.SkipTest('нет build/MENU.WMF: сначала build.ps1 плагина')
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, ini, file_cr=0x03):
        (self.dir / 'wc.ini').write_bytes(ini)
        (self.dir / 'FILE_CR.WMF').write_bytes(fake_wmf(file_cr))
        r = subprocess.run([sys.executable, '-B', str(TOOL), '--plugin', str(PLUGIN),
                            '--wc-dir', str(self.dir)], capture_output=True)
        return r.returncode, (self.dir / 'wc.ini').read_bytes()

    def test_after_file_cr_idempotent_any_newline(self):
        for nl in (b'\r', b'\n', b'\r\n'):
            with self.subTest(nl=nl):
                ini = nl.join([b'Wild Commander v1.11i', b'[PLUGINS]', b'PLM.WMF',
                               b'FILE_CR.WMF', b';MENU.WMF', b'FIND.WMF', b'[LPANEL]', b''])
                rc, once = self.install(ini)
                self.assertEqual(rc, 0)
                self.assertIn(nl.join([b'FILE_CR.WMF', b'MENU.WMF', b'FIND.WMF']), once)
                self.assertNotIn(b';MENU.WMF', once)
                rc, twice = self.install(once)
                self.assertEqual((rc, twice), (0, once))
                self.assertEqual((self.dir / 'MENU.WMF').read_bytes(), PLUGIN.read_bytes())

    def test_anchor_only_in_plugins(self):
        ini = b'Foreign\r[PLUGINS]\rPLM.WMF\r[OTHER]\rFILE_CR.WMF\r'
        rc, out = self.install(ini)
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, ini, 'при отказе wc.ini не меняется')

    def test_whole_names_only(self):
        ini = (b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF.extra\r'
               b'MENU.WMF.backup\rFILE_CR.WMF -x=1; comment\r[OTHER]\r;MENU.WMF note\r'
               b'MENU.WMF\r')
        rc, out = self.install(ini)
        self.assertEqual(rc, 0)
        self.assertEqual(out, b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF.extra\r'
                              b'MENU.WMF.backup\rFILE_CR.WMF -x=1; comment\rMENU.WMF\r'
                              b'[OTHER]\r;MENU.WMF note\rMENU.WMF\r')

    def test_anchor_last_line_without_newline(self):
        rc, out = self.install(b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF')
        self.assertEqual(rc, 0)
        self.assertEqual(out, b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF\rMENU.WMF\r')

    def test_refusals_keep_ini(self):
        cases = [
            (b'Foreign data\r', 0x03),                                   # нет [PLUGINS]
            (b'[PLUGINS]\rPLM.WMF\r', 0x03),                              # нет FILE_CR.WMF
            (b'[PLUGINS]\rPLM.WMF\rFILE_CR.WMF\r[PLUGINS]\rX.WMF\r', 0x03),  # два раздела
            (b'[PLUGINS]\rFILE_CR.WMF\rPLM.WMF\r', 0x03),                 # выше PLM.WMF
            (b'[PLUGINS]\rPLM.WMF\rFILE_CR.WMF\r', 0x11),                 # FILE_CR ещё с F2
        ]
        for ini, kind in cases:
            with self.subTest(ini=ini, kind=kind):
                rc, out = self.install(ini, file_cr=kind)
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, ini)


if __name__ == '__main__':
    unittest.main()
