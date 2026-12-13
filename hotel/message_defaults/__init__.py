"""Тексты шаблонов сообщений по умолчанию (можно менять в админке)."""
from pathlib import Path

HERE = Path(__file__).parent


def default_templates():
    result = {}
    for path in sorted(HERE.glob("*.txt")):
        kind, language = path.stem.split("_")
        result[(kind.upper(), language)] = path.read_text(encoding="utf-8").strip() + "\n"
    return result
