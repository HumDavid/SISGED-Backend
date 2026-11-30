from uuid import UUID, uuid4

_COURSES = [
    {"id": UUID(int=1), "nome": "Ciência da Computação"},
    {"id": UUID(int=2), "nome": "Sistemas de Informação"},
]
def list_courses()-> list[dict]:
    return _COURSES

def find_course_by_id(course_id: UUID) -> dict | None:
    for course in _COURSES:
        if course["id"] == course_id:
            return course
    return None

def find_course_by_name(name:str) -> dict | None:
    for course in _COURSES:
        if course["nome"] == name:
            return course
    return None

def create_course(name:str) -> dict:
    course = {"id": uuid4(), "nome": name}
    _COURSES.append(course)
    return course

def delete_course(course_id = UUID) -> None:
    new_courses = []
    for course in _COURSES:
        if course["id"] != course_id:
            new_courses.append(course)
    _COURSES[:] = new_courses