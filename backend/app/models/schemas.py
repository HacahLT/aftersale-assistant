from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)


class Ticket(BaseModel):
    id: str
    title: str
    status: str
    contact: str
    description: str
    priority: str
    assignee: str | None = None
    created_at: str
    updated_at: str
