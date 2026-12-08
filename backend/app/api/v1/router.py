from fastapi import APIRouter

from app.api.v1 import executions, files, health, projects, runs, web

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(files.router)
api_v1_router.include_router(executions.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(web.router)
