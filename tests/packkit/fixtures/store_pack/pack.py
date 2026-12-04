from manyselves.packkit import Pack

from .flows import add_numbers
from .roles import REPORT

PACK = Pack(
    id="store-pack",
    version="0.1.0",
    description="Three pure steps passing data through the Run's store",
    entrypoints=[add_numbers],
    outputs=[REPORT],
)
