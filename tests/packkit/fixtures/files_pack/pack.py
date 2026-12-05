from manyselves.packkit import Pack

from .flows import count_words
from .roles import REPORT

PACK = Pack(
    id="files-pack",
    version="0.1.0",
    description="Legacy steps that name the Run files they read",
    entrypoints=[count_words],
    outputs=[REPORT],
)
