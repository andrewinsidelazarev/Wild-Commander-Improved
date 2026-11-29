"""Приложение ESP UNZIP4.ELF (esp/main/app.c) на ПК: стенд tests/esp_host.c, потоки — zlib.

Каждый случай: сырой Deflate (zlib, wbits −15) разными уровнями и стратегиями, за ним «чужие» байты,
как в ZIP с data descriptor, — или ничего (ZIP с известным размером: Z80 за конец записи не читает, и
ESP не должна просить вход, когда поток уже весь у неё); куски входа 1, 7, 333 и 1024 байта; обычный режим и «вхолостую». Стенд проверяет данные,
CRC32, размер, хвост входа после конца потока и длину ответов (порция 248 — кадр ≤ 256 байт, 1000 — для WC с DMA).
Нужен clang (E:/zx/llvm/bin/clang.exe или CLANG).
"""
import os
import pathlib
import random
import subprocess
import unittest
import zlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / 'build' / 'esp_host'
CLANG = os.environ.get('CLANG', r'E:\zx\llvm\bin\clang.exe')
# zm_app.h — SDK приложений ESP из проекта VDAC4 (тот же, что берёт сборка esp/)
VDAC4_SDK = os.environ.get('VDAC4_SDK', r'E:\zx\Tang Nano 20k VDAC\VDAC4\ESP32 S3 Zero N8R8\Firmware\modules\sdk\include')


def deflate(data: bytes, level: int = 6, strategy: int = zlib.Z_DEFAULT_STRATEGY) -> bytes:
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 9, strategy)
    return c.compress(data) + c.flush()


def samples() -> dict[str, bytes]:
    rnd = random.Random(42)
    text = ' '.join(rnd.choice(['ZX', 'Spectrum', 'Evolution', 'Wild', 'Commander', 'VDAC4', 'плагин'.encode('cp866').decode('latin1')])
                    for _ in range(40000)).encode('latin1')
    code = bytes(rnd.choice([0x3E, 0x21, 0xCD, 0xC9, 0x00, 0x18, 0xED, 0xB0]) for _ in range(70000))
    return {
        'empty': b'',
        'one': b'A',
        'text': text,
        'zeros_300k': bytes(300000),
        'random_100k': rnd.randbytes(100000),
        'code': code,
        'mixed': text[:50000] + rnd.randbytes(30000) + bytes(40000) + code[:20000],
    }


class EspAppTest(unittest.TestCase):
    exe: pathlib.Path

    @classmethod
    def setUpClass(cls) -> None:
        BUILD.mkdir(parents=True, exist_ok=True)
        cls.exe = BUILD / 'esp_host.exe'
        result = subprocess.run([CLANG, '-std=c11', '-O2', '-Wall', '-Wextra', '-Wno-unused-function',
                                 '-D_CRT_SECURE_NO_WARNINGS', '-I' + VDAC4_SDK,
                                 str(HERE / 'esp_host.c'), '-o', str(cls.exe)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise AssertionError('сборка стенда:\n' + result.stdout + result.stderr)

    def run_case(self, name: str, data: bytes, packed: bytes, chunk: int, discard: int, error: int = 0,
                 piece: int = 248, tail: bool = True) -> str:
        # за потоком — «чужие» байты, как в ZIP с data descriptor; tail=False — вход кончается ровно с потоком
        junk = b'PK\x07\x08' + bytes(range(40)) if tail else b''
        stream = BUILD / f'{name}.bin'
        expect = BUILD / f'{name}.exp'
        stream.write_bytes(packed + junk)
        expect.write_bytes(data)
        result = subprocess.run([str(self.exe), str(stream), str(expect), str(len(packed)), str(chunk),
                                 str(discard), str(piece), str(error)], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, f'{name}: {result.stdout}{result.stderr}')
        self.assertTrue(result.stdout.startswith('OK'), f'{name}: {result.stdout}')
        return result.stdout

    def test_streams(self) -> None:
        strategies = [(zlib.Z_DEFAULT_STRATEGY, 'default'), (zlib.Z_FILTERED, 'filtered'),
                      (zlib.Z_HUFFMAN_ONLY, 'huffman'), (zlib.Z_RLE, 'rle'), (zlib.Z_FIXED, 'fixed')]
        for sname, data in samples().items():
            for level in (0, 1, 6, 9):
                for strategy, stname in strategies:
                    packed = deflate(data, level, strategy)
                    for chunk in (1024, 333) if len(data) > 20000 else (1, 7, 1024):
                        for discard in (0, 1):
                            for tail in (True, False):
                                piece = 1000 if chunk == 333 else 248   # 1000 — плагин WC с DMA
                                with self.subTest(sample=sname, level=level, strategy=stname, chunk=chunk,
                                                  discard=discard, tail=tail):
                                    self.run_case(f'{sname}_{level}_{stname}_{chunk}_{discard}_{int(tail)}', data,
                                                  packed, chunk, discard, piece=piece, tail=tail)

    def test_corrupt(self) -> None:
        data = samples()['text']
        packed = bytearray(deflate(data, 6))
        packed[0] |= 0x06                       # тип блока 3 — такого нет
        self.run_case('corrupt', data, bytes(packed), 1024, 0, error=1)


if __name__ == '__main__':
    unittest.main()
