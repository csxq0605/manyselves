"""Plain domain code: no packkit here."""


def split(document: str) -> list[dict[str, str]]:
    sentences = [part.strip() for part in document.split("。") if part.strip()]
    return [{"key": f"c{index}", "text": sentence} for index, sentence in enumerate(sentences, start=1)]
