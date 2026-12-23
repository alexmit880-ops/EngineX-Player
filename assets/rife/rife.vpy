# RIFE v4.6 (ncnn/Vulkan) для mpv: интерполяция 2x в реальном времени.
# Запускается через mpv: --vf=vapoursynth="<этот файл>".
# Требует переменные окружения от приложения: PATH с корнем assets/rife,
# VSSCRIPT_PATH на Lib/site-packages/vapoursynth/vsscript.dll.
import os
from fractions import Fraction

import vapoursynth as vs

core = vs.core
try:
    script_dir = os.path.dirname(os.path.abspath(__file__))
except NameError:
    script_dir = os.environ.get("YTMW_RIFE_DIR", os.getcwd())

core.std.LoadPlugin(os.path.join(script_dir, "librife.dll"))

clip = video_in

# video_in у mpv-потока не имеет fps (0/0); mpv передаёт container_fps.
fps = 0.0
try:
    fps = float(container_fps)
except NameError:
    fps = 0.0
if fps > 0.0:
    frac = Fraction(fps).limit_denominator(1001)
elif int(clip.fps.numerator) > 0 and int(clip.fps.denominator) > 0:
    frac = Fraction(int(clip.fps.numerator), int(clip.fps.denominator))
else:
    frac = Fraction(24000, 1001)

target = frac * 2
clip = core.std.AssumeFPS(clip, fpsnum=frac.numerator, fpsden=frac.denominator)
# смена сцен: на склейках RIFE не интерполирует между разными кадрами
clip = core.misc.SCDetect(clip, threshold=0.1)
clip = core.resize.Bicubic(clip, format=vs.RGBS, matrix_in_s="709")
clip = core.rife.RIFE(
    clip,
    model=23,
    fps_num=target.numerator,
    fps_den=target.denominator,
    model_path=os.path.join(script_dir, "rife-v4.6"),
    gpu_id=0,
    gpu_thread=3,
    sc=True,
    tta=False,
    uhd=False,
)
clip = core.resize.Bicubic(clip, format=vs.YUV420P8, matrix_s="709")
clip.set_output()
