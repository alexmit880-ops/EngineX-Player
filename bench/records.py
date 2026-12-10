"""Формат единой записи результата (раздел 4 брифа)."""

from __future__ import annotations


def rec(
    check_id: str,
    title: str,
    status: str,
    level: str = "MEASURED",
    measured: str = "",
    threshold: str = "",
    unit: str = "",
    command: str = "",
    artifacts: list | None = None,
    notes: str = "",
    classification: str = "",
) -> dict:
    return {
        "id": check_id,
        "title": title,
        "status": status,
        "level": level,
        "measured": str(measured),
        "threshold": str(threshold),
        "unit": unit,
        "command": command,
        "artifacts": list(artifacts or []),
        "notes": notes,
        "classification": classification,
    }
