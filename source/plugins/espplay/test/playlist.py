"""Play lists (.m3u, .m3u8, .pls): the entries opened by name (FENTRY + GFILE of
the WC model), played one after the other, keys, titles, encodings."""
import re
import struct
import sys

from common import t, done, raw, row
from espsim import EspSim

WMF = open(sys.argv[1], "rb").read()
wav = raw("s16.wav")            # 20 s, 44.1 kHz 16 bit stereo
mp3 = raw("cbr320.mp3")         # 30 s
flac = raw("s48.flac")
FAST = 2000000                  # plays a file out in a few frames

FILES = {
    "music/list/a.wav": wav,
    "music/list/sub/b.mp3": mp3,
    "music/c.flac": flac,
    "music/list/Тест.wav": wav,     # a Cyrillic name (CP866 as WC shows it)
}


def sim(text, name=b"list.m3u", **kw):
    a = dict(name=name, byte_rate=FAST, rate=44100, fmt_found=1, files=FILES, folder="music/list")
    a.update(kw)
    return EspSim(WMF, text, **a)


def streams(s):
    return [bytes(x[1]) for x in s.esp_streams]


# -- M3U: three entries, relative paths with '/', '\' and '..'
m3u = (b"#EXTM3U\r\n#EXTINF:20,Tone One\r\na.wav\r\n\r\n#EXTINF:30,Second\r\nsub\\b.mp3\r\n"
       b"../c.flac\r\n")
s = sim(m3u)
code = s.run()
t("M3U: the three files one after the other", streams(s) == [wav, mp3, flac], [len(x) for x in streams(s)])
t("M3U: START with the format of each entry", s.start_fmts == [1, 2, 4], s.start_fmts)
t("M3U: the list over -> the next file of the panel (2)", code == 2, code)
# the list itself is found by FENTRY too (READ_AT reads the file of the last FENTRY)
uniq = [p for i, p in enumerate(s.fentries) if p not in s.fentries[:i] and p != b"list.m3u"]
t("M3U: FENTRY with the paths of the list", uniq == [b"a.wav", b"sub\\b.mp3", b"../c.flac"], s.fentries)
t("M3U: the list read again by its own FENTRY before each entry",
  [p for p in s.fentries if p == b"list.m3u"] == [b"list.m3u"] * 4, s.fentries)

# the window of an entry: title of #EXTINF, the position in the list
s = sim(m3u, byte_rate=176400, keys={60: "esc"})
code = s.run(snap_at=(40,))
txt = s.snapshots[40]
t("M3U: the title of #EXTINF", "Tone One" in row(txt, "Title:"), row(txt, "Title:"))
t("M3U: the entry in File:", "a.wav" in row(txt, "File:"), row(txt, "File:"))
t("M3U: List: 1 / 3", "List: 1 / 3" in txt, txt)
t("M3U: Esc -> back to WC (0), AUDIO_STOP", code == 0 and s.cmds[-1] == 0x96, (code, s.cmds[-3:]))

# keys: Space = next entry, P = previous, at the first one: the first again
s = sim(m3u, byte_rate=176400, keys={40: "space", 90: "p", 140: "p", 190: "esc"})
code = s.run(snap_at=(70,))
t("M3U: Space -> the next entry", "List: 2 / 3" in s.snapshots[70], row(s.snapshots[70], "List"))
t("M3U: Space, P, P -> entries 1, 2, 1, 1", s.start_fmts == [1, 2, 1, 1], s.start_fmts)
t("M3U: then Esc -> WC (0)", code == 0, code)

# seek back in an entry: the stream rewound on the entry (FENTRY + GFILE again)
s = sim(m3u, byte_rate=176400, total=20 * 44100, bits=16, keys={60: "right", 80: "left", 200: "esc"})
s.run()
o, d = s.esp_streams[-1]
t("M3U: seek back in an entry: the entry's data from the offset", o is not None and bytes(d) == wav[o:o + len(d)] and len(d),
  (o, len(d)))
t("M3U: the entry opened again for it", s.fentries.count(b"a.wav") >= 2, s.fentries)

# missing files are skipped
s = sim(b"nothere.wav\na.wav\n")
code = s.run()
t("M3U: missing entries skipped", streams(s) == [wav] and code == 2, ([len(x) for x in streams(s)], code))

# -- radio: an address in the list, the ESP reads it
radio = b"#EXTINF:-1,Test FM\nhttp://radio.example:8000/stream.mp3\na.wav\n"
meta = {30: ("Test FM", "Artist - Song"), 120: ("Test FM", "Кино - Звезда")}
s = sim(radio, rate=44100, bitrate=128000, fmt_found=2, radio_meta=meta, keys={200: "space", 260: "esc"})
code = s.run(snap_at=(5, 60, 150))
t("radio: SET_URL with the address, then AUDIO_URL", s.urls == [b"http://radio.example:8000/stream.mp3"] and 0x98 in s.cmds,
  (s.urls, s.cmds[:6]))
t("radio: nothing pushed", s.esp_streams and not s.esp_streams[0][1], len(s.esp_streams[0][1]) if s.esp_streams else None)
t("radio: Connecting... at first", "Connecting" in s.snapshots[5], row(s.snapshots[5], "Conn"))
t("radio: the station in File:", "Test FM" in row(s.snapshots[60], "File:"), row(s.snapshots[60], "File:"))
t("radio: the title in Title:", "Artist - Song" in row(s.snapshots[60], "Title:"), row(s.snapshots[60], "Title:"))
t("radio: a new title (UTF-8 Cyrillic)", "Кино - Звезда" in row(s.snapshots[150], "Title:"), row(s.snapshots[150], "Title:"))
t("radio: Connecting gone", "Connecting" not in s.snapshots[60])
t("radio: no length", "--:--" in row(s.snapshots[150], " 00:"), row(s.snapshots[150], " 00:"))
t("radio: the time runs", "00:02" in row(s.snapshots[150], " 00:") or "00:01" in row(s.snapshots[150], " 00:"),
  row(s.snapshots[150], " 00:"))
t("radio: Space -> the next entry (a file)", s.start_fmts[-1:] == [1] and len(s.esp_streams) == 2, s.start_fmts)
t("radio: then Esc -> WC (0)", code == 0, code)

# -- no network: the one of /zifi/gopher.ini joined first
INI = (b"; karabas gopher settings\r\n[net]\r\nbackend = auto\r\n[zifi32]\r\nssid = Home Net\r\n"
       b"password=secret pass\r\nautoconnect=1\r\n[gopher]\r\nhome=gopher://x\r\n")
files = dict(FILES)
files["zifi/gopher.ini"] = INI
s = sim(radio, rate=44100, bitrate=128000, fmt_found=2, radio_meta=meta, net=0, wifi=("Home Net", "secret pass"),
        files=files, keys={100: "esc"})
code = s.run(snap_at=(60,))
t("Wi-Fi: joined with the network of gopher.ini", s.joins == [(b"Home Net", b"secret pass")], s.joins)
t("Wi-Fi: then the radio plays", "Artist - Song" in row(s.snapshots[60], "Title:"), row(s.snapshots[60], "Title:"))
t("Wi-Fi: the list entries still found (stream 0 back)", s.stream == 0 and code == 0, (s.stream, code))
s = sim(radio, net=2, files=files, keys={60: "esc"})
s.run()
t("Wi-Fi: connected already -> no join", s.joins == [], s.joins)
s = sim(radio, net=0, files=FILES, keys={60: "space", 120: "esc"})
code = s.run(snap_at=(50,))
t("Wi-Fi: no gopher.ini -> the radio says no stream", "No stream" in s.snapshots[50] and s.joins == [],
  (row(s.snapshots[50], "No stream"), s.joins))

# a dead address: the message, then the next entry
s = sim(b"http://dead.example/\na.wav\n", radio_fail=0xC2)
code = s.run(snap_at=(40,))
t("radio: a dead address says so", "No stream" in s.snapshots[40], row(s.snapshots[40], "No stream"))
t("radio: then the next entry plays", streams(s)[-1:] == [wav] and code == 2, (code, [len(x) for x in streams(s)]))

# -- PLS: FileN= / TitleN=
pls = b"[playlist]\nFile1=sub/b.mp3\nTitle1=Song B\nLength1=30\nFile2=a.wav\nNumberOfEntries=2\nVersion=2\n"
s = sim(pls, name=b"radio.pls", byte_rate=176400, keys={300: "space", 360: "esc"})
s.run(snap_at=(250, 340))
t("PLS: the first entry", s.start_fmts[:1] == [2], s.start_fmts)
t("PLS: its TitleN shown (MP3 without a tag)", "Song B" in row(s.snapshots[250], "Title:"), row(s.snapshots[250], "Title:"))
t("PLS: Space -> File2", s.start_fmts[:2] == [2, 1] and "List: 2 / 2" in s.snapshots[340], s.start_fmts)

# -- a file from a URL (AUDIO_URL_FILE 0x9A of a newer firmware): HTTP ranges, seek, its end
BR = 40000                      # MP3 320 kbit/s
URL = b"http://host.example/music/song.mp3?sig=1"
web = b"#EXTINF:40,Web Song\n" + URL + b"\na.wav\n"


def wsim(text=web, files=None, **kw):
    a = dict(byte_rate=BR, rate=44100, fmt_found=2, bitrate=BR * 8, urlfile_cmd=True,
             url_files=files if files is not None else {URL: (40 * BR, True, 0)})
    a.update(kw)
    return sim(text, **a)


s = wsim(keys={750: "right", 755: "right", 1900: "esc"})
code = s.run(snap_at=(100, 700, 745, 758, 900))
t0 = re.search(r"> (\d\d):(\d\d)", s.snapshots[745])
t0 = int(t0.group(1)) * 60 + int(t0.group(2)) if t0 else -100
gt = re.search(r"> (\d\d):(\d\d)", s.snapshots[758])
gt = int(gt.group(1)) * 60 + int(gt.group(2)) if gt else -1
t("URL file: AUDIO_URL_FILE from byte 0, not AUDIO_URL", s.url_offsets == [0] and 0x98 not in s.cmds,
  (s.url_offsets, [hex(c) for c in s.cmds if c >= 0x98]))
t("URL file: the name of the path in File:", "song.mp3" in row(s.snapshots[100], "File:")
  and "sig" not in row(s.snapshots[100], "File:"), row(s.snapshots[100], "File:"))
t("URL file: no Connecting once it plays", "Connecting" not in s.snapshots[100], row(s.snapshots[100], "Conn"))
t("URL file: the title of #EXTINF stays", "Web Song" in row(s.snapshots[100], "Title:"), row(s.snapshots[100], "Title:"))
t("URL file: no length before the rate is measured", "--:--" in row(s.snapshots[100], " 00:"), row(s.snapshots[100], " 00:"))
t("URL file: the length from LENGTH / the measured rate", "00:40" in s.snapshots[700], row(s.snapshots[700], " 00:"))
t("URL file: two keys gathered, +20 s shown at once", t0 + 19 <= gt <= t0 + 21, (t0, row(s.snapshots[758], " 00:")))
t("URL file: one FLUSH for both keys, at that time", s.flushes == [gt * BR], (s.flushes, gt))
t("URL file: the time from the seek on", any("> 00:%02d" % (gt + k) in s.snapshots[900] for k in range(0, 5)),
  (gt, row(s.snapshots[900], " 00:")))
t("URL file: no AUDIO_END (it would cut the file)", not s.end_in_url)
t("URL file: its end -> the next entry", s.start_fmts == [0, 1], s.start_fmts)

# %XX and UTF-8 in the name of the path
U2 = "http://h/m/%D0%A2%D0%B5%D1%81%D1%82%20%2B%zz.mp3".encode()
s = wsim(b"#EXTINF:40,X\n" + U2 + b"\n", files={U2: (40 * BR, True, 0)}, keys={120: "esc"})
s.run(snap_at=(100,))
t("URL file: %XX and UTF-8 of the name decoded", "Тест +%zz.mp3" in row(s.snapshots[100], "File:"), row(s.snapshots[100], "File:"))

# a server without ranges (200): plays, no seek
s = wsim(files={URL: (40 * BR, False, 0)}, keys={450: "right", 500: "esc"})
s.run()
t("URL file without ranges: no FLUSH", s.flushes == [] and 0x93 not in s.cmds, s.flushes)

# a stream (no length): AUDIO_URL instead, the radio with its titles
s = wsim(files={}, radio_meta={20: ("Test FM", "Artist - Song")}, keys={200: "esc"})
s.run(snap_at=(150,))
c9 = [c for c in s.cmds if c in (0x98, 0x9A)]
t("URL stream: AUDIO_URL_FILE, then AUDIO_URL", c9 == [0x9A, 0x98] and s.urls == [URL, URL], (c9, s.urls))
t("URL stream: the titles of the station", "Artist - Song" in row(s.snapshots[150], "Title:"), row(s.snapshots[150], "Title:"))

# the next URL entry starts at byte 0 after a seek in the one before
two = b"#EXTINF:40,One\n" + URL + b"\n#EXTINF:40,Two\n" + URL + b"\n"
s = wsim(two, keys={750: "right", 850: "space", 1000: "esc"})
s.run()
t("URL file: the next entry from byte 0 after a FLUSH", s.url_offsets == [0, 0] and len(s.flushes) == 1,
  (s.url_offsets, s.flushes))

# an MP3 with a tag of 300 KB (a cover): the length and the seek count the frames only
TAG = 300 * 1024
s = wsim(files={URL: (TAG + 40 * BR, True, TAG)}, keys={800: "right", 1000: "esc"})
s.run(snap_at=(780,))
t("URL MP3 with a big tag: the length without it", "00:40" in s.snapshots[780], row(s.snapshots[780], " 00:"))
t("URL MP3 with a big tag: the seek after the tag",
  len(s.flushes) == 1 and abs(s.flushes[0] - TAG - (s.flushes[0] - TAG + BR // 2) // BR * BR) < 2000 and s.flushes[0] > TAG,
  s.flushes)

# with the PCM lag the tag biases the first points (336 kbps at 17 s): 320 later
s = wsim(files={URL: (TAG + 40 * BR, True, TAG)}, readahead=65536, pcm_lag=16384, keys={1500: "esc"})
s.run(snap_at=(1480,))
t("URL MP3, big tag, read-ahead + PCM lag: 320 kbps, 00:40 within 30 s",
  "00:40" in s.snapshots[1480] and "320 kbps" in row(s.snapshots[1480], "MPEG"),
  (row(s.snapshots[1480], "MPEG"), row(s.snapshots[1480], "> ")))

# FLAC from a URL: the length of the ESP (TOTAL / RATE), the seek in proportion
FL = 40 * 176400
s = wsim(files={URL: (FL, True, 0)}, fmt_found=4, bitrate=0, total=40 * 44100, byte_rate=176400, bits=16,
         keys={150: "right", 260: "esc"})
s.run(snap_at=(140,))
t("URL FLAC: the length from TOTAL", "00:40" in s.snapshots[140], row(s.snapshots[140], " 00:"))
t("URL FLAC: the seek in proportion", len(s.flushes) == 1 and s.flushes[0] % (FL // 40) == 0 and s.flushes[0], s.flushes)

# an older firmware (no AUDIO_URL_FILE): radio as before, no seek
s = wsim(urlfile_cmd=False, keys={150: "right", 200: "esc"})
s.run()
t("older firmware: AUDIO_URL after the refused AUDIO_URL_FILE", [c for c in s.cmds if c in (0x98, 0x9A)] == [0x9A, 0x98]
  and s.flushes == [] and 0x93 not in s.cmds, [hex(c) for c in s.cmds if c >= 0x93])

# CBR 192 of 58 min (the user's podcast, 83404300 bytes = 57:55): the dr_mp3 of the
# ESP takes up to 64 KB ahead (POS jumps), the PCM ring lags 0.37 s; the bitrate and
# the length must not jump, also after a seek (1.2.0: 186..214 kbps, 51:44..59:34)
BR2, L2 = 24000, 83404300
snaps = tuple(range(300, 2600, 20))
s = wsim(b"#EXTINF:-1,Pod\n" + URL + b"\n", files={URL: (L2, True, 0)}, byte_rate=BR2, bitrate=BR2 * 8,
         readahead=65536, pcm_lag=16384, keys={1200: "right", 2600: "esc"})
s.run(snap_at=snaps)
lines = [(f, row(s.snapshots[f], "MPEG"), re.search(r"(\d\d:\d\d)\W*$", row(s.snapshots[f], "> ")))
         for f in snaps]
known = [(f, ln, m.group(1) if m else "") for f, ln, m in lines if "kbps" in ln]
bad = [(f, ln.strip(), tt) for f, ln, tt in known if "192 kbps" not in ln or tt != "57:55"]
t("URL CBR 192: the bitrate and the length known within 15 s", known and known[0][0] <= 750, known[:1])
t("URL CBR 192: always 192 kbps and 57:55 (read-ahead, seek)", not bad, bad[:4])
t("URL CBR 192: the seek went out", len(s.flushes) == 1, s.flushes)

# -- encodings: CP1251 and UTF-8 (m3u8, BOM) names to CP866
for what, text in (("CP1251", "Тест.wav\n".encode("cp1251")),
                   ("UTF-8", "Тест.wav\n".encode("utf-8")),
                   ("UTF-8 with a BOM", b"\xef\xbb\xbf#EXTM3U\n" + "Тест.wav\n".encode("utf-8"))):
    s = sim(text, name=b"cyr.m3u8")
    s.run()
    t("M3U %s: the Cyrillic name found" % what, streams(s) == [wav], s.fentries)

# -- an empty list: a message, a key, back to WC
s = sim(b"#EXTM3U\n# nothing\n", keys={20: "enter"})
code = s.run(snap_at=(10,))
t("empty list: says so", "No files in this play list" in s.snapshots[10], s.snapshots[10])
t("empty list: back to WC (0), nothing played", code == 0 and 0x90 not in s.cmds, (code, s.cmds))

# -- the last panel file: after the list back to WC
s = sim(b"a.wav\n", index=3, count=3)
t("the list as the last panel file: then WC (0)", s.run() == 0)

done()
