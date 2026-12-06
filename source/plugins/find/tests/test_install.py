"""tools/install_find_runtime.py: строка FIND.WMF в [PLUGINS] wc.ini за FILE_CR.WMF.

Установщик правит только раздел [PLUGINS], имена сравнивает целиком, прочие
строки оставляет как были; при отказе wc.ini не меняется.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
TOOL = Path(os.environ.get('FIND_INSTALLER', ROOT / 'tools' / 'install_find_runtime.py'))
PLUGIN = HERE.parent / 'build' / 'FIND.WMF'


class Installer(unittest.TestCase):
    def setUp(self):
        if not PLUGIN.exists():
            raise unittest.SkipTest('нет build/FIND.WMF: сначала build.ps1 плагина')
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, ini):
        (self.dir / 'wc.ini').write_bytes(ini)
        r = subprocess.run([sys.executable, '-B', str(TOOL), '--plugin', str(PLUGIN),
                            '--wc-dir', str(self.dir)], capture_output=True)
        return r.returncode, (self.dir / 'wc.ini').read_bytes()

    def test_after_file_cr_idempotent_any_newline(self):
        for nl in (b'\r', b'\n', b'\r\n'):
            with self.subTest(nl=nl):
                ini = nl.join([b'Wild Commander v1.11i', b'[PLUGINS]', b'PLM.WMF',
                               b'FILE_CR.WMF', b';FIND.WMF', b'MENU.WMF', b'[LPANEL]', b''])
                rc, once = self.install(ini)
                self.assertEqual(rc, 0)
                self.assertIn(nl.join([b'FILE_CR.WMF', b'FIND.WMF', b'MENU.WMF']), once)
                self.assertNotIn(b';FIND.WMF', once)
                rc, twice = self.install(once)
                self.assertEqual((rc, twice), (0, once))
                self.assertEqual((self.dir / 'FIND.WMF').read_bytes(), PLUGIN.read_bytes())

    def test_anchor_only_in_plugins(self):
        ini = b'Foreign\r[PLUGINS]\rPLM.WMF\r[OTHER]\rFILE_CR.WMF\r'
        rc, out = self.install(ini)
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, ini, 'при отказе wc.ini не меняется')

    def test_whole_names_only(self):
        ini = (b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF.extra\r'
               b'FIND.WMF.backup\rFILE_CR.WMF -x=1; comment\r[OTHER]\r;FIND.WMF note\r'
               b'FIND.WMF\r')
        rc, out = self.install(ini)
        self.assertEqual(rc, 0)
        self.assertEqual(out, b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF.extra\r'
                              b'FIND.WMF.backup\rFILE_CR.WMF -x=1; comment\rFIND.WMF\r'
                              b'[OTHER]\r;FIND.WMF note\rFIND.WMF\r')

    def test_anchor_last_line_without_newline(self):
        rc, out = self.install(b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF')
        self.assertEqual(rc, 0)
        self.assertEqual(out, b'Wild Commander v1.11i\r[PLUGINS]\rPLM.WMF\rFILE_CR.WMF\rFIND.WMF\r')

    def test_refusals_keep_ini(self):
        cases = [
            b'Foreign data\r',                                   # нет [PLUGINS]
            b'[PLUGINS]\rPLM.WMF\r',                              # нет FILE_CR.WMF
            b'[PLUGINS]\rPLM.WMF\rFILE_CR.WMF\r[PLUGINS]\rX.WMF\r',  # два раздела
            b'[PLUGINS]\rFILE_CR.WMF\rPLM.WMF\r',                 # выше PLM.WMF
        ]
        for ini in cases:
            with self.subTest(ini=ini):
                rc, out = self.install(ini)
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, ini)


if __name__ == '__main__':
    unittest.main()
