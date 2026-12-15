"""Seed an isolated fictional candidate workspace without contacting external services."""

import argparse
import getpass
import os
from datetime import timedelta

import pymupdf
from pydantic import EmailStr, HttpUrl, TypeAdapter
from sqlalchemy import select

from backend.app.core.security import hash_password
from backend.app.db.session import SessionLocal
from backend.app.models.candidate import (
    CandidateEvidence, CandidateProfile, Education, EvidenceSourceType, Experience, ExperienceType,
    JobPreference, Project, Skill, SkillVerificationStatus, User, utcnow,
)
from backend.app.schemas.jobs import JobRequirements, ManualJob
from backend.app.services.job_discovery import DuplicateJobError, submit_manual_job

DEMO_EMAIL = "ananya@example.com"
JOBS = (
    ("Northstar Loom", "Backend Engineer", "Bengaluru, India", "hybrid", ["Python", "FastAPI"], ["Docker"], 0),
    ("Cedar Signal", "Python Platform Developer", "Remote", "remote", ["Python", "PostgreSQL"], ["Redis"], 1),
    ("Orbit Grove", "API Engineer", "Bengaluru, India", "hybrid", ["Python", "Git"], ["FastAPI"], 4),
    ("Velvet Circuit", "Data Engineering Associate", "Remote", "remote", ["SQL"], ["PostgreSQL", "Python"], 6),
    ("Amber Junction", "Junior Backend Developer", "Bengaluru, India", "on_site", ["Python"], ["Docker"], 10),
    ("Paper Lantern Systems", "Cloud Platform Engineer", "Remote", "remote", ["Kubernetes", "Python"], ["Docker"], 15),
    ("Mosaic Grove", "Python Automation Engineer", "Remote", "remote", ["Python", "Docker"], ["SQL"], 19),
    ("Slate Kestrel", "API Support Engineer", "Remote", "remote", ["Python", "Git"], ["SQL"], 22),
    ("Indigo Workshop", "Go Services Engineer", "Bengaluru, India", "hybrid", ["Go"], ["PostgreSQL"], 25),
)

DEMO_RESUME_LINES = [
    "Name: Ananya Patel", "Email: ananya@example.com", "Location: Bengaluru, India",
    "Skills: Python, FastAPI, PostgreSQL, SQL, Git", "Graduation year: 2023",
    "Preferred roles: Backend Engineer, API Engineer", "Preferred locations: Bengaluru, Remote",
    "Availability: Two weeks",
]


def demo_resume_pdf(lines: list[str] | None = None) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((52, 70), "\n".join(lines if lines is not None else DEMO_RESUME_LINES), fontsize=12)
        return pdf.tobytes()


def seed(email: str, password: str) -> None:
    email = TypeAdapter(EmailStr).validate_python(email).lower()
    if not 8 <= len(password.encode()) <= 72:
        raise ValueError("Use a demonstration password of 8–72 UTF-8 bytes.")
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            raise ValueError("That account already exists. Choose a fresh email for the fictional profile.")
        user = User(email=email, hashed_password=hash_password(password))
        skills = ["Python", "FastAPI", "PostgreSQL", "SQL", "Git"]
        user.profile = CandidateProfile(
            full_name="Ananya Patel", location="Bengaluru, India", graduation_year=2023,
            summary="Backend engineer building APIs and working with relational data.",
            skills=[Skill(name=name, verification_status=SkillVerificationStatus.VERIFIED) for name in skills],
            evidences=[CandidateEvidence(claim_type="skill", claim_text=name, source_type=EvidenceSourceType.CANDIDATE_CONFIRMED)
                       for name in skills],
            educations=[Education(institution="Example Institute of Technology", degree="B.Tech",
                                  field_of_study="Computer Science", end_year=2023, is_verified=True)],
            experiences=[Experience(company="Fictional Systems Studio", role="Backend Developer",
                                    experience_type=ExperienceType.EMPLOYMENT, is_current=True,
                                    description="Built Python APIs backed by PostgreSQL and wrote integration tests.",
                                    is_verified=True)],
            projects=[Project(title="Service Reliability Dashboard", description="Built a dashboard for service health checks.",
                              technologies=["FastAPI", "Python", "SQL"], is_verified=True)],
            job_preferences=JobPreference(preferred_roles=["Backend Engineer", "API Engineer"],
                                         preferred_locations=["Bengaluru", "Remote"], work_authorization="India"),
        )
        db.add(user)
        db.commit()
        user_id = user.id
        for company, role, place, workplace, required, preferred, age in JOBS:
            job = submit_manual_job(db, user_id, ManualJob(
                company=company, title=role, location=place, workplace=workplace, employment_type="Full-time",
                posted_on=utcnow().date() - timedelta(days=age),
                application_url=HttpUrl("https://example.com/careers/" + role.lower().replace(" ", "-")),
                description="Responsibilities:\nBuild reliable services and maintain clear API documentation.\n"
                            "Qualifications:\nCollaborate on code review and delivery with the engineering team.",
                requirements=JobRequirements(required_skills=required, preferred_skills=preferred),
            ))
            job.discovered_at = utcnow() - timedelta(days=age)
            db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a fictional demonstration account and private sample jobs.")
    parser.add_argument("--email", default=DEMO_EMAIL)
    args = parser.parse_args()
    try:
        seed(args.email, os.environ.get("DEMO_PASSWORD") or getpass.getpass("Choose a demo account password: "))
    except (ValueError, DuplicateJobError) as exc:
        parser.error(str(exc))
    print(f"Fictional account created for {args.email}. Sign in with the password you chose.")


if __name__ == "__main__":
    main()
