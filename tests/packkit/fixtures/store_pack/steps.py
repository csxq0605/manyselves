from manyselves.packkit import StepContext, step

from .types import Line, Numbers, Table, Total

# What each step was asked to do, in order (the tests read and clear it).
CALLS: list[str] = []
# Added to the total: a test changes it with add_up's version to change its output.
OFFSET = [0]


@step(id="load-table", publishes="table")
def load_table(request: Numbers) -> Table:
    """The numbers as a table."""

    CALLS.append("load-table")
    return Table(rows=list(request.numbers))


@step(id="add-up", reads=("table",))
def add_up(request: Numbers, ctx: StepContext) -> Total:
    """The published table's total."""

    CALLS.append("add-up")
    return Total(total=sum(ctx.read("table", Table).rows) + OFFSET[0])


@step(id="write-report")
def write_report(total: Total, table: Table, ctx: StepContext) -> Line:
    """The report's line, also delivered as a file."""

    CALLS.append("write-report")
    line = f"{len(table.rows)} 个数，合计 {total.total}"
    ctx.artifacts.write("Outputs/report.txt", line)
    return Line(line=line)
