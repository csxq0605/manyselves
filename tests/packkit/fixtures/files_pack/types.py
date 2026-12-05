from pydantic import BaseModel


class Notes(BaseModel):
    a: str
    b: str


class Count(BaseModel):
    words: int


class Line(BaseModel):
    line: str
