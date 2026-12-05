"""The one Tool the reviewer has: find lines of the document under review."""

from manyselves.packkit import ToolContext, tool

from .domain import text
from .types import Document, SearchMatch, SearchMatches, SearchQuery


@tool(reads=("document",))
def search_document(query: SearchQuery, ctx: ToolContext) -> SearchMatches:
    """在正在审的文件里按关键词找行，返回行号和原文。

    query 填关键词；不区分大小写。最多返回 40 行。
    """
    document = ctx.read("document", Document)
    found, truncated = text.search(document.text, query.query)
    return SearchMatches(matches=[SearchMatch(line=n, text=line) for n, line in found], truncated=truncated)
