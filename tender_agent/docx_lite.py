"""docx_lite.py: write a plain Word (.docx) file with the standard library only.

Enough for letters: paragraphs with bold and underlined runs, alignment, indents,
a right tab stop, a rule under a paragraph and page breaks. The text comes in the
same small markup the PDF uses: &amp; &lt; &gt;, <b>..</b>, and <u ...>..</u> for a
blank to fill by hand.
"""

from __future__ import annotations

import html
import re
import zipfile
from xml.sax.saxutils import escape

PAGE_W, PAGE_H = 11906, 16838  # A4 in twentieths of a point
MARGIN = 1134  # 20 mm
TEXT_W = PAGE_W - 2 * MARGIN
BLANK = "_" * 22
FONT = "Times New Roman"

_TAG = re.compile(r"(<[^>]*>)")


def runs(markup: str, size: float = 11, bold: bool = False) -> str:
    """The w:r elements for one line of markup."""
    out, b, u = [], bold, False
    for part in _TAG.split(markup or ""):
        if not part:
            continue
        if part.startswith("<"):
            tag = part.strip("<>/ ").split()[0].lower() if part.strip("<>/ ") else ""
            closing = part.startswith("</")
            if tag == "b":
                b = bold if closing else True
            elif tag == "u":
                u = not closing
            elif tag in ("br",):
                out.append("<w:r><w:br/></w:r>")
            continue
        text = html.unescape(part)
        if u and not text.replace(" ", "").strip():
            text = BLANK  # a ruled blank in the PDF becomes a line to write on
        text = text.replace(" ", " ")
        props = "<w:b/>" if b else ""
        props += '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (round(size * 2), round(size * 2))
        for i, piece in enumerate(text.split("\t")):
            if i:
                out.append("<w:r><w:tab/></w:r>")
            if piece:
                out.append('<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (props, escape(piece)))
    return "".join(out)


def para(markup: str = "", *, size: float = 11, bold: bool = False, align: str | None = None,
         before: float = 0, after: float = 6, left: float = 0, hanging: float = 0, rule: float = 0,
         double_rule: bool = False, right_tab: bool = False, page_break: bool = False,
         keep_next: bool = False, line: float = 1.15, tab: float = 0) -> str:
    """One w:p. Sizes in points, indents in millimetres. tab is a left tab stop, in millimetres from the margin."""
    ppr = []
    if keep_next:
        ppr.append("<w:keepNext/>")
    if page_break:
        ppr.append("<w:pageBreakBefore/>")
    if rule or double_rule:
        kind = "double" if double_rule else "single"
        ppr.append('<w:pBdr><w:bottom w:val="%s" w:sz="%d" w:space="4" w:color="000000"/></w:pBdr>'
                   % (kind, 6 if double_rule else max(2, round(rule * 8))))
    stops = ['<w:tab w:val="left" w:pos="%d"/>' % round(tab * 56.7)] if tab else []
    if right_tab:
        stops.append('<w:tab w:val="right" w:pos="%d"/>' % TEXT_W)
    if stops:
        ppr.append("<w:tabs>%s</w:tabs>" % "".join(stops))
    ppr.append('<w:spacing w:before="%d" w:after="%d" w:line="%d" w:lineRule="auto"/>'
               % (round(before * 20), round(after * 20), round(line * 240)))
    if left or hanging:
        tw = lambda mm_: round(mm_ * 56.7)  # noqa: E731
        ppr.append('<w:ind w:left="%d"%s/>' % (tw(left), ' w:hanging="%d"' % tw(hanging) if hanging else ""))
    if align:
        ppr.append('<w:jc w:val="%s"/>' % {"center": "center", "right": "right", "justify": "both"}.get(align, "left"))
    half = round(size * 2)  # the paragraph mark too: an empty paragraph takes its height from it
    ppr.append('<w:rPr><w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr>' % (half, half))
    return "<w:p><w:pPr>%s</w:pPr>%s</w:p>" % ("".join(ppr), runs(markup, size, bold))


_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:cs="{f}" w:eastAsia="{f}"/>
<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-IN"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
</w:styles>""".replace("{f}", FONT)

_CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator></cp:coreProperties>"""


def write(path: str, paragraphs: list[str], title: str = "", author: str = "") -> None:
    body = "".join(paragraphs) + (
        '<w:sectPr><w:pgSz w:w="%d" w:h="%d"/><w:pgMar w:top="%d" w:right="%d" w:bottom="%d" w:left="%d" '
        'w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>' % (PAGE_W, PAGE_H, MARGIN, MARGIN, MARGIN, MARGIN))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>%s</w:body></w:document>' % body)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", _STYLES)
        z.writestr("docProps/core.xml", _CORE.format(title=escape(title), author=escape(author)))
