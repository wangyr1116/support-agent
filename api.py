from fastapi import FastAPI
from pydantic import BaseModel
from pathlib import Path
from fastapi.responses import FileResponse
from agent import run_agent
from uuid import uuid4
from task_workflow import resume_task, start_task

app = FastAPI(title="Support Agent")


class QueryRequest(BaseModel):
    question: str
class TicketTaskRequest(BaseModel):
    ticket_id: str


@app.post("/ticket-tasks")
def create_ticket_task(request: TicketTaskRequest):
    task_id = uuid4().hex
    result = start_task(task_id, request.ticket_id)
    return {**result, "task_id": task_id}

@app.post("/ticket-tasks/{task_id}/resume")
def resume_ticket_task(task_id: str):
    return resume_task(task_id)

@app.post("/ask")
def ask(request: QueryRequest):
    result = run_agent(request.question)
    return result

@app.get("/")
def home():
    page = Path(__file__).resolve().parent / "static" / "index.html"
    return FileResponse(page)
