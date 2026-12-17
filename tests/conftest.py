import os
import sys
from pathlib import Path

# Добавляем корень проекта в sys.path, чтобы `import main` работал
# независимо от текущей рабочей директории.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Используем offscreen-платформу Qt, чтобы тесты работали без дисплея
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Нативный краш виджет-теста должен давать читаемый стек, а не немой exit.
import faulthandler

faulthandler.enable()
