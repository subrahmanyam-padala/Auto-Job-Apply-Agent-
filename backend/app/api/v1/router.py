from fastapi import APIRouter

from backend.app.api.v1 import applications, auth, gmail, jobs, preparations, profile, resumes

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(profile.router)
api_router.include_router(resumes.router)
api_router.include_router(jobs.router)
api_router.include_router(preparations.router)
api_router.include_router(gmail.router)
api_router.include_router(applications.router)
