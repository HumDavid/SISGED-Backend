from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class CourseOut(BaseModel):
    id: UUID
    name: str

class CourseCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=100)