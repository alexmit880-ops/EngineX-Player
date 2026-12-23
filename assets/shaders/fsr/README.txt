FSR 1.0 + Adaptive Sharpen (лёгкие шейдеры видео)
================================================

FSR.glsl
  FidelityFX Super Resolution 1.0 (EASU + RCAS) в формате //!HOOK для mpv.
  Источник: https://github.com/navik677/mpv-upscaler/blob/master/shaders/FSR.glsl
  Оригинал: Advanced Micro Devices, FidelityFX SDK (ffx_fsr1.h).
  Лицензия: MIT (текст в заголовке файла).

adaptive-sharpen.glsl
  Adaptive sharpen (2021-10-17) by bacondither, mpv-порт igv.
  Источник: https://github.com/navik677/mpv-upscaler/blob/master/shaders/adaptive-sharpen.glsl
  Лицензия: BSD-2-Clause (текст в заголовке файла).

Профили:
  fsr     — FSR.glsl + adaptive-sharpen.glsl (апскейл и резкость, любой контент);
  sharpen — только adaptive-sharpen.glsl (лёгкое повышение резкости).
