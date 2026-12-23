RIFE 4.6 (интерполяция кадров 2x) для EngineX Player
====================================================

Встроенный портативный runtime для mpv --vf=vapoursynth (Vulkan/ncnn):
  rife.vpy                      скрипт VapourSynth (удваивает fps исходного видео)
  librife.dll                   плагин VapourSynth-RIFE-ncnn-Vulkan
  rife-v4.6/flownet.bin, .param  веса RIFE v4.6
  python.exe, python3*.dll, python312.zip, Lib/site-packages/...
                                embeddable Python 3.12 + VapourSynth R82
  Lib/site-packages/vapoursynth/plugins/miscfilters.dll  (SCDetect)

Источники:
  https://github.com/Lafourkad/mpv-RIFE (v1.0.0, MIT, Copyright (c) 2026 Lafourkad)
  https://github.com/styler00dollar/VapourSynth-RIFE-ncnn-Vulkan (MIT, HolyWu)
  https://github.com/hzwer/ECCV2022-RIFE (MIT, Megvii Inc.)
  https://github.com/Tencent/ncnn (BSD-3-Clause)
  https://github.com/vapoursynth/vapoursynth (R82, LGPL-2.1-or-later)
  https://www.python.org (Python 3.12, PSF License)

Тексты лицензий находятся в этой папке:
  LICENSE-MPV-RIFE.txt, LICENSE-VapourSynth-RIFE-ncnn-Vulkan.txt,
  LICENSE-RIFE.txt, LICENSE-ncnn.txt, LICENSE-LGPL-2.1.txt, LICENSE-PYTHON.txt.

Runtime требуется только для режима видео «RIFE 4.6 (интерполяция 2x, AI / Vulkan)»
и запускается через установленный mpv (без копирования mpv.exe).
