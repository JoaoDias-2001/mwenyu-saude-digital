from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    status: str
    foreign_keys_enabled: bool
    journal_mode: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    demo_academic_mode: bool
    database: DatabaseHealth