"""文本的读取、检索和摘录核对。"""

import re
import unicodedata
from pathlib import Path

MAX_CHARS = 200_000
MAX_MATCHES = 40
_SPACE = re.compile(r"\s+")


class DocumentError(ValueError):
    pass


def read_text(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentError(f"文件不是 UTF-8 文本：{path.name}") from exc
    if len(text) > MAX_CHARS:
        raise DocumentError(f"文件有 {len(text)} 字，上限 {MAX_CHARS}")
    return text


def normalized(text: str) -> str:
    """比摘录时只忽略空白和全角半角差别，其余逐字比。"""
    return _SPACE.sub("", unicodedata.normalize("NFKC", text))


def quoted(quote: str, text: str) -> bool:
    return bool(quote.strip()) and normalized(quote) in normalized(text)


def search(text: str, query: str) -> tuple[list[tuple[int, str]], bool]:
    needle = query.casefold()
    found = [(n, line.strip()) for n, line in enumerate(text.splitlines(), start=1) if needle in line.casefold()]
    return found[:MAX_MATCHES], len(found) > MAX_MATCHES
