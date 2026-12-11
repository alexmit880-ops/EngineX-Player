# bench — измеряемый QA-контур EngineX Player (Фаза 1 брифа AGENT_QA_BRIEF)

Фаза 1 не меняет продуктовый код: здесь только измерения, отчёты и реестр находок.
Исправления — после подтверждения владельца, отдельными коммитами с регрессионными тестами.

## Запуск

```powershell
uv pip install --python .venv\Scripts\python.exe numpy   # bench-only зависимость, в бандл приложения не попадает
.venv\Scripts\python.exe -m bench run --suite all          # код выхода != 0 при любом FAIL
.venv\Scripts\python.exe -m bench run --suite audio --only A1,A2,A3
.venv\Scripts\python.exe -m bench run --suite video --hw   # проверки с реальным окном/дисплеем (нужно разрешение)
.venv\Scripts\python.exe -m bench.envinfo                  # перегенерировать ENVIRONMENT.md
```

Результаты: `bench/report/<дата-время>/results.json` + `report.md`.
Практика: `--quick` на каждом коммите с правками в затронутой области, полный набор — ночным прогоном.
Реестр находок и топ-10 — `bench/report/NOTES.md` (обновляется по итогам прогона).

## Структура

- `gen/materials.py` — генераторы аудио/видео материалов в `bench/data/` (в .gitignore).
- `measure/audioio.py` — загрузка float32 через ffmpeg + numpy (стандартный wave не подходит).
- `suites/{audio,video,subs,reliability,perf}.py` — проверки A/V/S/R/P из брифа.
- `context.py` — цепочки af берутся вызовом функций приложения (`mpv_audio_chain` и соседи),
  mpv находит тем же способом, что приложение.
- `ENVIRONMENT.md` — фаза 0 (версии, фильтры, карта кода, конфигурации).
- `CODE_REVIEW.md` — статическое ревью без измерений.

## Честность статусов

- Пороги из брифа не смягчаются под результат; FAIL фиксируется как находка.
- Уровни достоверности: MEASURED / CODE_REVIEW / ASSUMED — в каждой записи.
- Негативные контроли NC1/NC2 проверяют, что измерители ловят заведомо испорченные данные.
- Золотые кадры для V3/V4 появятся с первым --hw прогоном; до тех пор V3/V4 — SKIP с причиной.
