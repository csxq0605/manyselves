from manyselves.packkit import flow, publish

from .roles import REPORT
from .steps import count_a, count_b, sum_up, write_notes
from .types import Line, Notes


@flow(id="count-words")
def count_words(request: Notes) -> Line:
    """Count the words of two notes, through the Run's files."""

    started = write_notes(request)
    line = sum_up(count_a(started), count_b(started))
    publish(REPORT, line)
    return line
