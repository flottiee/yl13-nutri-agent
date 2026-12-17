from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator,
)

from catalogue.models import BasketPreview, BasketURL, Product, ProductID

from .baskets import MealPlanState
from .memory import MemoryKind
from .memory_extraction import MemoryExtraction

PersonaName = Literal["trainer", "nutri", "combined"]
AgentName = Literal["trainer", "nutri"]
ParticipatingAgents = Annotated[list[AgentName] | None, Field(default=None, exclude_if=lambda value: value is None)]


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Percentage = Annotated[float, Field(ge=0, le=100)]


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PlanDay(AccountInput):
    day: Annotated[int, Field(ge=1, le=7)]
    title: ShortText
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    status: Literal["planned", "done"] = "planned"


class UserProfile(AccountInput):
    name: ShortText = ""
    gender: Literal["male", "female"] | None = None
    age: Annotated[int, Field(ge=1, le=120)] | None = None
    height: Annotated[float, Field(ge=100, le=250)] | None = None
    weight: Annotated[float, Field(ge=30, le=300)] | None = None
    targetWeight: Annotated[float, Field(ge=30, le=300)] | None = None
    activity: Literal["low", "mid", "high"] | None = None
    medicalRestrictions: Note = ""
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    goalNote: Note = ""
    calories: Annotated[float, Field(gt=0)] | None = None
    proteinPct: Percentage | None = None
    fatPct: Percentage | None = None
    carbsPct: Percentage | None = None
    plan: list[PlanDay] = Field(default_factory=list)


class JournalEntry(AccountInput):
    id: UUID
    date: date
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    kind: Literal["strength", "cardio"]
    value: Annotated[float, Field(gt=0)]
    secondary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    comment: Note = ""


class AccountData(AccountInput):
    profile: UserProfile | None = None
    journal: list[JournalEntry] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"message": "Составь план тренировок и рацион на неделю"}]})

    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]


class DialogChatRequest(ChatRequest):
    orchestrated: bool = False
    timezone: Annotated[str, StringConstraints(max_length=80)] = "UTC"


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
    basket_preview: BasketPreview | None = Field(default=None, exclude=True)
    order_product_id: ProductID | None = Field(default=None, exclude=True)
    catalogue_products: list[Product] | None = Field(default=None, exclude=True)
    catalogue_focus: Product | None = Field(default=None, exclude=True)
    basket_attempt: bool = Field(default=False, exclude=True)
    meal_search: bool = Field(default=False, exclude=True)
    catalogue_response: bool = Field(default=False, exclude=True)
    consultation_text: str | None = Field(default=None, exclude=True)
    meal_state: MealPlanState | None = Field(default=None, exclude=True)
    basket_plan_version: int | None = Field(default=None, exclude=True)
    replaces_basket: UUID | None = Field(default=None, exclude=True)
    memory_extraction: MemoryExtraction | None = Field(default=None, exclude=True)
    memory_exchange: bool = Field(default=False, exclude=True)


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


class StoredExchange(MessageExchange):
    catalogue_products: list[Product] | None = Field(default=None, exclude_if=lambda value: value is None)
    catalogue_focus: Product | None = Field(default=None, exclude_if=lambda value: value is None)
    basket_attempt: bool = Field(default=False, exclude_if=lambda value: not value)
    meal_search: bool = Field(default=False, exclude_if=lambda value: not value)
    catalogue_response: bool = Field(default=False, exclude_if=lambda value: not value)
    consultation_text: str | None = Field(default=None, exclude_if=lambda value: value is None)
    memory_exchange: bool = Field(default=False, exclude_if=lambda value: not value)
    memory_clarification: bool = Field(default=False, exclude_if=lambda value: not value)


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
    kind: MemoryKind | None = Field(default=None, exclude_if=lambda value: value is None)
    subject: ShortText | None = Field(default=None, exclude_if=lambda value: value is None)


class ActionProposal(BaseModel):
    kind: Literal["demo", "save_memory", "edit_memory", "delete_memory", "save_workout",
                  "edit_workout", "create_order", "create_basket"] = "demo"
    product_id: str | None = None
    memory_id: UUID | None = None
    previous_update: AwareDatetime | None = None
    memory_kind: MemoryKind | None = Field(default=None, exclude_if=lambda value: value is None)
    memory_subject: ShortText | None = Field(default=None, exclude_if=lambda value: value is None)
    journal_entry: JournalEntry | None = Field(default=None, exclude_if=lambda value: value is None)
    previous_journal: JournalEntry | None = Field(default=None, exclude_if=lambda value: value is None)
    order_id: str | None = None
    basket_items: BasketPreview | None = Field(default=None, exclude_if=lambda value: value is None)
    basket_url: BasketURL | None = Field(default=None, exclude_if=lambda value: value is None)
    basket_plan_version: int | None = Field(default=None, exclude_if=lambda value: value is None)
    basket_account_revision: int | None = Field(default=None, exclude_if=lambda value: value is None)
    id: UUID
    title: str
    description: str
    status: Literal["pending", "confirmed", "rejected", "processing", "unknown", "stale"]
    is_demo: bool


class ActionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirm", "reject"]
