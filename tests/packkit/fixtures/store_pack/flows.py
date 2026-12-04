from manyselves.packkit import flow, publish

from .roles import REPORT
from .steps import add_up, load_table, write_report
from .types import Line, Numbers


@flow(id="add-numbers")
def add_numbers(request: Numbers) -> Line:
    """Add up the numbers, through the Run's store."""

    table = load_table(request)
    total = add_up(request)
    line = write_report(total, table)
    publish(REPORT, line)
    return line
