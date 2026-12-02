from fastapi import FastAPI

from app.api import admin_courses, admin_markup, enrollments, hr, recommendations



app = FastAPI(title="DPO service")
app.include_router(admin_courses.router)
app.include_router(admin_markup.router)
app.include_router(recommendations.router)
app.include_router(enrollments.router)
app.include_router(hr.router)


@app.get("/health")
def health():
    return {"status": "ok"}