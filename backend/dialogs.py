import asyncio
import re
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from pydantic import ValidationError

from rag.agent import DISCLAIMER

from .account_data import Store as AccountStore
from .agents import ORDER, reply, suspicious
from .baskets import wants_basket
from .catalogue_intent import should_classify
from .chat import CHAT_ERRORS, run_chat
from .memory import (
    FACT, FIRST_EXCHANGE, MEMORY_RECALL, fact_key, fact_text, reference_score, reference_terms, select_facts,
)
from .personalization import load_personal_context
from .products import Product, ProductError, catalogue_query
from .routing import RECALL, requested_agents
from .schemas import (
    ActionDecision,
    ActionProposal,
    AssistantMessage,
    ChatRequest,
    ChatResponse,
    Dialog,
    DialogCreate,
    ErrorResponse,
    HistoryMessage,
    MemoryItem,
    MemoryUpdate,
    PersonaName,
    StoredExchange,
    MessageExchange,
    UserMessage,
)
from .storage import DialogStore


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
    return DialogStore(request.app.state.db, request.state.user_id)


Store = Annotated[DialogStore, Depends(get_store)]


async def require_dialog(dialog_id: UUID, store: Store) -> Dialog:
    dialog = store.get_dialog(dialog_id)
    if dialog is None:
        raise HTTPException(404, "Диалог не найден")
    return dialog


CurrentDialog = Annotated[Dialog, Depends(require_dialog)]


@router.post("", status_code=201, tags=["Диалоги"])
async def create_dialog(
    store: Store, body: Annotated[DialogCreate, Body(default_factory=DialogCreate)]
) -> Dialog:
    dialog = Dialog(
        id=uuid4(), title=body.title, demo=body.demo, created_at=datetime.now(UTC),
        persona=body.persona,
    )
    memory, actions = demo_data(dialog) if dialog.demo else ([], [])
    store.create_dialog(dialog, memory, actions)
    return dialog


@router.get("", tags=["Диалоги"])
async def list_dialogs(store: Store, persona: PersonaName | None = None) -> list[Dialog]:
    return store.list_dialogs(persona)


@router.get("/{dialog_id}", tags=["Диалоги"], responses=NOT_FOUND)
async def get_dialog(dialog: CurrentDialog) -> Dialog:
    return dialog


def recalled_exchange(store, dialog_id, query, recent):
    if not RECALL.search(query) or MEMORY_RECALL.fullmatch(query):
        return []
    ids = {exchange.user_message.id for exchange, _ in recent}
    if FIRST_EXCHANGE.search(query):
        first = store.recent(dialog_id, limit=1, oldest=True)
        return [row for row in first if row[0].user_message.id not in ids]
    terms = reference_terms(query)
    if not terms:
        return []
    candidates = []
    for exchange, revision in store.recent(dialog_id, limit=64):
        if exchange.user_message.id in ids or not exchange.assistant_message.allowed:
            continue
        if FACT.fullmatch(exchange.user_message.content):
            continue
        answer = exchange.consultation_text or (
            "" if exchange.catalogue_response else exchange.assistant_message.content
        )
        score = reference_score(terms, f"{exchange.user_message.content} {answer}") if answer else 0
        if score:
            candidates.append((score, exchange, revision))
    if candidates:
        _, exchange, revision = max(candidates, key=lambda row: (row[0], row[1].user_message.created_at))
        return [(exchange, revision)]
    return []


@router.post(
    "/{dialog_id}/messages", status_code=201, tags=["Сообщения"],
    responses={**NOT_FOUND, **CHAT_ERRORS},
)
async def send_message(
    body: ChatRequest, request: Request, dialog: CurrentDialog, store: Store, account: AccountStore
) -> MessageExchange:
    user_message = UserMessage(
        id=uuid4(), role="user", content=body.message, created_at=datetime.now(UTC)
    )
    roles = requested_agents(body.message.lower())
    topic = roles[0] if len(roles) == 1 else dialog.persona
    history = []
    recent = store.recent(dialog.id)
    recent_queries = tuple(exchange.user_message.content for exchange, _ in recent)
    personal, revision = load_personal_context(account, body.message, recent_queries)
    memory = select_facts(store.profile(limit=80), body.message, topic, personal.profile)
    candidates = None
    recalled = recalled_exchange(store, dialog.id, body.message, recent)
    recalled_ids = {exchange.user_message.id for exchange, _ in recalled}
    for exchange, saved_revision in recalled + recent:
        retrieved = exchange.user_message.id in recalled_ids
        legacy = catalogue_query(exchange.user_message.content) if dialog.persona != "trainer" else None
        if not retrieved and exchange.catalogue_products is not None:
            candidates = exchange.catalogue_products
        elif not retrieved and legacy and legacy[0] in ("search_products", "get_product") and exchange.assistant_message.allowed:
            # Older releases stored only the server-rendered result of exact commands.
            candidates = []
            for name, product_id in re.findall(r"^(?:\d+[.)]\s+)?(.+) \(([a-zA-Z0-9_-]{1,48})\)$",
                                                exchange.assistant_message.content, re.M)[:20]:
                try:
                    candidates.append(Product(name=name, product_id=product_id))
                except ValidationError:
                    continue
        # Memory commands remain visible in the conversation but do not grant
        # standing instructions or revive facts that the owner edited/deleted.
        if FACT.fullmatch(exchange.user_message.content):
            continue
        historical = saved_revision is not None and saved_revision != revision
        user_context = {"role": "user", "content": exchange.user_message.content[:4000]}
        if historical:
            user_context["historical_profile"] = True
        if retrieved:
            user_context["recalled"] = True
        history.append(user_context)
        consultation = exchange.consultation_text
        if consultation is None and not legacy:
            answer = exchange.assistant_message.content
            if not exchange.catalogue_response:
                consultation = answer
            elif exchange.assistant_message.sources and DISCLAIMER in answer:
                # The older renderer added the server's standard footer before
                # appending catalogue output. Import only the consultation prefix.
                consultation = answer.partition(DISCLAIMER)[0] + DISCLAIMER
        if (consultation and exchange.assistant_message.allowed
                and not (historical and MEMORY_RECALL.fullmatch(exchange.user_message.content))):
            message = {"role": "assistant", "content": consultation[:6400]}
            if historical:
                message["historical_profile"] = True
            if retrieved:
                message.update(recalled=True, content=consultation[:1800])
            if exchange.assistant_message.agents:
                message["agents"] = exchange.assistant_message.agents
            history.append(message)
    context = {"memory": memory, "history": history} if memory or history else {}
    if personal.profile or personal.journal:
        context["personal"] = personal
    if dialog.persona:
        context["persona"] = dialog.persona
    if dialog.persona != "trainer":
        context.update(dialog_context=True, account_revision=revision, meal_state=store.meal_state(dialog.id))
        if wants_basket(body.message) or should_classify(body.message, candidates):
            context["enable_basket"] = True
        if candidates:
            context["catalogue_products"] = candidates
        context["latest_basket"] = store.latest_basket(dialog.id)
    if MEMORY_RECALL.fullmatch(body.message):
        answer = "\n".join(f"- {item.content}" for item in store.profile(limit=20))
        result = ChatResponse.model_validate(reply(answer or "В памяти пока нет подтверждённых записей."))
    else:
        result = await run_chat(request, body.message, **context)
    proposal = None
    if result.allowed and not suspicious(body.message):
        fact = FACT.fullmatch(body.message)
        order = ORDER.fullmatch(body.message)
        if fact:
            content = fact[1] or fact[2]
            if len(content) <= 1000:
                current = store.same_preference(content)
                if current is None:
                    proposal = ActionProposal(id=uuid4(), kind="save_memory", title="Сохранить в память?",
                                              description=content, status="pending", is_demo=False)
                elif fact_text(current.content) == fact_text(content):
                    result.answer = "Такая запись уже есть в памяти."
                else:
                    proposal = memory_change(current, content)
            else:
                result.answer = "Сократите запись памяти до 1000 символов."
        elif order and dialog.persona == "trainer":
            result.answer = "Для учебного заказа откройте чат нутрициолога или совместный чат."
        elif (order or result.order_product_id) and request.app.state.products.url:
            product_id = order[1] if order else result.order_product_id
            proposal = ActionProposal(id=uuid4(), kind="create_order", title="Подтвердить учебный заказ?",
                                      description=f"Одна единица {product_id}. Реальный заказ не оформляется.",
                                      product_id=product_id, status="pending", is_demo=False)
            result.answer = "Это симуляция заказа. Подтвердите её в разделе действий."
        elif order:
            result.answer = "Каталог не подключён. Учебный заказ недоступен."
        elif dialog.persona != "trainer" and result.basket_preview:
            proposal = ActionProposal(
                id=uuid4(), kind="create_basket", title="Корзина ВкусВилла",
                description="Подтверждение создаст ссылку на корзину. Покупку можно оформить самостоятельно в магазине.",
                status="pending", is_demo=False, basket_items=result.basket_preview,
                basket_account_revision=revision, basket_plan_version=result.basket_plan_version,
            )
    assistant_message = AssistantMessage(
        id=uuid4(),
        role="assistant",
        content=result.answer,
        created_at=datetime.now(UTC),
        allowed=result.allowed,
        sources=result.sources,
        agents=result.agents,
    )
    exchange = MessageExchange(user_message=user_message, assistant_message=assistant_message,
                               pending_action_id=proposal.id if proposal else None)
    stored = StoredExchange(**exchange.model_dump(), catalogue_products=result.catalogue_products,
                            catalogue_response=result.catalogue_response, consultation_text=result.consultation_text)
    store.append_exchange(dialog.id, stored, proposal,
                          account_revision=revision, meal_state=result.meal_state,
                          replaces_basket=result.replaces_basket)
    return exchange


@router.get("/{dialog_id}/messages", tags=["Сообщения"], responses=NOT_FOUND)
async def list_messages(dialog: CurrentDialog, store: Store) -> list[HistoryMessage]:
    return store.list_messages(dialog.id)


@router.get("/{dialog_id}/memory", tags=["Память"], responses=NOT_FOUND)
async def list_memory(dialog: CurrentDialog, store: Store) -> list[MemoryItem]:
    return store.list_memory(dialog.id) + store.profile()


def memory_change(item, content=None):
    return ActionProposal(id=uuid4(), kind="edit_memory" if content else "delete_memory",
                          title="Обновить запись в памяти?" if content else "Удалить запись?",
                          description=content or item.content, memory_id=item.id,
                          previous_update=item.updated_at, status="pending", is_demo=False)


def propose_change(store, dialog, memory_id, content=None):
    item = next((i for i in store.profile() if i.id == memory_id), None)
    if item is None:
        raise HTTPException(404, "Запись памяти не найдена")
    if content and fact_key(content) != fact_key(item.content) and store.same_preference(content):
        raise HTTPException(409, "Такое предпочтение уже сохранено. Отредактируйте его запись.")
    action = memory_change(item, content)
    with store.connection:
        store.insert_action(dialog.id, action)
    return action


@router.patch("/{dialog_id}/memory/{memory_id}", tags=["Память"], responses=NOT_FOUND)
async def update_memory(memory_id: UUID, body: MemoryUpdate, dialog: CurrentDialog, store: Store) -> MemoryItem | ActionProposal:
    item = store.get_memory(dialog.id, memory_id)
    if item is None:
        return propose_change(store, dialog, memory_id, body.content)
    item.content = body.content
    item.updated_at = datetime.now(UTC)
    store.update_memory(dialog.id, item)
    return item


@router.delete(
    "/{dialog_id}/memory/{memory_id}", status_code=204, tags=["Память"], responses={**NOT_FOUND, 202: {"model": ActionProposal}}
)
async def delete_memory(memory_id: UUID, dialog: CurrentDialog, store: Store) -> Response:
    if not store.delete_memory(dialog.id, memory_id):
        action = propose_change(store, dialog, memory_id)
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
    action_id: UUID, body: ActionDecision, request: Request, dialog: CurrentDialog, store: Store
) -> ActionProposal:
    confirm = body.decision == "confirm"
    action, claimed = store.decide(dialog.id, action_id, confirm)
    if action is None:
        raise HTTPException(404, "Действие не найдено")
    if not claimed:
        same_decision = (action.status != "rejected") == confirm
        if not same_decision:
            raise HTTPException(409, "По действию уже принято другое решение")
        return action
    if action.status == "processing":
        basket = action.kind == "create_basket"
        try:
            products = request.app.state.products
            if basket:
                receipt = await products.confirmed_basket(action)
                action.basket_url = receipt.basket_url
            else:
                receipt = await products.confirmed_order(action)
                action.order_id = receipt.order_id
            action.status = "confirmed"
        except asyncio.CancelledError:
            action.status = "unknown"
            store.update_action(dialog.id, action)
            raise
        except ProductError:
            action.status = "unknown"
            subject = "корзины" if basket else "учебного заказа"
            action.description = f"Результат {subject} неизвестен. Автоматический повтор отключён."
        store.update_action(dialog.id, action)
    return action
