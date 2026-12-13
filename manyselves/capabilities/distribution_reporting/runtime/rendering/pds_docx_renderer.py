"""Render an approved five-module agent report through the handoff DOCX core."""

from __future__ import annotations

import copy
import hashlib
import io
import re
import tempfile
from pathlib import Path
from typing import Callable

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part, XmlPart
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree
from PIL import Image, ImageOps
from pydantic import Field, field_validator, model_validator

from manyselves.capabilities.distribution_reporting.domain.claim_ledger import ClaimLedger
from manyselves.capabilities.distribution_reporting.domain.report_markdown import (
    CanonicalMarkdownTable,
    CanonicalReportContent,
    compose_canonical_markdown,
    strip_leading_module_heading,
)
from manyselves.capabilities.distribution_reporting.domain.taxonomy import REPORT_TAXONOMY
from manyselves.capabilities.distribution_reporting.runtime.models.agentic import StrictModel
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    REPORT_MODULE_IDS,
    SpecialTopicPlan,
)

from ..report_front_matter import DRAFT_SUFFIX, MISSING_COVER_VALUE
from ._ooxml import (
    canonical_docx,
    detach,
    iter_all_paragraphs,
    save_canonical_docx,
    set_fixed_core_properties,
    xe,
)
from .handoff_docx import HandoffDocxCore
from .rendered_docx_validator import validate_rendered_markdown_docx
from .report_footnotes import (
    FOOTNOTE_REFERENCE,
    citation_footnote_texts,
    markdown_with_footnotes,
    split_footnote_definitions,
)

_PLACEHOLDER = re.compile(r"X{3,}|〈[^〉]*〉")
_CLIENT_SLOT_WORDS = ("公司", "单位", "集团", "客户", "委托")
_SITE_SLOT_WORDS = ("地区", "地点", "厂区", "地址", "区域", "现场")
_EMPTY_FOOTNOTES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:footnote w:type="separator" w:id="0"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="1"><w:p><w:r>'
    "<w:continuationSeparator/></w:r></w:p></w:footnote></w:footnotes>"
)
_PHOTO_MAX_CM = 3.0
_PHOTO_COLUMN_TOKENS = ("图片", "照片")
_PHOTO_ID = re.compile(r"P-\d+")
_CELL_PHOTO_TOKEN = re.compile(r"\[\[PHOTO:([^\]]+)\]\]")


class ReportTable(StrictModel):
    title: str = Field(min_length=1)
    headers: list[str] = Field(min_length=1)
    rows: list[list[str]] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def rows_match_headers(self) -> "ReportTable":
        if not self.source_ids:
            raise ValueError("table requires at least one source id")
        if invalid := [i for i, row in enumerate(self.rows) if len(row) != len(self.headers)]:
            raise ValueError(f"table rows do not match header width: {invalid}")
        return self


class ReportPhoto(StrictModel):
    id: str = Field(min_length=1)
    path: Path
    caption: str = Field(min_length=1)
    source_id: str = Field(pattern=r"^E-")
    claim_ids: list[str] = Field(default_factory=list)
    submodule_id: str | None = None


class ApprovedReport(StrictModel):
    title: str = Field(min_length=1)
    assessment_background: str = Field(min_length=1)
    findings_overview: str = Field(min_length=1)
    regional_executive_summary: str = Field(min_length=1)
    module_narratives: dict[str, str]
    risk_summary: str = Field(min_length=1)
    improvement_action_plan: str = Field(min_length=1)
    special_topic_plan: SpecialTopicPlan | None = None
    special_topic_analysis: str | None = Field(default=None, min_length=1)
    ledger: ClaimLedger
    tables: list[ReportTable] = Field(default_factory=list)
    photos: list[ReportPhoto] = Field(default_factory=list)
    client_name: str | None = None
    site_name: str | None = None
    draft_notice: str | None = Field(default=None, min_length=1)

    @field_validator("module_narratives")
    @classmethod
    def has_complete_five_modules(cls, narratives: dict[str, str]) -> dict[str, str]:
        if set(narratives) != set(REPORT_MODULE_IDS):
            raise ValueError("approved report requires exactly modules 2.1-2.5")
        if any(not text.strip() for text in narratives.values()):
            raise ValueError("module narratives cannot be blank")
        return narratives

    @model_validator(mode="after")
    def assets_are_traceable(self) -> "ApprovedReport":
        if (self.special_topic_plan is None) != (self.special_topic_analysis is None):
            raise ValueError("special_topic_plan and special_topic_analysis must either both be present or both be absent")
        if self.special_topic_plan is not None and self.special_topic_analysis is not None:
            self.special_topic_plan.validate_analysis(self.special_topic_analysis)
        if {claim.module_id for claim in self.ledger.claims} != set(REPORT_MODULE_IDS):
            raise ValueError("approved report claim ledger requires exactly modules 2.1-2.5")
        source_ids = {s.id for s in self.ledger.sources}
        claims_by_id = {c.id: c for c in self.ledger.claims}
        claim_ids = set(claims_by_id)
        valid_submodules = {sid for mod in REPORT_TAXONOMY.values() for sid in mod.submodules}
        for photo in self.photos:
            if photo.source_id not in source_ids:
                raise ValueError(f"photo {photo.id} references unknown project source")
            if unknown := sorted(set(photo.claim_ids) - claim_ids):
                raise ValueError(f"photo {photo.id} references unknown claims: {unknown}")
            if photo.submodule_id is not None:
                if photo.submodule_id not in valid_submodules:
                    raise ValueError(f"photo {photo.id} references unknown submodule {photo.submodule_id}")
                if photo.claim_ids and not any(claims_by_id[cid].submodule_id == photo.submodule_id for cid in photo.claim_ids):
                    raise ValueError(f"photo {photo.id} submodule does not match its linked claims")
        for table in self.tables:
            if unknown := sorted(set(table.source_ids) - source_ids):
                raise ValueError(f"table {table.title} references unknown sources: {unknown}")
            if unknown := sorted(set(table.claim_ids) - claim_ids):
                raise ValueError(f"table {table.title} references unknown claims: {unknown}")
        return self


class PdsRenderResult(StrictModel):
    output_path: Path
    output_sha256: str
    citation_count: int
    table_count: int
    photo_count: int
    handoff_core_used: bool
    protected_prose_verified: bool
    validation_warnings: list[str] = Field(default_factory=list)


class PdsDocxRenderer:
    _canonical_docx = staticmethod(canonical_docx)

    def __init__(self, handoff_core: HandoffDocxCore):
        self.handoff_core = handoff_core

    def render(self, report: ApprovedReport, output_path: Path, *, approved_markdown: str | None = None, before_publish: Callable[[], None] | None = None) -> PdsRenderResult:
        """Render approved prose only and validate semantic preservation."""
        footnoted = markdown_with_footnotes(approved_markdown if approved_markdown is not None else self.delivery_markdown(report), citation_footnote_texts(report.ledger))
        cited_markdown, footnotes = split_footnote_definitions(footnoted)
        _, raw_docx = self.handoff_core.render_approved_prose(cited_markdown, filename=Path(output_path).name, report_model=None)
        document = Document(io.BytesIO(raw_docx))
        self._ensure_title(document, report.title)
        self._fill_cover(document, report)
        if report.draft_notice:
            self._mark_draft_headers(document, report.draft_notice)
        self._materialize_citations(document, footnotes)
        self._materialize_photos(document, report)
        set_fixed_core_properties(document, last_printed=True)

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix=f".{output_path.stem}-", suffix=".docx", dir=output_path.parent, delete=False) as tmp:
                tmp.write(save_canonical_docx(document))
                temporary_path = Path(tmp.name)
            warnings = validate_rendered_markdown_docx(temporary_path, cited_markdown, expected_title=report.title, reject_unresolved_tokens=True)
            if before_publish is not None:
                before_publish()
            temporary_path.replace(output_path)
            temporary_path = None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return PdsRenderResult(
            output_path=output_path,
            output_sha256=hashlib.sha256(output_path.read_bytes()).hexdigest(),
            citation_count=len(report.ledger.build_citation_plan().entries),
            table_count=len(report.tables),
            photo_count=len(report.photos),
            handoff_core_used=True,
            protected_prose_verified=not warnings,
            validation_warnings=warnings,
        )

    @staticmethod
    def delivery_markdown(report: ApprovedReport) -> str:
        """The one delivered Markdown: citations bound and written as footnotes."""
        return markdown_with_footnotes(report.ledger.bind_citations(PdsDocxRenderer._compose_markdown(report)), citation_footnote_texts(report.ledger))

    @staticmethod
    def _compose_markdown(report: ApprovedReport) -> str:
        photo_ids = {photo.id for photo in report.photos}
        module_narratives = {mid: PdsDocxRenderer._place_photo_tokens(strip_leading_module_heading(report.module_narratives[mid], mid), photo_ids) for mid in REPORT_MODULE_IDS}
        markdown = compose_canonical_markdown(
            CanonicalReportContent(
                title=report.title,
                assessment_background=report.assessment_background,
                findings_overview=report.findings_overview,
                regional_executive_summary=report.regional_executive_summary,
                module_narratives=module_narratives,
                risk_summary=report.risk_summary,
                improvement_action_plan=report.improvement_action_plan,
                special_topic_plan=report.special_topic_plan,
                special_topic_analysis=report.special_topic_analysis,
                tables=[CanonicalMarkdownTable(title=t.title, headers=t.headers, rows=t.rows, source_ids=t.source_ids) for t in report.tables],
            )
        )
        if not report.draft_notice:
            return markdown
        title, _, rest = markdown.partition("\n")
        return f"{title}\n\n{report.draft_notice}\n{rest}"

    @staticmethod
    def _place_photo_tokens(narrative: str, photo_ids: set[str]) -> str:
        """Turn photo ids in a table's 「现场图片」 column into image tokens."""
        if not photo_ids:
            return narrative
        output, photo_cols, in_table = [], [], False
        for line in narrative.splitlines():
            stripped = line.strip()
            if not stripped.startswith("|"):
                in_table = False
                output.append(line)
                continue
            cells = stripped.strip("|").split("|")
            if not in_table:
                in_table = True
                photo_cols = [i for i, c in enumerate(cells) if any(tok in c for tok in _PHOTO_COLUMN_TOKENS)]
                output.append(line)
                continue
            if not photo_cols or all(set(c.strip()) <= set("-: ") for c in cells):
                output.append(line)
                continue
            for i in photo_cols:
                if i < len(cells) and (ids := _PHOTO_ID.findall(cells[i])) and all(pid in photo_ids for pid in ids):
                    cells[i] = " " + " ".join(f"[[PHOTO:{pid}]]" for pid in ids) + " "
            output.append("|" + "|".join(cells) + "|")
        return "\n".join(output)

    @staticmethod
    def _materialize_citations(document: Document, footnote_texts: dict[int, str]) -> int:
        """Turn ``[^n]`` references into Word footnotes carrying their source text."""
        cited = [p for p in iter_all_paragraphs(document) if FOOTNOTE_REFERENCE.search(p.text)]
        if not cited:
            return 0
        part = PdsDocxRenderer._footnotes_part(document)
        root = part.element if isinstance(part, XmlPart) else parse_xml(part.blob)
        next_id = max([*(int(n.get(qn("w:id"))) for n in root.findall(qn("w:footnote"))), 1]) + 1
        count, seen = 0, set()
        for p in cited:
            if sum(len(FOOTNOTE_REFERENCE.findall(r.text)) for r in p.runs) != len(FOOTNOTE_REFERENCE.findall(p.text)):
                text = p.text
                for run in list(p.runs):
                    detach(run._r)
                p.add_run(text)
            for run in list(p.runs):
                pieces = FOOTNOTE_REFERENCE.split(run.text)
                if len(pieces) == 1:
                    continue
                run.text, anchor = pieces[0], run._r
                for i in range(1, len(pieces), 2):
                    num = int(pieces[i])
                    if num in seen:
                        ref = PdsDocxRenderer._clone_run(run, p, text=str(num), superscript=True)
                    else:
                        seen.add(num)
                        ref = PdsDocxRenderer._clone_run(run, p, footnote_id=next_id, superscript=True)
                        PdsDocxRenderer._append_footnote(root, next_id, footnote_texts.get(num) or f"来源{num}")
                        next_id += 1
                        count += 1
                    anchor.addnext(ref)
                    anchor = ref
                    if pieces[i + 1]:
                        nxt = PdsDocxRenderer._clone_run(run, p, text=pieces[i + 1])
                        anchor.addnext(nxt)
                        anchor = nxt
                if not run.text:
                    detach(run._r)
        if not isinstance(part, XmlPart):
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        return count

    @staticmethod
    def _footnotes_part(document: Document) -> Part:
        for rel in document.part.rels.values():
            if rel.reltype == RT.FOOTNOTES and not rel.is_external:
                return rel.target_part
        part = Part(PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, _EMPTY_FOOTNOTES.encode("utf-8"), document.part.package)
        document.part.relate_to(part, RT.FOOTNOTES)
        return part

    @staticmethod
    def _clone_run(source: Run, paragraph: Paragraph, *, text: str | None = None, footnote_id: int | None = None, superscript: bool = False):
        el = OxmlElement("w:r")
        if source._r.rPr is not None:
            el.append(copy.deepcopy(source._r.rPr))
        run = Run(el, paragraph)
        if text is not None:
            run.text = text
        if superscript:
            run.font.superscript = True
        if footnote_id is not None:
            xe("w:footnoteReference", {"w:id": str(footnote_id)}, el)
        return el

    @staticmethod
    def _append_footnote(root, footnote_id: int, text: str) -> None:
        fn = etree.SubElement(root, qn("w:footnote"), {qn("w:id"): str(footnote_id)})
        p = etree.SubElement(fn, qn("w:p"))
        etree.SubElement(etree.SubElement(p, qn("w:pPr")), qn("w:ind")).set(qn("w:firstLine"), "0")
        mark = etree.SubElement(p, qn("w:r"))
        etree.SubElement(etree.SubElement(mark, qn("w:rPr")), qn("w:vertAlign")).set(qn("w:val"), "superscript")
        etree.SubElement(mark, qn("w:footnoteRef"))
        body = etree.SubElement(p, qn("w:r"))
        etree.SubElement(etree.SubElement(body, qn("w:rPr")), qn("w:sz")).set(qn("w:val"), "18")
        content = etree.SubElement(body, qn("w:t"), {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
        content.text = f" {text}"

    @staticmethod
    def _fill_cover(document: Document, report: ApprovedReport) -> None:
        """Replace template cover placeholders with the report's own facts."""
        client, site = report.client_name or MISSING_COVER_VALUE, report.site_name or MISSING_COVER_VALUE
        base_title = report.title.removesuffix(DRAFT_SUFFIX)
        roots = [document.element.body, *(rel.target_part.element for rel in document.part.rels.values() if rel.reltype in {RT.HEADER, RT.FOOTER} and not rel.is_external)]
        for root in roots:
            for p in root.iter(qn("w:p")):
                if root is document.element.body and not any(a.tag == qn("w:txbxContent") for a in p.iterancestors()):
                    continue
                texts = [n for r in p.findall(qn("w:r")) for n in r.findall(qn("w:t"))]
                text = "".join(n.text or "" for n in texts)
                if not texts or not text.strip():
                    continue
                if _PLACEHOLDER.search(text):
                    val = client if any(w in text for w in _CLIENT_SLOT_WORDS) else site if any(w in text for w in _SITE_SLOT_WORDS) else _PLACEHOLDER.sub(MISSING_COVER_VALUE, text)
                elif text.strip() == base_title and report.title != base_title:
                    val = report.title
                else:
                    continue
                texts[0].text = val
                for n in texts[1:]:
                    n.text = ""

    @staticmethod
    def _mark_draft_headers(document: Document, notice: str) -> None:
        """Repeat the draft notice as a header line on every page."""
        headers = {id(rel.target_part): rel.target_part for rel in document.part.rels.values() if rel.reltype == RT.HEADER and not rel.is_external}
        for part in headers.values():
            el = OxmlElement("w:p")
            part.element.append(el)
            p = Paragraph(el, None)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(notice)
            run.font.size, run.font.bold, run.font.color.rgb = Pt(9), True, RGBColor(0xC0, 0x00, 0x00)

    @staticmethod
    def _ensure_title(document: Document, title: str) -> None:
        if any(p.text.strip() == title for p in document.paragraphs):
            return
        anchor = document.paragraphs[0] if document.paragraphs else document.add_paragraph()
        style = "Title" if "Title" in {s.name for s in document.styles} else "Normal"
        tp = anchor.insert_paragraph_before(title, style=style)
        tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in tp.runs:
            run.bold, run.font.size = True, Pt(18)

    @staticmethod
    def _materialize_photos(document: Document, report: ApprovedReport) -> None:
        """Replace photo tokens in table cells with the photos themselves."""
        photos = {photo.id: photo for photo in report.photos}
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    pids = _CELL_PHOTO_TOKEN.findall(cell.text)
                    if not pids or any(pid not in photos for pid in pids):
                        continue
                    for pid in pids:
                        if not photos[pid].path.is_file():
                            raise FileNotFoundError(f"report photo not found: {photos[pid].path}")
                    for p in cell.paragraphs[1:]:
                        detach(p._p)
                    first = cell.paragraphs[0]
                    for r in list(first.runs):
                        detach(r._r)
                    first.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                    for i, pid in enumerate(pids):
                        p = first if i == 0 else cell.add_paragraph()
                        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p.add_run().add_picture(io.BytesIO(photos[pid].path.read_bytes()), **PdsDocxRenderer._photo_fit_dimensions(photos[pid].path))

    @staticmethod
    def _photo_fit_dimensions(path: Path) -> dict[str, object]:
        with Image.open(path) as src:
            w, h = ImageOps.exif_transpose(src).size
        return {"width": Cm(_PHOTO_MAX_CM)} if (w <= 0 or h <= 0 or w >= h) else {"height": Cm(_PHOTO_MAX_CM)}
