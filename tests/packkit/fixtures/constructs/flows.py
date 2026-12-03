from manyselves.packkit import (
    again,
    cases,
    conversation,
    flow,
    in_order,
    publish,
    repeat,
    stop,
    together,
    value,
    when,
)

from .model_steps import note_item
from .roles import RESULT, WRITER
from .steps import bump, count_words, finish, first_line, route_label, split
from .types import Request, Result


@flow
def run_all(request: Request) -> Result:
    """Every construct once."""

    items = split(request)
    both = together(words=lambda: count_words(request), first=lambda: first_line(items))
    route = cases(
        (request.route == "a", lambda: route_label(request, value("甲"))),
        (request.route == "b", lambda: route_label(request, value("乙"))),
        default=lambda: route_label(request, value("丙")),
    )
    when(request.give_up.truthy(), then=lambda: stop("按请求放弃"), otherwise=lambda: None)
    notes = in_order(items.items, note_item, conversation=conversation(WRITER, key="notes"))
    counted = repeat(lambda current: _round(current, request), start=both.words)
    result = finish(words=counted, first=both.first, route=route, notes=notes)
    publish(RESULT, result)
    return result


def _round(current, request):
    bumped = bump(current, request)
    return when(bumped.done.truthy(), then=lambda: bumped, otherwise=lambda: again(bumped))
