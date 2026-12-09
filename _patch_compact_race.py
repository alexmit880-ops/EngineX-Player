from pathlib import Path

p = Path("main.py")
s = p.read_text(encoding="utf-8")
done, failed = [], []


def rep(label, old, new):
    global s
    n = s.count(old)
    if n != 1:
        failed.append(f"{label} ({n})")
        return
    s = s.replace(old, new)
    done.append(label)


# отложенный ресайз не должен срабатывать после выхода из компакта
rep(
    "deferred_guard",
    """        def apply() -> None:
            width, target = self._compact_target_size()
            self.setMaximumHeight(target)
            new_width = min(width, self.width()) if width else self.width()
            self.resize(new_width or self.width(), target)
            if not width:
                QTimer.singleShot(120, self._fit_compact_width)""",
    """        def apply() -> None:
            if not self._compact:
                return  # уже развернулись - отложенная правка не нужна
            width, target = self._compact_target_size()
            self.setMaximumHeight(target)
            if width:
                self.resize(width, target)
            else:
                self.resize(self.width(), target)
                QTimer.singleShot(120, self._fit_compact_width)""",
)

# новая анимация не должна конфликтовать с предыдущей
rep(
    "stop_old_anim",
    """        self._compact_anim = QPropertyAnimation(self, b"maximumHeight")""",
    """        if getattr(self, "_compact_anim", None) is not None:
            self._compact_anim.stop()  # старая анимация не должна ресайзить окно
        self._compact_anim = QPropertyAnimation(self, b"maximumHeight")""",
)

# ширина применяется и при увеличении
rep(
    "apply_width_any",
    """        if self._compact:
            width, _height = self._compact_target_size()
            if 0 < width < self.width():
                self.resize(width, self.height())
            else:
                QTimer.singleShot(150, self._fit_compact_width)""",
    """        if self._compact:
            width, _height = self._compact_target_size()
            if width:
                self.resize(width, self.height())
            else:
                QTimer.singleShot(150, self._fit_compact_width)""",
)

p.write_text(s, encoding="utf-8")
print("done:", done)
print("failed:", failed or "none")
