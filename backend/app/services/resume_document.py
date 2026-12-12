from html import escape
from io import BytesIO

import pymupdf

from backend.app.schemas.preparations import ResumeDocument

STYLES = """
body { font-family: sans-serif; color: #182433; font-size: 10.5pt; line-height: 1.35; margin: 0; }
h1 { font-size: 25pt; margin: 0 0 4pt; color: #103452; }
h2 { font-size: 13pt; margin: 14pt 0 4pt; color: #103452; page-break-after: avoid; }
h3 { font-size: 10.5pt; margin: 6pt 0 1pt; page-break-after: avoid; }
p { margin: 0 0 4pt; }
.contact, .context { color: #425466; font-size: 9.5pt; }
.summary { margin-top: 3pt; }
"""


def render_resume_pdf(resume: ResumeDocument) -> bytes:
    contact = resume.contact
    name = contact.name or contact.email
    contacts = [contact.email] if name != contact.email else []
    if contact.phone:
        contacts.append(contact.phone)
    blocks = [f"<h1>{escape(name)}</h1>"]
    if contacts:
        blocks.append(f'<p class="contact">{escape(" | ".join(contacts))}</p>')
    for section in resume.sections:
        blocks.append(f"<h2>{escape(section.title)}</h2>")
        if section.title == "Technical Skills":
            blocks.append(f'<p class="summary">{escape(", ".join(fact.label for fact in section.entries))}</p>')
            continue
        for fact in section.entries:
            blocks.append(f"<h3>{escape(fact.label)}</h3>")
            if fact.context:
                blocks.append(f'<p class="context">{escape(fact.context)}</p>')
            if fact.detail:
                lines = "<br />".join(escape(line) for line in fact.detail.splitlines())
                blocks.append(f"<p>{lines}</p>")

    story = pymupdf.Story(html="<html><body>" + "".join(blocks) + "</body></html>", user_css=STYLES)
    page = pymupdf.paper_rect("a4")
    content = pymupdf.Rect(48, 48, page.width - 48, page.height - 48)
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    try:
        more = True
        pages = 0
        while more:
            more, filled = story.place(content)
            pages += 1
            if pages > 80 or (more and pymupdf.Rect(filled).is_empty):
                raise ValueError("The resume exceeds the PDF layout limit.")
            story.draw(writer.begin_page(page))
            writer.end_page()
    finally:
        writer.close()
    return buffer.getvalue()
