from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

from .chat import CHAT_ERRORS, run_chat
from .schemas import (
    ActionDecision,
    ActionProposal,
    AssistantMessage,
    ChatRequest,
    Dialog,
    DialogCreate,
    ErrorResponse,
    HistoryMessage,
    MemoryItem,
    MemoryUpdate,
    MessageExchange,
    UserMessage,
)


@dataclass
class DialogState:
    dialog: Dialog
    messages: list[HistoryMessage] = field(default_factory=list)
    memory: dict[UUID, MemoryItem] = field(default_factory=dict)
    actions: dict[UUID, ActionProposal] = field(default_factory=dict)

    def seed_demo(self) -> None:
        memory = MemoryItem(
            id=uuid4(),
            content="Пример записи: предпочитаю короткие домашние тренировки.",
            is_demo=True,
            updated_at=self.dialog.created_at,
        )
        self.memory[memory.id] = memory
        for title in ("Добавить напоминание о тренировке", "Сохранить черновик плана"):
            action = ActionProposal(
                id=uuid4(),
                title=title,
                description="Тестовое действие для проверки запроса подтверждения.",
                status="pending",
                is_demo=True,
            )
            self.actions[action.id] = action


router = APIRouter(prefix="/api/dialogs")
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Ресурс не найден"}}
CONFLICT = {409: {"model": ErrorResponse, "description": "Уже принято другое решение"}}


async def require_dialog(dialog_id: UUID, request: Request) -> DialogState:
    dialog = request.app.state.dialogs.get(dialog_id)
    if dialog is None:
        raise HTTPException(404, "Диалог не найден")
    return dialog


CurrentDialog = Annotated[DialogState, Depends(require_dialog)]


@router.post("", status_code=201, tags=["Диалоги"])
async def create_dialog(
    request: Request, body: Annotated[DialogCreate, Body()] = DialogCreate()
) -> Dialog:
    dialog = Dialog(
        id=uuid4(), title=body.title, demo=body.demo, created_at=datetime.now(timezone.utc)
    )
    state = DialogState(dialog)
    if dialog.demo:
        state.seed_demo()
    request.app.state.dialogs[dialog.id] = state
    return dialog


@router.get("", tags=["Диалоги"])
async def list_dialogs(request: Request) -> list[Dialog]:
    return [state.dialog for state in reversed(request.app.state.dialogs.values())]


@router.get("/{dialog_id}", tags=["Диалоги"], responses=NOT_FOUND)
async def get_dialog(state: CurrentDialog) -> Dialog:
    return state.dialog


@router.post(
    "/{dialog_id}/messages", status_code=201, tags=["Сообщения"],
    responses={**NOT_FOUND, **CHAT_ERRORS},
)
async def send_message(
    body: ChatRequest, request: Request, state: CurrentDialog
) -> MessageExchange:
    user_message = UserMessage(
        id=uuid4(), role="user", content=body.message, created_at=datetime.now(timezone.utc)
    )
    result = await run_chat(request, body.message)
    assistant_message = AssistantMessage(
        id=uuid4(),
        role="assistant",
        content=result.answer,
        created_at=datetime.now(timezone.utc),
        allowed=result.allowed,
        sources=result.sources,
    )
    state.messages.extend((user_message, assistant_message))
    return MessageExchange(user_message=user_message, assistant_message=assistant_message)


@router.get("/{dialog_id}/messages", tags=["Сообщения"], responses=NOT_FOUND)
async def list_messages(state: CurrentDialog) -> list[HistoryMessage]:
    return state.messages


@router.get("/{dialog_id}/memory", tags=["Память"], responses=NOT_FOUND)
async def list_memory(state: CurrentDialog) -> list[MemoryItem]:
    return list(state.memory.values())


@router.patch("/{dialog_id}/memory/{memory_id}", tags=["Память"], responses=NOT_FOUND)
async def update_memory(memory_id: UUID, body: MemoryUpdate, state: CurrentDialog) -> MemoryItem:
    item = state.memory.get(memory_id)
    if item is None:
        raise HTTPException(404, "Запись памяти не найдена")
    item.content = body.content
    item.updated_at = datetime.now(timezone.utc)
    return item


@router.delete(
    "/{dialog_id}/memory/{memory_id}", status_code=204, tags=["Память"], responses=NOT_FOUND
)
async def delete_memory(memory_id: UUID, state: CurrentDialog) -> Response:
    if state.memory.pop(memory_id, None) is None:
        raise HTTPException(404, "Запись памяти не найдена")
    return Response(status_code=204)


@router.get("/{dialog_id}/actions", tags=["Действия"], responses=NOT_FOUND)
async def list_actions(state: CurrentDialog) -> list[ActionProposal]:
    return list(state.actions.values())


@router.put(
    "/{dialog_id}/actions/{action_id}/decision", tags=["Действия"],
    responses={**NOT_FOUND, **CONFLICT},
)
async def decide_action(
    action_id: UUID, body: ActionDecision, state: CurrentDialog
) -> ActionProposal:
    action = state.actions.get(action_id)
    if action is None:
        raise HTTPException(404, "Действие не найдено")
    status = "confirmed" if body.decision == "confirm" else "rejected"
    if action.status not in ("pending", status):
        raise HTTPException(409, "По действию уже принято другое решение")
    action.status = status
    return action
