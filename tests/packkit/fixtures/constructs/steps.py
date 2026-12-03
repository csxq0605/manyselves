from manyselves.packkit import step

from .types import Count, Item, Items, Label, Note, Request, Result


@step
def split(request: Request) -> Items:
    """One item per line."""

    lines = [line.strip() for line in request.text.splitlines() if line.strip()]
    return Items(items=[Item(key=f"i{index}", text=line) for index, line in enumerate(lines, start=1)])


@step
def count_words(request: Request) -> Count:
    """How many words the request has."""

    return Count(n=len(request.text.split()))


@step
def first_line(items: Items) -> Label:
    """The first item's text."""

    return Label(text=items.items[0].text if items.items else "")


@step
def route_label(request: Request, mark: str) -> Label:
    """The route the request took, as a word."""

    return Label(text=f"{request.route}:{mark}")


@step
def bump(count: Count, request: Request) -> Count:
    """One more round; done once the request's rounds are reached."""

    return Count(n=count.n + 1, round=count.round + 1, done=count.round + 1 >= request.rounds)


@step
def finish(words: Count, first: Label, route: Label, notes: list[Note]) -> Result:
    """Everything together."""

    return Result(words=words.n, first=first.text, route=route.text, notes=[note.note for note in notes])
