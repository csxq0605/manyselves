from manyselves.packkit import Pack

from .flows import run_all
from .roles import RESULT, WRITER

PACK = Pack(
    id="constructs",
    version="0.1.0",
    description="Every flow construct once",
    entrypoints=[run_all],
    agents=[WRITER],
    outputs=[RESULT],
)
