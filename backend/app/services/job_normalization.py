import re
from html import unescape
from html.parser import HTMLParser

from backend.app.schemas.jobs import JobRequirements, Workplace


class _DescriptionParser(HTMLParser):
    blocks = {"p", "br", "li", "ul", "ol", "div", "section", "h1", "h2", "h3", "h4", "tr"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template"} and self.hidden is None:
            self.hidden = tag
        if tag in self.blocks and self.hidden is None:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == self.hidden:
            self.hidden = None
        if tag in self.blocks and self.hidden is None:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.hidden is None:
            self.parts.append(data)


def plain_description(html: str) -> str:
    parser = _DescriptionParser()
    parser.feed(unescape(html))
    parser.close()
    return "\n".join(
        cleaned for line in "".join(parser.parts).splitlines() if (cleaned := " ".join(line.split()))
    )


def normalized(text: str) -> str:
    return " ".join(text.casefold().split())


def skill_key(name: str) -> str:
    key = normalized(name)
    return {"postgres": "postgresql", "k8s": "kubernetes", "nodejs": "node.js"}.get(key, key)


def degree_level(name: str) -> str | None:
    key = re.sub(r"[^a-z0-9]", "", name.casefold())
    for degree, names in {
        "high_school": {"highschool", "highschooldiploma", "secondaryschool"},
        "associate": {"associate", "associates", "associatedegree", "aa", "aas"},
        "bachelor": {"bachelor", "bachelors", "bachelordegree", "bachelorsdegree", "btech", "be",
                     "bs", "bsc", "ba", "bca", "beng", "bacheloroftechnology", "bachelorofscience",
                     "bachelorofengineering", "bachelorofarts", "bachelorofcomputerapplications"},
        "master": {"master", "masters", "masterdegree", "mastersdegree", "mtech", "me", "ms",
                   "msc", "ma", "mba", "mca", "meng", "masterofscience", "masterofengineering",
                   "masteroftechnology", "masterofbusinessadministration"},
        "doctorate": {"doctorate", "doctoraldegree", "phd", "doctorofphilosophy"},
    }.items():
        if key in names:
            return degree
    return None


def workplace_type(value: str | None) -> Workplace | None:
    label = normalized(value or "").replace("-", " ").replace("_", " ")
    if label == "remote":
        return "remote"
    if label == "hybrid":
        return "hybrid"
    if label in {"on site", "onsite"}:
        return "on_site"
    return None


def extract_requirements(description: str) -> JobRequirements:
    """Read explicit labels and simple mandatory qualification statements."""
    values: dict = {"review_required": True}
    section = ""
    for line in description.splitlines():
        line = line.strip(" \t•-*")
        label, separator, content = line.partition(":")
        key = normalized(label).replace("-", " ")
        content = content.strip()
        if key in {"required qualifications", "minimum qualifications", "requirements",
                   "mandatory qualifications", "what you'll need"} and not content:
            section = "required"
        elif key in {"preferred qualifications", "preferred requirements", "nice to have"}:
            section = "preferred"
        elif key in {"responsibilities", "what you'll do", "benefits", "about us"} or (
            separator and not content
        ):
            section = ""
        if separator and key in {"required skills", "mandatory skills", "preferred skills"}:
            if not re.search(r"\b(?:or|such as|equivalent|preferred|optional|desired)\b|/", content, flags=re.I):
                skills = re.split(r"\s*(?:[,;]|\band\b)\s*", content.rstrip("."), flags=re.I)
                field = "preferred_skills" if key == "preferred skills" else "required_skills"
                values.setdefault(field, []).extend(skill.strip() for skill in skills if 0 < len(skill.strip()) <= 120)
        if separator and key == "work authorization" and 0 < len(content) <= 255:
            if not re.search(r"\b(?:or|and|sponsor|sponsorship)\b", content, flags=re.I):
                values["work_authorization"] = content
        if separator and key in {"graduation year", "graduation years"}:
            years = re.fullmatch(r"(19\d{2}|20\d{2}|21\d{2})(?:\s*(?:[-–]|to)\s*(19\d{2}|20\d{2}|21\d{2}))?", content)
            if years and int(years[1]) <= int(years[2] or years[1]):
                values.update(graduation_year_min=int(years[1]), graduation_year_max=int(years[2] or years[1]))
        degree_text = content if key in {"minimum degree", "required education"} else line
        required_degree = re.fullmatch(
            r"(?P<degree>.+?)(?: in (?P<field>[\w .-]+))?",
            re.sub(r"\s+(?:is )?required$", "", degree_text.rstrip("."), flags=re.I),
            flags=re.I,
        )
        explicit = key in {"minimum degree", "required education"} or section == "required"
        has_alternative = re.search(r"\b(?:or equivalent|or experience|or comparable)\b", degree_text, re.I)
        if required_degree and not has_alternative and (explicit or line.casefold().rstrip(".").endswith(" required")):
            degree = degree_level(required_degree["degree"])
            if degree and "minimum_degree" not in values:
                values["minimum_degree"] = degree
                field = required_degree["field"]
                if field and len(field.strip()) <= 255 and not re.search(r"\b(?:or|and|related|equivalent)\b", field, re.I):
                    values["fields_of_study"] = [field.strip()]
        if section == "preferred" and key not in {"minimum experience", "required experience"}:
            continue
        experience = re.fullmatch(
            r"(?:at least\s+|minimum(?: of)?\s+)?(\d{1,2}(?:\.\d)?)\+?\s+years?"
            r"(?:\s+of (?:professional |work )?experience)?(?:\s+(required|is required))?[.]?",
            content if key in {"minimum experience", "required experience"} else line,
            flags=re.I,
        )
        if experience and (key in {"minimum experience", "required experience"}
                           or section == "required" or experience[2]):
            years = float(experience[1])
            if years <= 60:
                values["minimum_experience_years"] = max(years, values.get("minimum_experience_years", 0))
    for field in ("required_skills", "preferred_skills"):
        values[field] = list(dict.fromkeys(values.get(field, [])))[:100]
    return JobRequirements.model_validate(values)
