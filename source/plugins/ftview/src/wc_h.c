
#include <defs.h>
#include <wc_h.h>

static const WC_HDR hdr =
{
  /* +00 -reserved-          */   "",
  /* +16 Magic string        */   {'W', 'i', 'l', 'd', 'C', 'o', 'm', 'm', 'a', 'n', 'd', 'e', 'r', 'M', 'D', 'L'},
  /* +32 Format version      */   7,
  /* +33 -reserved-          */   "",
  /* +34 Number of pages     */   11, // три банка кода и восемь страниц буфера EVO
  /* +35 Page at 0x8000      */   0,
  /* +36 Page definitions    */   {
  /*  +0 Page, +1 NBlocks    */     {0, N_BLK0}, {9, N_BLK9}, {10, N_BLK10}, {1, 0}
  /*                         */   },
  /* +48 -reserved-          */   "",
  /* +64 Extensions          */   {
  /*                         */     {'J', 'P', 'G'},
  /*                         */     {'P', 'N', 'G'},
  /*                         */     {'D', 'L', 'S'},
  /*                         */     {'D', 'X', 'P'},
  /*                         */     {'A', 'V', 'I'},
  /*                         */     {'X', 'M', ' '},
  /*                         */     {'X', 'M', 'Z'}
  /*                         */   },
  /* +160 0x00               */   "",
  /* +161 Max file size      */   0xFFFFFFFF,
  /* +165 Plugin name        */   "FT812 Viewer",
  // Андрей Карпов (andykarpov) - 2026-12-09 - begin (PR #11)
  /* +197 Starting condition */   SC_EXT,   // только по расширению: это просмотрщик, в F10 ему делать нечего
  /* +198 -reserved-         */   {0},
  /* +260 Options of wc.ini  */   {
  // «FTVIEW.WMF -mode=N»: N — режим FT812 из ft_modes SDK, пиксельную частоту
  // которого принимает HDMI ядра (до 64 МГц). WC сравнивает значение по
  // началу строки, поэтому 10, 13, 14 стоят раньше 1. По умолчанию (вариант
  // 10) — режим 7, 1024×768@59, как раньше. API 83 возвращает номер варианта
  // (mode_of_option в avi_list.c).
  /*                         */     30, 10, 'm', 'o', 'd', 'e', 10, '1', '0', 0, '1', '3', 0, '1', '4', 0, '0', 0, '1', 0, '2', 0, '3', 0, '5', 0, '6', 0, '7', 0, 0
  /*                         */   }
  // Андрей Карпов (andykarpov) - 2026-12-09 - end
};
