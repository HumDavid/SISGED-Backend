from uuid import UUID
from fastapi import APIRouter, HTTPException, status

from . import service
from .schemas import CourseCreate, CourseOut

router = APIRouter(prefix="/cursos", tags=["Cursos"])

@router.get("", response_model=list[CourseOut])
def list_courses():
    return service.list_courses()

@router.get("/{course_id}", response_model=CourseOut)
def get_course(course_id:UUID):
    try:
        return service.get_course(course_id)
    except service.CourseNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Curso não encontrado")
    
@router.post("", response_model=CourseOut, status_code=status.HTTP_201_CREATED)
def createCourse(data:CourseCreate):
    try:
        return service.create_course(data.name)
    except service.CourseAlreadyExists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Já existe um curso com esse nome.")
    
@router.delete("/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
def deleteCourse(course_id: UUID):
    try:
        service.delete_course(course_id)
    except service.CourseNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Curso não encontrado.")