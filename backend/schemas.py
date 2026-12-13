from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator,
)


PersonaName = Literal["trainer", "nutri", "combined"]
AgentName = Literal["trainer", "nutri"]
ParticipatingAgents = Annotated[list[AgentName] | None, Field(default=None, exclude_if=lambda value: value is None)]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"message": "Составь план тренировок и рацион на неделю"}]})

    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]


class Source(BaseModel):
    url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source: str
    pages: str | None
    page: int | None

    @field_validator("pages")
    @classmethod
    def normalize_unknown_pages(cls, pages: str | None) -> str | None:
        return None if pages == "-" else pages


class ChatResponse(BaseModel):
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    allowed: bool
    sources: list[Source]
    agents: ParticipatingAgents


class ErrorResponse(BaseModel):
    detail: str


class DialogCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ] = "Новый диалог"
    demo: bool = Field(
        default=False,
        description="Добавить тестовые записи памяти и действия при создании",
    )
    persona: PersonaName | None = Field(
        default=None,
        description="Чат-персона: trainer (тренер) nutri (нутрициолог) или combined (совместный чат)",
    )


class Dialog(BaseModel):
    id: UUID
    title: str
    demo: bool
    created_at: AwareDatetime
    persona: PersonaName | None = Field(default=None, exclude_if=lambda value: value is None)


class Message(BaseModel):
    id: UUID
    content: str
    created_at: AwareDatetime


class UserMessage(Message):
    role: Literal["user"]


class AssistantMessage(Message):
    role: Literal["assistant"]
    allowed: bool
    sources: list[Source]
    agents: ParticipatingAgents


HistoryMessage = Annotated[UserMessage | AssistantMessage, Field(discriminator="role")]


class MessageExchange(BaseModel):
    pending_action_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    user_message: UserMessage
    assistant_message: AssistantMessage


class MemoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class MemoryItem(BaseModel):
    id: UUID
    content: str
    is_demo: bool
    updated_at: AwareDatetime


class ActionProposal(BaseModel):
    kind: Literal["demo", "save_memory", "edit_memory", "delete_memory", "create_order"] = "demo"
    product_id: str | None = None
    memory_id: UUID | None = None
    previous_update: AwareDatetime | None = None
    order_id: str | None = None
    id: UUID
    title: str
    description: str
    status: Literal["pending", "confirmed", "rejected", "processing", "unknown", "stale"]
    is_demo: bool


class ActionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirm", "reject"]
