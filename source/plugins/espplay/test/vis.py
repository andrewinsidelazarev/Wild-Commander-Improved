"""ESPPLAY.WMF: the spectrum analyzer and the L / R meters (AUDIO_GET_VIS 0x9B of
the ESP model): an older firmware, the bars and their caps, the meters and
their dB, key A, the glyphs in the font of WC and the font back, the window
up before the ESP takes a URL, and the stream still keeping up."""
import sys

from common import t, done, raw, row
from espsim import EspSim

WMF = open(sys.argv[1], "rb").read()
cbr = raw("cbr128.mp3")
c320 = raw("cbr320.mp3")

Y_METER, X_METER, Y_SPEC, X_SPEC = 13, 10, 16, 8
FONT = 0xC008                    # chars 1..5 of the WC font (the page at #C000)
GLYPHS = bytes([0, 0, 0, 0, 0xFF, 0, 0xFF, 0, 0xFF, 0, 0xFF, 0, 0xFF, 0, 0xFF, 0,
                0xFF, 0xFF, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 0, 0,
                0xFF, 0xFF, 0, 0, 0xFF, 0, 0xFF, 0])


def level(v):
    """A band of AUDIO_GET_VIS -> the bar of the plugin (0..8)."""
    return 0 if v < 30 else min(8, (v - 30) // 12 + 1)


def bars(s, wy=None, wx=None):
    """The 16 bars on the screen: (level 0..8, cap 0..8 or None) from the glyphs."""
    wx, wy = s.win[0], s.win[1]
    out = []
    for b in range(16):
        lv, cap = 0, None
        for r in range(4):                  # from the bottom
            ch = s.screen[wy + Y_SPEC + 3 - r][wx + X_SPEC + 3 * b]
            lo = 2 * r
            if ch == '\x02':
                lv = lo + 2
            elif ch == '\x01':
                lv = lo + 1
            elif ch == '\x03':
                cap = lo + 2
            elif ch == '\x04':
                cap = lo + 1
            elif ch == '\x05':
                lv, cap = lo + 1, lo + 2
        out.append((lv, cap))
    return out


def meter(s, k):
    """Row of meter k: (the cells as text, the dB text)."""
    wx, wy = s.win[0], s.win[1]
    line = "".join(s.screen[wy + Y_METER + k][wx + X_METER:wx + X_METER + 23])
    db = "".join(s.screen[wy + Y_METER + k][wx + X_METER + 24:wx + X_METER + 30]).strip()
    return line, db


def snap(s, frames, what):
    got = {}
    s.on_frame = {f: (lambda f=f: got.__setitem__(f, what(s))) for f in frames}
    return got


# -- an older firmware: one AUDIO_GET_VIS, then none; nothing drawn
s = EspSim(WMF, cbr, name=b"song.mp3", byte_rate=16000, fmt_found=2, keys={60: "esc"})
s.run()
t("old firmware: AUDIO_GET_VIS asked once", len(s.vis_polls) == 1, s.vis_polls)
t("old firmware: no bars", all(b == (0, None) for b in bars(s)), bars(s))
t("old firmware: no meters", meter(s, 0)[0].strip() == "" and "L" not in row(s.text(), "Buf") and
  s.screen[s.win[1] + Y_METER][s.win[0] + 2] == " ", meter(s, 0))
t("old firmware: the font back", bytes(s.m.memory[FONT:FONT + 40]) != GLYPHS)

# -- steady levels: the bars, no caps, polled every frame
steady = [120, 114, 102, 90, 78, 66, 54, 42, 30, 29, 0, 66, 60, 120, 125, 127]
s = EspSim(WMF, cbr, name=b"song.mp3", byte_rate=16000, fmt_found=2, keys={80: "esc"},
           vis=lambda f: (steady, 120, 100))
font0 = bytes(s.m.memory[FONT:FONT + 40])
got = snap(s, (40,), lambda s: (bars(s), meter(s, 0), meter(s, 1), bytes(s.m.memory[FONT:FONT + 40])))
s.run()
b40, m0, m1, font40 = got[40]
want = [(level(v), None) for v in steady]
t("bars: levels of the ESP", b40 == want, "\n  got  %s\n  want %s" % (b40, want))
t("bars: polled once a frame", 75 <= len(s.vis_polls) <= 82, len(s.vis_polls))
t("meter L: full, 0dB", m0 == ("█" * 23, "0dB"), m0)
t("meter R: -10 dB = 18 cells", m1 == ("█" * 18 + " " * 5, "-10dB"), m1)
t("glyphs in the font while it plays", font40 == GLYPHS, font40.hex())
t("the font of WC back at the exit", bytes(s.m.memory[FONT:FONT + 40]) == font0)
outs = [v for (k, p, v) in s.log if k == "out" and p == "0x13af"]
t("font page in and the page of WC back", outs[:2] == [1, 0xFF] and outs[-2:] == [1, 0xFF], outs)
wx, wy = s.win[0], s.win[1]
t("labels L and R", s.screen[wy + Y_METER][wx + 2] == "L" and s.screen[wy + Y_METER + 1][wx + 2] == "R")
t("bar colours by row", [s.attr[wy + Y_SPEC + r][wx + X_SPEC] for r in range(4)] == [0x7A, 0x7E, 0x7C, 0x74],
  [hex(s.attr[wy + Y_SPEC + r][wx + X_SPEC]) for r in range(4)])
t("meter colours", [s.attr[wy + Y_METER][wx + X_METER + c] for c in (0, 15, 16, 20, 21, 22)] ==
  [0x74, 0x74, 0x7E, 0x7E, 0x72, 0x72])

# -- a drop to silence at frame 30: the bars fall (fast high, slow low), the caps
# stay 25 frames, then sink; the meters fall 1 dB a frame, their peak stays 1 s
s = EspSim(WMF, cbr, name=b"song.mp3", byte_rate=16000, fmt_found=2, keys={140: "esc"},
           vis=lambda f: ([120] * 16, 120, 120) if f < 30 else ([0] * 16, 0, 0))
got = snap(s, (29, 33, 50, 62, 100, 130), lambda s: (bars(s)[0], meter(s, 0)))
s.run()
t("drop: full before", got[29] == ((8, None), ("█" * 23, "0dB")), got[29])
b33, b50, b62 = got[33][0], got[50][0], got[62][0]
t("drop: the bar falls a step a frame up high, the cap stays at the top", b33[1] == 8 and 4 <= b33[0] <= 6, b33)
t("drop: the bar down in ~17 frames (1 / 2 / 4 a step), the cap still held", b50 == (0, 8), b50)
t("drop: the cap sinks after its hold", b62[1] is not None and b62[1] < 8, b62)
t("drop: all gone", got[130][0] == (0, None), got[130][0])
m33, m50, m100 = got[33][1], got[50][1], got[100][1]
t("drop: the meter bar falls 1 dB a frame", m33[0].count("\u2588") == 20 and "\u258c" not in m33[0] + m50[0], m33)
t("drop: the dB shows the peak, still for 1 s", m33[1] == "0dB" and m50[1] == "0dB", (m33, m50))
t("drop: after 1 s the dB goes to the bar (silence: -inf)", m100[1] == "-inf", m100)
t("drop: the meter empty at the end", got[130][1][0].strip() == "" and got[130][1][1] == "-inf", got[130][1])

# -- key A: off (no more polls, the area blank), on again
s = EspSim(WMF, cbr, name=b"song.mp3", byte_rate=16000, fmt_found=2, keys={30: "a", 60: "a", 90: "esc"},
           vis=lambda f: ([120] * 16, 120, 120))
got = snap(s, (50, 85), lambda s: (bars(s), meter(s, 0), len(s.vis_polls)))
s.run()
polls_off = [f for f in s.vis_polls if 33 <= f <= 58]
t("A: no AUDIO_GET_VIS while off", not polls_off, polls_off)
t("A: the area blank while off", all(b == (0, None) for b in got[50][0]) and got[50][1][0].strip() == "", got[50])
t("A: back on", got[85][0][0] == (8, None) and got[85][2] > got[50][2], got[85])
t("A: hint in the keys line", "A:spectrum" in s.text())

# -- the analyzer keeps the stream fed: MP3 320 at 14 MHz, no underruns
s = EspSim(WMF, c320, name=b"song.mp3", byte_rate=40000, fmt_found=2, keys={400: "esc"},
           vis=lambda f: ([(f * 7 + b * 13) % 128 for b in range(16)], 100 + f % 20, 90 + f % 25))
s.run()
t("320 kbps with the analyzer: no underruns", s.underruns == 0, s.underruns)

# -- radio: the window is up before the ESP gets the URL, with "Connecting..."
order = []
radio_pl = b"#EXTM3U\r\n#EXTINF:-1,Test FM\r\nhttp://radio.example/stream\r\n"
s = EspSim(WMF, radio_pl, name=b"radio.m3u", connect_frames=40, keys={70: "esc"},
           radio_meta={45: ("Test FM", "Song")}, vis=lambda f: ([60] * 16, 90, 90))
api0 = s.api


def api():
    if s.m.a == 0x01:
        order.append("window")
    return api0()


s.api = api
cmd0 = s.command


def command(c):
    if c in (0x18, 0x98, 0x9A):
        order.append(hex(c))
    return cmd0(c)


s.command = command
s.run(snap_at=(3,))
t("radio: the window before the URL goes to the ESP", order[:2] == ["window", "0x18"], order)
t("radio: Connecting... from the start", "Connecting" in s.snapshots[3], row(s.snapshots[3], "Conn"))

# -- a radio entry after an MP3: while the network comes up, nothing of the MP3 before
s = EspSim(WMF, c320, name=b"song.mp3", byte_rate=40000, fmt_found=2, keys={100: "esc"},
           vis=lambda f: ([90] * 16, 100, 100))
s.run()
s.start(radio_pl, name=b"radio.m3u")
s.__dict__.update(connect_frames=60, net=0)
s.keys = {s.frame + 90: "esc"}
early = []
cmd1 = s.command


def command2(c):
    if c == 0x11 and not early:             # NETSTATE: the first call of the network part
        early.append(s.text())
    return cmd1(c)


s.command = command2
s.run()
e = early[0] if early else ""
t("radio after an MP3: the window up while the network comes", "Connecting" in e, e)
t("radio after an MP3: no format, time or Buf of the MP3 before",
  "Waiting for the ESP32" in e and "--:--" in row(e, ">") and "0%" in row(e, "Buf"), e)

done()
