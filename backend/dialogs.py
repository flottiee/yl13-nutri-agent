from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

from rag.agent import DISCLAIMER

from .account_data import Store as AccountStore
from .agents import Orchestrator
from .response_policy import ORDER, suspicious
from .chat import CHAT_ERRORS, run_chat
from .memory import (
    FACT, FIRST_EXCHANGE, MEMORY_RECALL, reference_score, reference_terms, select_facts,
)
from .memory_actions import MemoryManager
from .personalization import load_personal_context
from .mcp_manager import MCPManager
from .products import catalogue_query
from .routing import RECALL, requested_agents
from .reference_answers import reference_kind
from .schemas import (
    ActionDecision,
    ActionProposal,
    AssistantMessage,
    DialogChatRequest,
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
    if not RECALL.search(query) or MEMORY_RECALL.fullmatch(query) or reference_kind(query):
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
        if (FACT.fullmatch(exchange.user_message.content) or exchange.memory_exchange) and not exchange.consultation_text:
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
    body: DialogChatRequest, request: Request, dialog: CurrentDialog, store: Store, account: AccountStore
) -> MessageExchange:
    user_message = UserMessage(
        id=uuid4(), role="user", content=body.message, created_at=datetime.now(UTC)
    )
    persona = "combined" if body.orchestrated else dialog.persona
    roles = requested_agents(body.message.lower())
    topic = roles[0] if len(roles) == 1 else persona
    history = []
    recent = store.recent(dialog.id)
    recent_queries = tuple(exchange.user_message.content for exchange, _ in recent)
    personal, revision = load_personal_context(account, body.message, recent_queries)
    saved_facts = store.profile(limit=80)
    memory = select_facts(saved_facts, body.message, topic, personal.profile)
    recalled = recalled_exchange(store, dialog.id, body.message, recent)
    recalled_ids = {exchange.user_message.id for exchange, _ in recalled}
    for exchange, saved_revision in recalled + recent:
        retrieved = exchange.user_message.id in recalled_ids
        legacy = catalogue_query(exchange.user_message.content)
        # Memory commands remain visible in the conversation but do not grant
        # standing instructions or revive facts that the owner edited/deleted.
        if reference_kind(exchange.user_message.content):
            continue
        if FACT.fullmatch(exchange.user_message.content) or exchange.memory_exchange:
            if exchange.consultation_text and exchange.assistant_message.allowed:
                history.append({"role": "assistant", "content": exchange.consultation_text[:6400]})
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
    if persona:
        context["persona"] = persona
    context.update(Orchestrator.shopping_context(store, dialog.id, recent, revision))

    immediate, pending_id, memory_input, evidence = Orchestrator.prepare_dialog(
        user_message, recent, body.timezone, saved_facts, account, store, dialog.id, personal, context,
        bool(request.app.state.products.url),
    )
    if immediate is None:
        if memory_input is not None:
            context["memory_input"] = memory_input
        result = await run_chat(request, body.message, **context)
    else:
        result = ChatResponse.model_validate(immediate)

    proposal = None
    clarification = False
    if result.allowed and not suspicious(body.message):
        if result.memory_exchange and immediate is None:
            proposal, pending_id, clarification = MemoryManager.proposal(store, dialog.id, result, evidence)
        elif result.order_product_id:
            proposal = ActionProposal(
                id=uuid4(), kind="create_order", title="Подтвердить учебный заказ?",
                description=f"Одна единица {result.order_product_id}. Реальный заказ не оформляется.",
                product_id=result.order_product_id, status="pending", is_demo=False,
            )
        elif ORDER.fullmatch(body.message):
            result.answer = "Каталог не подключён. Учебный заказ недоступен."
        elif result.basket_preview:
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
                               pending_action_id=proposal.id if proposal else pending_id)
    stored = StoredExchange(**exchange.model_dump(), catalogue_products=result.catalogue_products,
                            catalogue_response=result.catalogue_response, consultation_text=result.consultation_text,
                            catalogue_focus=result.catalogue_focus, basket_attempt=result.basket_attempt,
                            meal_search=result.meal_search,
                            memory_exchange=result.memory_exchange, memory_clarification=clarification)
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


@router.patch("/{dialog_id}/memory/{memory_id}", tags=["Память"], responses=NOT_FOUND)
async def update_memory(memory_id: UUID, body: MemoryUpdate, dialog: CurrentDialog, store: Store) -> MemoryItem | ActionProposal:
    item = store.get_memory(dialog.id, memory_id)
    if item is None:
        return MemoryManager.propose_change(store, dialog.id, memory_id, body.content)
    item.content = body.content
    item.updated_at = datetime.now(UTC)
    store.update_memory(dialog.id, item)
    return item


@router.delete(
    "/{dialog_id}/memory/{memory_id}", status_code=204, tags=["Память"], responses={**NOT_FOUND, 202: {"model": ActionProposal}}
)
async def delete_memory(memory_id: UUID, dialog: CurrentDialog, store: Store) -> Response:
    if not store.delete_memory(dialog.id, memory_id):
        action = MemoryManager.propose_change(store, dialog.id, memory_id)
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
        return await MCPManager(request.app.state.products).complete_action(store, dialog.id, action)
    return action
