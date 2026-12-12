import asyncio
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
from .storage import DialogStore
from .session import session_owner
from .agents import FACT, ORDER, suspicious
from .products import ProductError

Owner = Annotated[str, Depends(session_owner)]


def demo_data(dialog: Dialog) -> tuple[list[MemoryItem], list[ActionProposal]]:
    memory = MemoryItem(
        id=uuid4(),
        content="Пример записи: предпочитаю короткие домашние тренировки.",
        is_demo=True,
        updated_at=dialog.created_at,
    )
    actions = [
        ActionProposal(
            id=uuid4(),
            title=title,
            description="Тестовое действие для проверки запроса подтверждения.",
            status="pending",
            is_demo=True,
        )
        for title in ("Добавить напоминание о тренировке", "Сохранить черновик плана")
    ]
    return [memory], actions


router = APIRouter(prefix="/api/dialogs")
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Ресурс не найден"}}
CONFLICT = {409: {"model": ErrorResponse, "description": "Уже принято другое решение"}}


async def get_store(request: Request) -> DialogStore:
    return request.app.state.store


Store = Annotated[DialogStore, Depends(get_store)]


async def require_dialog(dialog_id: UUID, store: Store, owner: Owner) -> Dialog:
    dialog = store.get_dialog(dialog_id, owner)
    if dialog is None:
        raise HTTPException(404, "Диалог не найден")
    return dialog


CurrentDialog = Annotated[Dialog, Depends(require_dialog)]


@router.post("", status_code=201, tags=["Диалоги"])
async def create_dialog(
    store: Store, owner: Owner, body: Annotated[DialogCreate, Body()] = DialogCreate()
) -> Dialog:
    dialog = Dialog(
        id=uuid4(), title=body.title, demo=body.demo, created_at=datetime.now(timezone.utc),
        persona=body.persona,
    )
    memory, actions = demo_data(dialog) if dialog.demo else ([], [])
    store.create_dialog(owner, dialog, memory, actions)
    return dialog


@router.get("", tags=["Диалоги"])
async def list_dialogs(store: Store, owner: Owner, persona: str | None = None) -> list[Dialog]:
    return store.list_dialogs(owner, persona)


@router.get("/{dialog_id}", tags=["Диалоги"], responses=NOT_FOUND)
async def get_dialog(dialog: CurrentDialog) -> Dialog:
    return dialog


@router.post(
    "/{dialog_id}/messages", status_code=201, tags=["Сообщения"],
    responses={**NOT_FOUND, **CHAT_ERRORS},
)
async def send_message(
    body: ChatRequest, request: Request, dialog: CurrentDialog, store: Store, owner: Owner
) -> MessageExchange:
    user_message = UserMessage(
        id=uuid4(), role="user", content=body.message, created_at=datetime.now(timezone.utc)
    )
    memory = [item.content for item in store.profile(owner, limit=20)]
    history = store.recent(dialog.id)
    context = {"memory": memory, "history": history} if memory or history else {}
    if dialog.persona:
        context["persona"] = dialog.persona
    result = await run_chat(request, body.message, **context)
    proposal = None
    if result.allowed and not suspicious(body.message):
        fact = FACT.fullmatch(body.message)
        order = ORDER.fullmatch(body.message)
        if fact:
            content = fact[1] or fact[2]
            if len(content) <= 1000:
                proposal = ActionProposal(id=uuid4(), kind="save_memory", title="Сохранить в память?",
                                          description=content, status="pending", is_demo=False)
            else:
                result.answer = "Сократите запись памяти до 1000 символов."
        elif order and request.app.state.products.url:
            proposal = ActionProposal(id=uuid4(), kind="create_order", title="Подтвердить учебный заказ?",
                                      description=f"Одна единица {order[1]}. Реальный заказ не оформляется.",
                                      product_id=order[1], status="pending", is_demo=False)
        elif order:
            result.answer = "Каталог не подключён. Учебный заказ недоступен."
    assistant_message = AssistantMessage(
        id=uuid4(),
        role="assistant",
        content=result.answer,
        created_at=datetime.now(timezone.utc),
        allowed=result.allowed,
        sources=result.sources,
    )
    exchange = MessageExchange(user_message=user_message, assistant_message=assistant_message,
                               pending_action_id=proposal.id if proposal else None)
    store.append_exchange(dialog.id, exchange, proposal)
    return exchange


@router.get("/{dialog_id}/messages", tags=["Сообщения"], responses=NOT_FOUND)
async def list_messages(dialog: CurrentDialog, store: Store) -> list[HistoryMessage]:
    return store.list_messages(dialog.id)


@router.get("/{dialog_id}/memory", tags=["Память"], responses=NOT_FOUND)
async def list_memory(dialog: CurrentDialog, store: Store, owner: Owner) -> list[MemoryItem]:
    return store.list_memory(dialog.id) + store.profile(owner)


def propose_change(store, dialog, owner, memory_id, content=None):
    item = next((i for i in store.profile(owner) if i.id == memory_id), None)
    if item is None:
        raise HTTPException(404, "Запись памяти не найдена")
    action = ActionProposal(id=uuid4(), kind="edit_memory" if content else "delete_memory",
                            title="Изменить запись?" if content else "Удалить запись?",
                            description=content or item.content, memory_id=item.id,
                            previous_update=item.updated_at, status="pending", is_demo=False)
    with store.connection:
        store.insert_action(dialog.id, action)
    return action


@router.patch("/{dialog_id}/memory/{memory_id}", tags=["Память"], responses=NOT_FOUND)
async def update_memory(memory_id: UUID, body: MemoryUpdate, dialog: CurrentDialog, store: Store, owner: Owner) -> MemoryItem | ActionProposal:
    item = store.get_memory(dialog.id, memory_id)
    if item is None:
        return propose_change(store, dialog, owner, memory_id, body.content)
    item.content = body.content
    item.updated_at = datetime.now(timezone.utc)
    store.update_memory(dialog.id, item)
    return item


@router.delete(
    "/{dialog_id}/memory/{memory_id}", status_code=204, tags=["Память"], responses={**NOT_FOUND, 202: {"model": ActionProposal}}
)
async def delete_memory(memory_id: UUID, dialog: CurrentDialog, store: Store, owner: Owner) -> Response:
    if not store.delete_memory(dialog.id, memory_id):
        action = propose_change(store, dialog, owner, memory_id)
        return Response(action.model_dump_json(), status_code=202, media_type="application/json")
    return Response(status_code=204)


@router.get("/{dialog_id}/actions", tags=["Действия"], responses=NOT_FOUND)
async def list_actions(dialog: CurrentDialog, store: Store) -> list[ActionProposal]:
    return store.list_actions(dialog.id)


@router.put(
    "/{dialog_id}/actions/{action_id}/decision", tags=["Действия"],
    responses={**NOT_FOUND, **CONFLICT},
)
async def decide_action(
    action_id: UUID, body: ActionDecision, request: Request, dialog: CurrentDialog, store: Store, owner: Owner
) -> ActionProposal:
    confirm = body.decision == "confirm"
    action, claimed = store.decide(dialog.id, owner, action_id, confirm)
    if action is None:
        raise HTTPException(404, "Действие не найдено")
    if not claimed:
        same_decision = (action.status != "rejected") == confirm
        if not same_decision:
            raise HTTPException(409, "По действию уже принято другое решение")
        return action
    if action.status == "processing":
        try:
            receipt = await request.app.state.products.confirmed_order(action)
            action.order_id = receipt.order_id
            action.status = "confirmed"
        except asyncio.CancelledError:
            action.status = "unknown"
            store.update_action(dialog.id, action)
            raise
        except ProductError:
            action.status = "unknown"
            action.description = "Результат учебного заказа неизвестен. Автоматический повтор отключён."
        store.update_action(dialog.id, action)
    return action
