from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

import main

video = Path(
    r"C:\Users\btc\AppData\Local\Temp\ytmusic_widget_0vujf_f7\video\E0ozmU9cJDg.playable.mp4"
)
log = Path(os.environ["LOCALAPPDATA"]) / "SubQ" / "YouTubeMusicWidget" / "video.log"
log.write_text("", encoding="utf-8")

app = QApplication(sys.argv)
screen = main.LyricsScreen(lambda: 0)
screen.show()
screen.play_video(str(video))

states = []
seconds = {"n": 0}


def tick() -> None:
    seconds["n"] += 1
    player = screen._player
    states.append(
        f"t={seconds['n']} status={player.mediaStatus().name} "
        f"state={player.playbackState().name} pos={player.position()} "
        f"has_video={player.hasVideo()} active={screen._video_active} "
        f"video_visible={screen.video.isVisible()}"
    )
    if seconds["n"] >= 90:
        timer.stop()
        screen.stop_video()
        screen.close()
        Path("player_90s.txt").write_text("\n".join(states) + "\n", encoding="utf-8")
        app.quit()


timer = QTimer()
timer.timeout.connect(tick)
timer.start(1000)
app.exec()
