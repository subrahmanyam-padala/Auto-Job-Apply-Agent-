from collections.abc import Sequence

from backend.app.schemas.preparations import (
    ApplicationEmail, ApplicationMaterials, CandidateContact, DraftPlan, EvidenceFact, FormAnswer,
    FormField, JobAnalysis, MessagePlan, PreparationOptions, ResumeDocument, ResumePlan, ResumeSection,
)

RESUME_SECTIONS = (
    ("skill_ids", "skill", "Technical Skills", 20),
    ("experience_ids", "experience", "Experience", 8),
    ("project_ids", "project", "Projects", 8),
    ("education_ids", "education", "Education", 6),
    ("certification_ids", "certification", "Certifications", 8),
)


class UnsupportedClaimError(ValueError):
    """A draft references missing evidence or contains text outside the verified rendering."""


def standard_plan(facts: list[EvidenceFact]) -> ResumePlan:
    return ResumePlan(**{
        field: [fact.id for fact in facts if fact.kind == kind][:limit]
        for field, kind, _, limit in RESUME_SECTIONS
    })


def validate_plan(plan: DraftPlan, facts: Sequence[EvidenceFact]) -> None:
    by_id = {fact.id: fact for fact in facts}
    selected_ids = set()
    for field, kind, _, _ in RESUME_SECTIONS:
        ids = getattr(plan.resume, field)
        if len(ids) != len(set(ids)):
            raise UnsupportedClaimError("A resume section repeats an evidence record.")
        for evidence_id in ids:
            if evidence_id not in by_id or by_id[evidence_id].kind != kind:
                raise UnsupportedClaimError("A resume section uses evidence that is unverified or assigned to the wrong section.")
        selected_ids.update(ids)
    if not selected_ids:
        raise UnsupportedClaimError("Select at least one verified resume entry.")
    focus = plan.message.focus_ids
    if len(focus) != len(set(focus)) or any(item not in selected_ids for item in focus):
        raise UnsupportedClaimError("Message highlights must reference distinct evidence selected for this resume.")


def _description(fact: EvidenceFact, detail: str) -> str:
    lines = list(dict.fromkeys(line.strip() for line in fact.detail.splitlines() if line.strip()))
    return ("\n" if detail == "full" else " ").join(lines)


def render_resume(plan: ResumePlan, facts: list[EvidenceFact], contact: CandidateContact) -> ResumeDocument:
    by_id = {fact.id: fact for fact in facts}
    sections = []
    for field, _, title, _ in RESUME_SECTIONS:
        entries = [by_id[item] for item in getattr(plan, field)]
        if entries:
            sections.append(ResumeSection(title=title, entries=[
                fact.model_copy(update={"detail": _description(fact, plan.detail)}) for fact in entries
            ]))
    return ResumeDocument(contact=contact, sections=sections)


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _message_highlights(plan: MessagePlan, facts: list[EvidenceFact]) -> list[str]:
    by_id = {fact.id: fact for fact in facts}
    highlights = []
    for evidence_id in plan.focus_ids:
        fact = by_id[evidence_id]
        line = _one_line(fact.label)
        if fact.context:
            line += f" ({_one_line(fact.context)})"
        highlights.append(line)
    return highlights


def _form_answers(
    fields: list[FormField], contact: CandidateContact, facts: list[EvidenceFact], resume: ResumeDocument,
) -> list[FormAnswer]:
    kinds = {
        FormField.SKILLS: "skill", FormField.EXPERIENCE: "experience", FormField.PROJECTS: "project",
        FormField.EDUCATION: "education", FormField.AVAILABILITY: "availability",
        FormField.WORK_AUTHORIZATION: "authorization",
    }
    contact_values = {FormField.NAME: contact.name, FormField.EMAIL: contact.email, FormField.PHONE: contact.phone}
    selected = [fact for section in resume.sections for fact in section.entries]
    personal = [fact for fact in facts if fact.kind in {"availability", "authorization"}]
    answers = []
    for field in dict.fromkeys(fields):
        if field in contact_values:
            answers.append(FormAnswer(field=field, answer=contact_values[field]))
            continue
        evidence = [fact for fact in [*selected, *personal] if fact.kind == kinds[field]]
        values = [f"{fact.label} ({fact.context})" if fact.context else fact.label for fact in evidence]
        answers.append(FormAnswer(
            field=field, answer="; ".join(values) or None, evidence_ids=[fact.id for fact in evidence],
        ))
    return answers


def render_application(
    analysis: JobAnalysis, plan: DraftPlan, options: PreparationOptions,
    facts: list[EvidenceFact], resume: ResumeDocument,
) -> ApplicationMaterials:
    company = _one_line(analysis.company)
    title = _one_line(analysis.title)
    contact = resume.contact
    name = _one_line(contact.name or contact.email)
    greeting = "Dear Hiring Team," if plan.message.greeting == "hiring_team" else "Dear Recruiting Team,"
    highlights = _message_highlights(plan.message, facts)
    evidence_ids = plan.message.focus_ids
    email_lines = [
        greeting, "", f'I’m applying for the "{title}" position at "{company}".',
    ]
    if highlights:
        email_lines.extend(["", "Relevant qualifications include " + "; ".join(highlights) + "."])
    email_lines.extend(["", "Thank you for considering my application.", "", "Best regards,", name])
    email = ApplicationEmail(
        subject=f"Application for {title}", body="\n".join(email_lines), evidence_ids=evidence_ids,
    )
    cover_letter = None
    if options.include_cover_letter or analysis.cover_letter_required:
        paragraphs = [greeting, f'I am writing to express interest in the "{title}" role at "{company}".']
        if highlights:
            paragraphs.append("I would bring the following qualifications to the role:\n"
                              + "\n".join(f"- {item}" for item in highlights))
        paragraphs.extend(["I would welcome the opportunity to discuss how I could contribute.",
                           f"Sincerely,\n{name}"])
        cover_letter = ApplicationEmail(
            subject=f"Cover letter for {title}", body="\n\n".join(paragraphs), evidence_ids=evidence_ids,
        )
    return ApplicationMaterials(
        resume=resume, email=email, cover_letter=cover_letter,
        form_answers=_form_answers(options.form_fields, contact, facts, resume),
    )


def validate_materials(
    materials: ApplicationMaterials, analysis: JobAnalysis, plan: DraftPlan, options: PreparationOptions,
    facts: list[EvidenceFact], contact: CandidateContact,
) -> None:
    validate_plan(plan, facts)
    expected = render_application(analysis, plan, options, facts, render_resume(plan.resume, facts, contact))
    if materials != expected:
        raise UnsupportedClaimError("Application text differs from the wording supported by the current evidence.")
