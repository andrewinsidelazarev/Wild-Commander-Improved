# Changelog

## 1.3.0i (2026-12-09)

The build of Wild Commander Improved (`source/plugins/espplay`), from espplay-wmf 1.3.0.

- The file is read by FILEX READ_AT (API 77) instead of the WC stream: a seek either way is one read
  at the offset (before: a seek back rewound the stream and skipped sectors from the start). The
  file WC passed is found by FENTRY by its name, a play list entry by its path; FENTRY does not
  change the active folder, so the list is found again after an entry in another folder.
- Needs WC Improved with `FILEX.WMF`; the stock WC build stays in espplay-wmf.
- Tests: `test/run.py` (all suites; exit 2 = skipped without ffmpeg or mutagen), `test/gen.py`
  instead of `gen.sh`; `wcsim.py` models FENTRY + READ_AT and runs on z80 1.0b3.

## 1.3.0 (2026-12-02)

The analyzer needs the ESP firmware with `AUDIO_GET_VIS` (0x9B, Korochinskiy
[PR #9](https://git.alexkorochinskiy.ru/alex/ZIFI32--ESP32-/pulls/9); for the Karabas Mini G the build in
karabas-go `firmware/esp32-s3` of 2026-12-02 or newer). With an older firmware the player works as
before, without the analyzer.

- Spectrum analyzer: 16 bars of 40 Hz .. 16 kHz in 4 rows (8 steps of 6 dB), striped as in
  VGMPLAY.WMF, with caps that stay half a second and sink; the bars rise at once and fall fast when
  high, slower when low. The glyphs are put into chars 1..5 of the WC font while the window is open
  and given back at every exit.
- L / R meters: 23 half-block cells (1 dB each from -46 dB), green / yellow / red, falling 1 dB a
  frame; the dB of the peak, up at once and down at most once a second.
- The levels are the whole sound of the ESP (tracker, OPL, sound effects, the stream) before its
  volumes, read once a frame.
- Key `A`: the analyzer and the meters on / off.
- The window is 25 rows; the status and the list moved to the right of the meters.
- The window comes up at once: a radio entry shows `Connecting...` while the ESP joins the network,
  instead of a blank screen (nothing of the track before is shown meanwhile).

## 1.2.1 (2026-11-30)

- Fixed: a file from a URL showed a bitrate and a length that jumped every few seconds (a CBR MP3
  of 192 kbit/s, 57:55: 186..214 kbps and 51:44..59:34), worst after a seek. The player measured
  how fast the ESP took the file (POS), and the MP3 decoder of the ESP takes up to 64 KB ahead. Now
  the rate comes from the average bitrate of the ESP (without that read-ahead) at two points, 4 s
  and 12 s or more into the sound, so the tags before the audio cancel out. An MP3 within 3 % of a
  bitrate of the MPEG table gets that one (CBR) and keeps it for the track, seeks too. The length
  is shown after about 12 s (was 6 s); with a big cover (300 KB) the exact bitrate after about 25 s.

## 1.2.0 (2026-11-30)

Files from a URL need the ESP firmware with `AUDIO_URL_FILE` (0x9A, Korochinskiy
[PR #8](https://git.alexkorochinskiy.ru/alex/ZIFI32--ESP32-/pulls/8); for the Karabas Mini G the build in
karabas-go `firmware/esp32-s3` of 2026-11-30, third build, or newer). The tslabs firmware does not have it yet.

- A file on a web server in a play list (`http://host/music/song.mp3`) plays as a file: its length,
  seek with Left / Right (the keys are gathered, one request after 0.3 s without a key: each seek is
  a new HTTP request, the sound comes back in a few seconds), the next entry at its end, and the ESP
  goes on from the byte where a dropped connection stopped. A server that does not take HTTP ranges
  (answers 200): the file plays, without seek.
- **File** shows the name of the path (`%XX` and UTF-8 decoded). The length and the bitrate are
  measured by the player from how fast the ESP takes the file (from 3 s into the sound, shown after
  about 6 s): the average of the ESP counts the tags before the audio too (509 kbit/s for an MP3 of
  320 with a cover of 300 KB). MP3: the size of those tags is found the same way, so the length and
  the seek count the frames.
- The player tries `AUDIO_URL_FILE` first. A URL without a length is a stream: it goes on as radio
  (`AUDIO_URL`, the station and its titles), as does every URL on a firmware without the command.
- The variables moved to #AC00 and the read buffer to #B800: the code had no room left.

## 1.1.1 (2026-11-28)

- Fixed: at a switch to the next file the player could stop with its window drawn, `--:--`,
  the buffer at 0 % and no key answered. It waited for all keys to be released (WCF_USPO), and a
  key whose release was lost in the short PS/2 buffer stayed held for Wild Commander for ever. The
  player now waits only for Enter, Space and Esc, at most half a second.

## 1.1.0 (2026-11-26)

Needs the ESP firmware of [tslabs/zx-evo#98](https://github.com/tslabs/zx-evo/pull/98) (on top of #97)
for AAC, M4A and radio; MP3 / WAV / Ogg / FLAC and play lists of files work with #97 alone.

- AAC (ADTS: AAC-LC, HE-AAC, HE-AACv2) and M4A: the stream line and the length from the average
  bitrate of the ESP; AAC seeks, M4A does not.
- Play lists `.m3u`, `.m3u8`, `.pls`: entries opened by name relative to the list, `#EXTINF` /
  `TitleN` titles, UTF-8 or CP1251, the row `List: n / m`, Space / P through the list.
- Internet radio: an `http://` / `https://` entry is played by the ESP (`SET_URL` + `AUDIO_URL`);
  the station and the title (ICY) on the screen, `Connecting...`, the error of a dead station.
- No Wi-Fi: the plugin joins the network of `/zifi/gopher.ini` (`[zifi32]` `ssid=` / `password=`).
- Diag (F10): one `#`, the status of a refused START.

## 1.0.1 (2026-11-26)

- Fixed: playback stopped after some minutes of a long file and the plugin
  no longer answered the keys. When the ESP armed its receive DMA later than
  the plugin waited for it, the plugin skipped the data, the ESP kept waiting
  for it, and no later PUSH could get through. The plugin now waits longer
  for the DMA and sends the data even after the wait times out.
- Fixed: after minutes of a long file the sound froze for seconds, then a
  piece came through, then it froze again. The ESP had missed a W_END (the end
  of a PUSH) and every later PUSH lagged one behind. The plugin now sends the
  W_END again while the ESP still waits for the data (status M2S).
- With the ESP firmware of [tslabs/zx-evo#97](https://github.com/tslabs/zx-evo/pull/97)
  from 0d4e52c on, a PUSH whose W_END was lost for good is sent again and taken
  (the ESP announces its armed DMA again): the stream goes on with the file whole.
  With older firmware such a PUSH still stops the stream (Esc works). Why the ESP
  misses a W_END after minutes is not known yet.
- Test builds: `make stress` (16-byte PUSHes, up to 64 a frame) and `make fault`
  (every 200th PUSH loses its W_ENDs).

## 1.0.0 (2026-11-25)

The first release, checked on a Karabas Mini G (TS-Conf core, ESP32-S3 with ZiFi32 and the audio
stream player of [tslabs/zx-evo#97](https://github.com/tslabs/zx-evo/pull/97)).

- Plays MP3, WAV, Ogg Vorbis and FLAC from Wild Commander (Enter, Shift+F3) on the ESP32: the
  plugin reads the file and pushes it over the SPI, the ESP decodes it.
- MP3: ID3v2.2 / 2.3 / 2.4 tags (UTF-16, UTF-8, CP1251), the stream line and the length from the
  frames (Xing / Info / VBRI for VBR). WAV / FLAC / Ogg: the stream line and the length from the ESP.
- Elapsed time from the samples the ESP has played; seek by 10 s (not Ogg), pause, volume in 2 dB
  steps (kept for the next track), next / previous file, plays the panel to its end.
- F10: what the ESP answered and its firmware version; a ZiFi32 without the player is reported.
- Based on the Wild Commander plugin of karabas-megabuzz (`MEGABUZZ.WMF`): its window, tag parser
  and MPEG scan, with the Megabuzz parts taken out.
