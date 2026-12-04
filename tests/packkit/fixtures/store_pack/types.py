from pydantic import BaseModel

from manyselves.packkit import Stored


class Numbers(BaseModel):
    """The numbers to add up."""

    numbers: list[int]


class Table(Stored):
    """The numbers as a table, kept in the Run's store."""

    rows: list[int]


class Total(BaseModel):
    """The table's total."""

    total: int


class Line(BaseModel):
    """The report's line."""

    line: str
