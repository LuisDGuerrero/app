import uuid
from datetime import datetime, timezone
from pathlib import Path as FilePath
from typing import Annotated
from fastapi import FastAPI, File, HTTPException, Path, UploadFile, Query, status
from enum import StrEnum
from fastapi.middleware.cors import CORSMiddleware
from app.config import get_settings
from app.schemas import (
    TaskCreate,
    TaskPriority,
    TaskPublic,
    TaskStatus,
    TaskUpdate,
    AttachmentPublic,
    ProjectCreate,
    ProjectPublic,
)

settings = get_settings()

""" # Constantes de almacenamiento (en el Subcapítulo 3.5 las llevaremos a .env con pydantic-settings)
UPLOAD_DIR = FilePath("uploads/pdfs")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB máximo """

# *1. Instanciamos la aplicación definiendo los metadatos del contrato OpenAPI (en inglés técnico)
app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    debug=settings.debug,
)  # *====================================================================================================

origins = ["http://localhost:5500"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
MAX_FILE_SIZE_BYTES = settings.max_upload_size_mb * 1024 * 1024


# ?  --- DATOS INICIALES EN MEMORIA (Proyectos 1:N Tareas, y Dependencias entre Tareas) ---
PROJECTS = [
    {
        "id": 1,
        "name": "Cloud Migration 2026",
        "is_active": True,
        "code": "Z72IAW6CV2",
        "created_at": datetime(2024, 6, 1, 10, 0, tzinfo=timezone.utc),
    },
    {
        "id": 2,
        "name": "Mobile App Redesign",
        "is_active": True,
        "code": "Z72IAW6HB0",
        "created_at": datetime(2024, 8, 1, 11, 0, tzinfo=timezone.utc),
    },
]

TASKS = [
    {
        "id": 1,
        "title": "Architecture & Security Audit",
        "status": "completed",
        "priority": "high",
        "project_id": 1,
        "is_start_node": True,
        "is_end_node": False,
        "depends_on": [],  # Tarea de inicio: no depende de ninguna otra
        "assignees": ["ana.dev", "carlos.sec"],
        "estimated_hours": 10,
        "created_at": datetime(2024, 6, 1, 10, 0, tzinfo=timezone.utc),
        "attachments": [],
        "_internal_audit": "CONFIDENTIAL_AUTO",  # Ocultado automáticamente por TaskPublic
    },
    {
        "id": 2,
        "title": "Database Schema Provisioning",
        "status": "in_progress",
        "priority": "high",
        "project_id": 1,
        "is_start_node": False,
        "is_end_node": False,
        "depends_on": [1],  # Requiere que la Tarea 1 esté completada
        "assignees": ["ana.dev"],
        "estimated_hours": 8,
        "created_at": datetime(2024, 6, 1, 14, 0, tzinfo=timezone.utc),
        "attachments": [],
        "_internal_audit": "CONFIDENTIAL_AUTO",  # Ocultado automáticamente por TaskPublic
    },
    {
        "id": 3,
        "title": "Final Production Deployment",
        "status": "pending",
        "priority": "medium",
        "project_id": 1,
        "is_start_node": False,
        "is_end_node": True,
        "depends_on": [1, 2],  # Tarea final: depende de las tareas 1 y 2
        "assignees": ["carlos.sec", "elena.ops"],
        "estimated_hours": 6,
        "created_at": datetime(2024, 6, 2, 1, 0, tzinfo=timezone.utc),
        "attachments": [],
        "_internal_audit": "CONFIDENTIAL_AUTO",  # Ocultado automáticamente por TaskPublic
    },
]

# ?  Alias reutilizables con Annotated para validar IDs positivos en las rutas
TaskIdPath = Annotated[
    int,
    Path(
        gt=0,
        title="Task ID",
        description="Unique positive integer identifier of the task",
    ),
]

ProjectIdPath = Annotated[
    int,
    Path(
        gt=0,
        title="Project ID",
        description="Unique positive integer identifier of the project",
    ),
]


@app.get("/health", tags=["System"])
async def health_check() -> dict:
    """Return service status and active environment configuration."""
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "version": settings.api_version,
        "environment": settings.environment,
        "max_upload_size_mb": settings.max_upload_size_mb,
    }


# ? =======================================    Filtrador De Tareas    ===============================================
@app.get("/tasks", tags=["Tasks"])
async def get_tasks(
    # Los valores de consulta opcionales se inicializan en None
    project_id: Annotated[
        int,
        Path(
            gt=0,
            title="Project ID",
            description="Unique positive integer identifier of the project",
        ),
    ] = None,
    status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
    search: Annotated[
        str | None,
        Query(max_length=50, description="Case-insensitive search by task title"),
    ] = None,
    # Parámetros de paginación robustos
    skip: Annotated[
        int, Query(ge=0, description="Number of tasks to skip (offset)")
    ] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum number of tasks to return")
    ] = 20,
    assignee: Annotated[
        str | None,
        Query(
            min_length=3,
            max_length=30,
            description="Filter tasks assigned to a specific username",
        ),
    ] = None,
) -> list[dict]:
    """Retrieve all tasks."""
    filtered_tasks = TASKS

    # Aplicar filtros secuencialmente si han sido enviados en la consulta
    if project_id:
        filtered_tasks = [
            task for task in filtered_tasks if task["project_id"] == project_id
        ]

    if status:
        filtered_tasks = [task for task in filtered_tasks if task["status"] == status]
    if priority:
        filtered_tasks = [
            task for task in filtered_tasks if task["priority"] == priority
        ]
    if search:
        search_lower = search.lower()
        filtered_tasks = [
            task for task in filtered_tasks if search_lower in task["title"].lower()
        ]
    if assignee:
        filtered_tasks = [
            task for task in filtered_tasks if assignee in task["assignees"]
        ]

    # Retornar el fragmento paginado: desde offset (skip) hasta offset + limit
    return filtered_tasks[skip : skip + limit]


# ? 1. Ruta estática (¡siempre antes que /tasks/{task_id}!)
@app.get("/tasks/start-nodes", tags=["Tasks"])
async def get_start_node_tasks() -> list[dict]:
    """Retrieve all initial tasks (start nodes) that have no prior dependencies."""
    return [task for task in TASKS if task["is_start_node"]]


# ? 2. Ruta dinámica: Obtener una tarea por su ID o devolver 404 Not Found
@app.get("/tasks/{task_id}", tags=["Tasks"])
async def get_task_by_id(task_id: TaskIdPath) -> dict:
    """Retrieve a single task by its unique ID. Raises 404 if not found."""
    for task in TASKS:
        if task["id"] == task_id:
            return task

    # Si termina el bucle sin éxito, lanzamos un error HTTP 404 en formato JSON
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task with id {task_id} not found",
    )


# ? 3. Ruta anidada (Relación 1:N): Obtener las tareas de un proyecto concreto
@app.get("/projects/{project_id}/tasks", tags=["Projects"])
async def get_tasks_by_project(project_id: ProjectIdPath) -> list[dict]:
    """List all tasks belonging to a specific project ID."""
    # Primero verificamos si el proyecto padre existe
    project_exists = any(p["id"] == project_id for p in PROJECTS)
    if not project_exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project with id {project_id} not found",
        )
    return [task for task in TASKS if task["project_id"] == project_id]


# ? 4. Ruta lista de dependencias de tareas
@app.get("/tasks/{task_id}/dependencies", tags=["Tasks"])
# task_id: TaskIdPath es el tipo aceptado del enum |||| y list[dict] es el tipo q devolvemos
async def get_tasks_dependencies(task_id: TaskIdPath) -> list[dict]:
    for task in TASKS:
        if task["id"] == task_id:
            # Si la tarea exixte pero es una tarea inicial del flujo
            if task["is_start_node"] == True:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Start node tasks do not have prior dependencies",
                )
            dependency_ids = task["depends_on"]
            return [t for t in TASKS if t["id"] in dependency_ids]

    # Si termina el bucle sin éxito, lanzamos un error HTTP 404 en formato JSON
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task with id {task_id} not found",
    )


# ? 5. Ruta que comprueba si una tarea esta lista para ser realizada
@app.get("/tasks/{task_id}/readiness", tags=["Tasks"])
async def get_tasks_readiness(task_id: TaskIdPath) -> dict:
    """Return if the task is ready to start (ALL tasks that depends are completed)"""
    can_start = True
    blocking_task_ids = []
    for task in TASKS:
        if task["id"] == task_id:
            if not task["is_start_node"]:
                dependencies_id = task["depends_on"]
                for task_dep in TASKS:
                    if (
                        task_dep["id"] in dependencies_id
                        and task_dep["status"] != "completed"
                    ):
                        can_start = False
                        blocking_task_ids.append(task_dep["id"])
            return {
                "task_id": task.id,
                "title": task["title"],
                "can_start": can_start,
                "blocking_task_ids": blocking_task_ids,
            }
    # Si termina el bucle sin éxito, lanzamos un error HTTP 404 en formato JSON
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task with id {task_id} not found",
    )


@app.post(
    "/tasks",
    tags=["Tasks"],
    response_model=TaskPublic,
    status_code=status.HTTP_201_CREATED,
)
async def created_task(task_in: TaskCreate) -> dict:
    """Create a new task in pending status and assign a server-generated ID."""
    new_id = max((t["id"] for t in TASKS), default=0) + 1

    # Convertimos el DTO de entrada a diccionario y añadimos los campos del servidor
    new_task = {
        **task_in.model_dump(),
        "id": new_id,
        "status": TaskStatus.PENDING,
        "created_at": datetime.now(timezone.utc),
        "attachments": [],
        "_internal_audit": "CONFIDENTIAL_AUTO",
    }
    TASKS.append(new_task)
    return (
        new_task  # FastAPI filtra "_internal_audit" gracias a response_model=TaskPublic
    )


# --- 2. UPDATE PARCIAL: Modificar solo los campos enviados (PATCH /tasks/{task_id}) ---
@app.patch(
    "/tasks/{task_id}",
    response_model=TaskPublic,
    tags=["Tasks"],
)
async def update_task(task_id: TaskIdPath, task_in: TaskUpdate) -> dict:
    """Partially update an existing task using exclude_unset=True."""
    for task in TASKS:
        if task["id"] == task_id:
            # Extraemos SOLO las propiedades que el cliente envió en su JSON
            update_data = task_in.model_dump(exclude_unset=True)
            task.update(update_data)
            return task

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task with id {task_id} not found",
    )


# --- 3. DELETE: Eliminar una tarea (DELETE /tasks/{task_id} -> 204 No Content) ---
@app.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Tasks"],
)
async def delete_task(task_id: TaskIdPath) -> None:
    """Prevent DELETE if more tasks depends of the selected task."""
    dependent_ids = [t["id"] for t in TASKS if task_id in t["depends_on"]]
    if dependent_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete task {task_id} because tasks {dependent_ids} depend on it",
        )

    """Delete a task by ID. Returns 204 No Content with an empty body."""
    for index, task in enumerate(TASKS):
        if task["id"] == task_id:
            TASKS.pop(index)
            return None

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task with id {task_id} not found",
    )


@app.post(
    "/tasks/{task_id}/attachments",
    response_model=AttachmentPublic,
    status_code=status.HTTP_201_CREATED,
    tags=["Attachments"],
)
async def upload_task_attachment(
    task_id: TaskIdPath,
    file: Annotated[
        UploadFile,
        File(description="PDF document (technical spec or evidence, max 5 MB)"),
    ],
) -> dict:
    """Attach a validated PDF file to an existing task."""
    # 0. Verificar que la tarea destino existe
    target_task = next((t for t in TASKS if t["id"] == task_id), None)
    if not target_task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task with id {task_id} not found",
        )

    # 1ª Barrera: Validar tipo MIME y extensión .pdf
    safe_original_name = FilePath(file.filename or "document.pdf").name
    if (
        file.content_type != "application/pdf"
        or not safe_original_name.lower().endswith(".pdf")
    ):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only valid PDF files (application/pdf) are allowed",
        )

    # Leer los bytes de forma asíncrona sin bloquear el Event Loop
    content = await file.read()

    # 2ª Barrera: Controlar tamaño máximo permitido (máx. 5 MB y no vacío)
    file_size = len(content)
    if file_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file cannot be empty",
        )
    if file_size > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds the maximum allowed size of {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB",
        )

    # 3ª Barrera: Verificar Magic Bytes reales de un documento PDF (%PDF-)
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF file signature (corrupted or spoofed file)",
        )

    # 4ª Barrera: Renombrar con UUID4 para evitar Path Traversal y colisiones en disco
    stored_filename = f"task_{task_id}_{uuid.uuid4().hex}.pdf"
    destination_path = settings.upload_dir / stored_filename
    destination_path.write_bytes(content)

    # Registrar los metadatos en la lista de adjuntos de la tarea
    attachment_id = len(target_task["attachments"]) + 1
    attachment_record = {
        "id": attachment_id,
        "task_id": task_id,
        "original_filename": safe_original_name,
        "stored_filename": stored_filename,
        "content_type": file.content_type,
        "file_size_bytes": file_size,
        "uploaded_at": datetime.now(timezone.utc),
    }
    target_task["attachments"].append(attachment_record)
    return attachment_record


@app.post(
    "/projects",
    status_code=status.HTTP_201_CREATED,
    # Aqui es ProjectPublic pq estamos pensando en la respuesta al cliente
    response_model=ProjectPublic,
)
# Aqui es ProjectCreate pq estamos recibiendo un proyecto como argumento
async def create_proyect(project: ProjectCreate) -> dict:
    # Verifico si existe alguna coincidencia dentro de PROJECTS
    existe = any(existing["code"] == project.code for existing in PROJECTS)
    if existe:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Project code already exists"
        )

    # Verifico el id con valor mas alto contenido en Projects y le sumo 1
    new_id = max((t["id"] for t in PROJECTS), default=0) + 1
    # Creo el Proyecto si no existe con los valores definidos en ProjectPublic
    new_project = {
        **project.model_dump(),
        "id": new_id,
        "created_at": datetime.now(timezone.utc),
    }
    # Añado el proyecto
    PROJECTS.append(new_project)
    return new_project


""" @app.get(
    "/tasks/{task_id}/attachments",
    response_model=AttachmentPublic,
    status_code=status.HTTP_302_FOUND,
    tags=["Attachments"],
)
async def get_pdf_task_list(project_id: ProjectIdPath):
    return """
