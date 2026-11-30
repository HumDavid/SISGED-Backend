from uuid import UUID
from . import repository

class CourseNotFound(Exception):
    pass


class CourseAlreadyExists(Exception):
    pass


def list_courses() -> list[dict]:
    return sorted(repository.list_courses(), key=lambda course: course["nome"])

def get_course(course_id: UUID) -> dict:
    course = repository.find_course_by_id(course_id)
    if course is None: 
        raise CourseNotFound()
    return course

def create_course(name:str) -> dict:
    if repository.find_course_by_name(name) is not None:
        raise CourseAlreadyExists() 
    return repository.create_course(name)

def delete_course(course_id: UUID) -> None:
    get_course(course_id)
    return repository.delete_course(course_id)