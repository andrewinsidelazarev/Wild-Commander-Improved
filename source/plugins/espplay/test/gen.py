"""Make the sound files the tests use (ffmpeg with libmp3lame, libvorbis,
flac, aac) in test/work; a file already there is kept.

Exit code 2 when ffmpeg is not found: the caller skips the tests."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
LAVFI = ["-f", "lavfi", "-i"]
MP3 = [
    ("cbr128.mp3", "sine=frequency=440:duration=95", ["-ac", "2", "-ar", "44100", "-b:a", "128k", "-write_xing", "0"]),
    ("noise128.mp3", "anoisesrc=d=95:c=pink:a=0.3", ["-ac", "2", "-ar", "44100", "-b:a", "128k", "-write_xing", "0"]),
    ("vbr.mp3", "sine=frequency=330:duration=200", ["-ac", "2", "-ar", "44100", "-q:a", "2"]),
    ("mono22.mp3", "sine=frequency=550:duration=40", ["-ac", "1", "-ar", "22050", "-b:a", "32k", "-write_xing", "0"]),
    ("cbr320.mp3", "sine=frequency=550:duration=30", ["-ac", "2", "-ar", "48000", "-b:a", "320k", "-write_xing", "0"]),
]
OTHER = [
    ("s16.wav", ["-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le"]),
    ("s48.flac", ["-ac", "2", "-ar", "48000", "-c:a", "flac"]),
    ("s44.ogg", ["-ac", "2", "-ar", "44100", "-c:a", "libvorbis", "-q:a", "3"]),
    ("s44.aac", ["-ac", "2", "-ar", "44100", "-c:a", "aac", "-b:a", "128k", "-f", "adts"]),
    ("s44.m4a", ["-ac", "2", "-ar", "44100", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]),
]


def ffmpeg(out, args):
    path = os.path.join(WORK, out)
    if os.path.exists(path):
        return
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y"] + args + [path], check=True)


def main():
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found: the ESPPLAY tests need it for their sound files")
        return 2
    os.makedirs(WORK, exist_ok=True)
    for out, src, opts in MP3:
        ffmpeg(out, LAVFI + [src] + opts + ["-c:a", "libmp3lame", "-id3v2_version", "0"])
    cover = os.path.join(WORK, "cover.jpg")
    if not os.path.exists(cover):
        with open(cover, "wb") as f:
            f.write(os.urandom(300000))
    for out, opts in OTHER:
        ffmpeg(out, LAVFI + ["sine=frequency=440:duration=20"] + opts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
