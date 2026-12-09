"""All the ESPPLAY tests: the sound files (gen.py), then tags, player, play
lists and the analyzer, each a run of build/ESPPLAY.WMF on the Z80 against
the models of WC (wcsim.py) and of the ESP32 (espsim.py).

Exit code: 0 passed, 1 failed, 2 skipped (no ffmpeg or no mutagen)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WMF = os.path.join(HERE, "..", "build", "ESPPLAY.WMF")


def main():
    try:
        import mutagen  # noqa: F401  (the tests build ID3 tags with it)
    except ImportError:
        print("ESPPLAY tests skipped: the python package mutagen is not installed")
        return 2
    r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "gen.py")])
    if r.returncode == 2:
        print("ESPPLAY tests skipped: ffmpeg not found")
        return 2
    if r.returncode:
        return 1
    failed = []
    for name in ("tags", "player", "playlist", "vis"):
        r = subprocess.run([sys.executable, "-B", name + ".py", WMF], cwd=HERE,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        bad = [l for l in r.stdout.splitlines() if l.startswith("FAIL")]
        print("%s %s" % ("ok  " if r.returncode == 0 else "FAIL", name))
        if r.returncode:
            print("\n".join(bad or r.stdout.splitlines()[-20:]))
            failed.append(name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
