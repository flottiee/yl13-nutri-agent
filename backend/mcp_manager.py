"""Execute validated catalogue reads and prepare baskets without a consultation agent."""
import asyncio
import re
from decimal import Decimal
from math import ceil

from pydantic import ValidationError

from catalogue.models import BASKET_LIMIT, BasketPreviewItem

from .baskets import (
    AMOUNT, FOOD_ALTERNATIVES, PLAIN, alternate_search_term, basket_item_matches,
    excluded_ingredient, match_product, normalized_name, parse_amount, product_match_score,
    shopping_name, suitable_product,
)
from .catalogue_intent import CatalogueIntent, Portion, valid_search_name
from .chat import remaining_chat_time
from .products import Nutrition, Product, ProductError, Products, catalogue_query
from .response_policy import reply, suspicious


class MCPManager:
    name = "catalogue"

    def __init__(self, products):
        self.products = products

    @staticmethod
    def dialog_context(store, dialog_id, recent, revision):
        candidates, focus = None, None
        shopping_turn = None
        shopping = {exchange.user_message.id: exchange for exchange in store.shopping_history(dialog_id)}
        shopping.update((exchange.user_message.id, exchange) for exchange, _ in recent)
        for exchange in sorted(shopping.values(), key=lambda row: row.user_message.created_at):
            legacy = catalogue_query(exchange.user_message.content)
            if exchange.catalogue_products is not None:
                candidates, focus = exchange.catalogue_products, None
                shopping_turn = "meal_search" if exchange.meal_search else "search"
            elif legacy and legacy[0] in ("search_products", "get_product") and exchange.assistant_message.allowed:
                # Older releases stored only the server-rendered result of exact commands.
                candidates, focus, shopping_turn = [], None, "search"
                for name, product_id in re.findall(r"^(?:\d+[.)]\s+)?(.+) \(([a-zA-Z0-9_-]{1,48})\)$",
                                                    exchange.assistant_message.content, re.M)[:20]:
                    try:
                        candidates.append(Product(name=name, product_id=product_id))
                    except ValidationError:
                        continue
            if exchange.catalogue_focus is not None:
                focus = exchange.catalogue_focus
                shopping_turn = "search"
            if exchange.basket_attempt or exchange.pending_action_id and exchange.catalogue_response:
                shopping_turn = "basket" if exchange.pending_action_id else "failed_basket"
        context = dict(dialog_context=True, account_revision=revision, meal_state=store.meal_state(dialog_id),
                       latest_basket=store.latest_basket(dialog_id))
        if candidates:
            context["catalogue_products"] = candidates
        if focus is not None:
            context["catalogue_focus"] = focus
        if shopping_turn is not None:
            context["shopping_turn"] = shopping_turn
        return context

    async def complete_action(self, store, dialog_id, action):
        basket = action.kind == "create_basket"
        try:
            if basket:
                receipt = await self.products.confirmed_basket(action)
                action.basket_url = receipt.basket_url
            else:
                receipt = await self.products.confirmed_order(action)
                action.order_id = receipt.order_id
            action.status = "confirmed"
        except asyncio.CancelledError:
            action.status = "unknown"
            store.update_action(dialog_id, action)
            raise
        except ProductError:
            action.status = "unknown"
            subject = "корзины" if basket else "учебного заказа"
            action.description = f"Результат {subject} неизвестен. Автоматический повтор отключён."
        store.update_action(dialog_id, action)
        return action

    def catalogue(self, lookup):
        products = self.products
        try:
            if lookup[0] == "search_products" and not valid_search_name(lookup[1]["query"]):
                return reply("Укажите поисковое название продукта по-русски.", allowed=False)
            result = asyncio.run(products.read(*lookup))
            if suspicious(result.model_dump_json()):
                raise ProductError("Ответ каталога не прошёл проверку.")
            if isinstance(result, Products):
                return self.search_reply([(lookup[1]["query"], result)])
            if isinstance(result, Product):
                return dict(reply(f"{result.name} ({result.product_id})"), catalogue_products=[result])
            if isinstance(result, Nutrition):
                return reply(f"На {lookup[1]['grams']} г: {result.kcal:g} ккал, белки "
                             f"{result.protein_g:g} г, жиры {result.fat_g:g} г, углеводы {result.carbs_g:g} г.")
            raise ProductError("Каталог вернул неподдерживаемый тип результата.")
        except ProductError as error:
            return reply(str(error), allowed=False)

    @staticmethod
    def search_reply(groups):
        sections, found = [], {}
        for term, result in groups:
            lines = []
            options = result.products
            options = [product for product in options if suitable_product(term, product.name)]
            for product in options[:max(1, 20 // len(groups))]:
                if suspicious(product.name) or product.product_id in found:
                    continue
                found[product.product_id] = product
                lines.append(f"{len(found)}. {product.name} ({product.product_id})")
            if len(groups) > 1:
                if lines:
                    sections.append(f"{term}:\n" + "\n".join(lines))
                elif not options:
                    sections.append(f"{term}:\nТовары не найдены.")
            elif lines:
                sections.append("\n".join(lines))
        return dict(reply("\n\n".join(sections) or "Каталог не нашёл подходящих продуктов."),
                    catalogue_products=list(found.values()))

    def search_catalogue(self, terms):
        products = self.products
        async def search():
            slots = asyncio.Semaphore(4)

            async def find(term):
                async with slots:
                    return await products.read("search_products", {"query": PLAIN.sub("", term).strip() or term})

            # Wait for each in-flight read before closing the MCP transports.
            return await asyncio.gather(*(find(term) for term in terms), return_exceptions=True)

        groups = list(zip(terms, asyncio.run(search()), strict=True))
        if any(isinstance(result, Exception) for _, result in groups):
            return reply("Каталог ВкусВилл не ответил или вернул неподходящие данные.", allowed=False)
        return self.search_reply(groups)

    def use_catalogue(self, intent, candidates):
        products = self.products
        if any(suspicious(term) for term in intent.terms):
            return reply("Запрос к каталогу не прошёл проверку.", allowed=False)
        if intent.intent == "search":
            return self.search_catalogue(list(dict.fromkeys(intent.terms)))

        if intent.choice:
            product = candidates[intent.choice - 1]
        else:
            term = intent.terms[0]
            try:
                result = asyncio.run(products.read("search_products", {"query": term}))
            except ProductError as error:
                return reply(str(error), allowed=False)
            options = [item for item in result.products if not suspicious(item.name)]
            product = match_product(term, options) or (options[0] if len(options) == 1 and suitable_product(term, options[0].name) else None)
            if product is None:
                result = self.search_reply([(term, result)])
                if result["catalogue_products"]:
                    result["answer"] += "\n\nУкажите номер нужного товара."
                return result
        if intent.intent == "order":
            if not products.url:
                return reply("Каталог не подключён. Учебный заказ недоступен.", allowed=False)
            return dict(reply(f"Учебный заказ: {product.name}. Подтвердите симуляцию в разделе действий."),
                        order_product_id=product.product_id)
        if intent.intent == "nutrition":
            result = self.catalogue(("calculate_nutrition", {
                "product_id": product.product_id, "grams": intent.grams,
            }))
            return dict(result, catalogue_focus=product) if result["allowed"] else result
        result = self.catalogue(("get_product", {"product_id": product.product_id}))
        if result["allowed"]:
            result["catalogue_focus"] = product
            if intent.choice:
                result.pop("catalogue_products", None)
        return result

    def preview_catalogue_basket(self, intent, candidates):
        products = self.products
        if not products.url:
            return reply("Каталог продуктов не подключён.", allowed=False)
        portions = intent.portions
        if intent.intent == "basket_all":
            if not candidates:
                return reply("Из каких товаров собрать корзину? Укажите названия или номера.", allowed=False)
            portions = [Portion(choice=index, packages=1) for index in range(1, len(candidates) + 1)]
        if any(suspicious(row.name) for row in portions):
            return reply("Список продуктов не прошёл проверку.", allowed=False)

        async def resolve():
            slots = asyncio.Semaphore(4)

            async def find(row):
                async with slots:
                    if row.choice:
                        product_id = candidates[row.choice - 1].product_id
                    elif row.product_id:
                        product_id = row.product_id
                    else:
                        product = match_product(shopping_name(row.name), candidates)
                        if product is None:
                            found = await products.read("search_products", {"query": shopping_name(row.name)})
                            options = [item for item in found.products if not suspicious(item.name) and suitable_product(row.name, item.name)]
                            product = match_product(shopping_name(row.name), options, grams=row.grams or None)
                            if product is None and options:
                                product = sorted(options, key=lambda p: (-suitable_product(row.name, p.name), p.name, p.product_id))[0]
                            if product is None:
                                if not options:
                                    return None, f"Товар «{row.name}» не найден. Уточните название или код."
                                labels = ", ".join(f"{item.name} ({item.product_id})" for item in options[:5])
                                return None, f"Какой товар выбрать для «{row.name}»? Укажите код: {labels}."
                        product_id = product.product_id

                    card = await products.read("get_basket_product", {"product_id": product_id})
                    product = card.product
                    if product is None:
                        return None, f"Товар с кодом {product_id} не найден. Проверьте код или укажите название."
                    if suspicious(product.name) or (row.name and not suitable_product(row.name, product.name)):
                        return None, "Карточка товара не подтвердила соответствие запросу."
                    if row.packages and card.sold_by_weight:
                        return None, f"«{product.name}» продаётся на вес. Укажите нужное количество в граммах."
                    if card.package_grams is None:
                        return None, (f"Для «{product.name}» ({product_id}) в карточке нет массы упаковки. "
                                      "Какой товар с указанной массой выбрать вместо него?")
                    mass = Decimal(str(card.package_grams))
                    grams = mass * row.packages if row.packages else Decimal(row.grams)
                    if card.sold_by_weight and grams < 10:
                        return None, f"Для «{product.name}» укажите не менее 10 г."
                    if grams != grams.to_integral_value() or not 1 <= grams <= 2000 or grams > 40 * mass:
                        return None, f"Укажите допустимую массу для «{product.name}» в целых граммах (до 2000 г и 40 упаковок)."
                    return (product, int(grams), mass), None

            async with asyncio.timeout(min(products.timeout, remaining_chat_time() - 0.2)):
                return await asyncio.gather(*(find(row) for row in portions), return_exceptions=True)

        try:
            resolved = asyncio.run(resolve())
        except TimeoutError:
            resolved = []
        if not resolved or any(isinstance(result, Exception) for result in resolved):
            return reply("Каталог ВкусВилл не успел ответить или вернул неподходящие данные. Попробуйте позже.",
                         allowed=False)

        matched = {}
        for result, question in resolved:
            if question:
                return reply(question, allowed=False)
            product, grams, mass = result
            previous = matched.get(product.product_id)
            total = grams + (previous.grams if previous else 0)
            if total > 2000 or total > 40 * mass:
                return reply(f"Уменьшите суммарное количество товара «{product.name}» в корзине.", allowed=False)
            matched[product.product_id] = BasketPreviewItem(
                name=product.name, grams=total, product_id=product.product_id,
            )
        return dict(reply("Проверьте товары и количество в разделе действий. "
                          "Подтвердите состав, чтобы получить ссылку ВкусВилла."),
                    basket_preview=list(matched.values()))

    def preview_basket(self, ingredients, cached=None, search_only=False):
        products = self.products
        if not products.url:
            return reply("Каталог продуктов не подключён.", allowed=False)
        if any(suspicious(item.name) for item in ingredients):
            return reply("Список продуктов не прошёл проверку.", allowed=False)

        async def resolve():
            slots = asyncio.Semaphore(8)

            async def find(item):
                if not search_only and item.grams > 2000:
                    return item, (), None, "нужно больше 2 кг, разделите объём на несколько корзин"
                async with slots:
                    options = []
                    try:
                        options = (cached or {}).get(item.name)
                        if not options:
                            result = await products.read("search_products", {"query": shopping_name(item.name)})
                            options = [p for p in result.products if not suspicious(p.name)
                                       and suitable_product(item.name, p.name)]
                            if not options and (alternate := alternate_search_term(item.name)):
                                result = await products.read("search_products", {"query": alternate})
                                options = [p for p in result.products if not suspicious(p.name)
                                           and suitable_product(item.name, p.name)]
                        options = sorted(options, key=lambda p: (-suitable_product(item.name, p.name), p.name, p.product_id))[:5]
                        if search_only:
                            return item, options, None, "" if options else "нет подходящих товаров"
                        if not options:
                            return item, options, None, "нет подходящего товара"
                        preferred = match_product(item.name, options, grams=item.grams)
                        chosen = [preferred] if preferred else []
                        chosen.extend(row for row in options if row != preferred)
                        problem = "карточка товара не подтверждает соответствие"
                        eligible = []
                        for candidate in chosen[:3]:
                            try:
                                card = await products.read("get_basket_product", {"product_id": candidate.product_id})
                            except ProductError:
                                continue
                            if not card.product or suspicious(card.product.name):
                                continue
                            score = suitable_product(item.name, card.product.name)
                            if not score:
                                continue
                            if card.package_grams is None:
                                problem = "в карточке нет массы упаковки"
                            elif not 0.01 * card.package_grams <= item.grams <= 40 * card.package_grams:
                                problem = "масса вне допустимого диапазона для этой упаковки"
                            else:
                                excess = (0 if card.sold_by_weight else
                                          ceil(item.grams / card.package_grams) * card.package_grams - item.grams)
                                eligible.append((-score, excess, card.product.name, card.product.product_id, card))
                                if excess == 0 and score >= suitable_product(item.name, options[0].name):
                                    break
                        if eligible:
                            card = min(eligible, key=lambda row: row[:4])[-1]
                            return item, options, (card.product, 40 * card.package_grams, card.nutrition_per_100g), ""
                        return item, options, None, problem
                    except ProductError:
                        return item, options or (), None, "каталог не ответил или вернул неподходящие данные"

            budget = min(products.timeout, remaining_chat_time() - 0.2)
            if budget <= 0:
                return []
            tasks = [asyncio.create_task(find(item)) for item in ingredients]
            try:
                _, pending = await asyncio.wait(tasks, timeout=budget)
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            return [
                (item, (), None, "каталог не успел ответить") if task in pending else task.result()
                for item, task in zip(ingredients, tasks, strict=True)
            ]

        resolved = asyncio.run(resolve())
        if not resolved:
            return reply("Каталог ВкусВилл не успел ответить. Попробуйте позже.", allowed=False)
        matched, options_by_name, found, notices, blocked = {}, {}, {}, [], set()
        nutrition = {}
        for item, options, resolved_product, reason in resolved:
            if options:
                options_by_name[item.name] = options
            if reason:
                notice = f"{item.name} ({item.grams} г) — {reason}"
                if options and not search_only:
                    notice += ". Подходящие по типу варианты: " + ", ".join(p.name for p in options[:3])
                if alternative := FOOD_ALTERNATIVES.get(normalized_name(item.name)):
                    notice += ". Для замены в рационе можно рассмотреть " + alternative
                notices.append(notice)
            if search_only:
                for option in options[:2]:
                    if len(found) < BASKET_LIMIT:
                        found[option.product_id] = option
                continue
            if resolved_product is None:
                continue
            product, mass_limit, nutrients = resolved_product
            if nutrients and all(value >= 0 for value in nutrients):
                nutrition[item.name] = nutrients
            if product.product_id in blocked:
                notices.append(f"{item.name} — общий объём «{product.name}» превышает лимит")
                continue
            previous = matched.get(product.product_id)
            grams = item.grams + (previous.grams if previous else 0)
            if grams > min(2000, mass_limit):
                matched.pop(product.product_id, None)
                blocked.add(product.product_id)
                notices.append(f"{item.name} — общий объём «{product.name}» превышает лимит 2 кг или 40 упаковок")
            elif len(matched) >= BASKET_LIMIT and previous is None:
                notices.append(f"{item.name} ({item.grams} г) — в корзине уже 20 позиций")
            else:
                matched[product.product_id] = BasketPreviewItem(
                    name=product.name, grams=grams, product_id=product.product_id,
                )
        sections = []
        if search_only and found:
            sections.append("Подходящие продукты ВкусВилла:\n" + "\n".join(
                f"{index}. {p.name} ({p.product_id})" for index, p in enumerate(found.values(), 1)
            ))
        if notices:
            sections.append("Пропущенные позиции:\n" + "\n".join(f"- {notice}" for notice in notices))
            sections.append("Можно заменить пропущенные ингредиенты в рационе или разбить объём на несколько корзин.")
        if matched:
            sections.append("Проверьте товары и граммовки в разделе действий. "
                            "Подтвердите состав, чтобы получить ссылку ВкусВилла.")
        return dict(reply("\n\n".join(sections), allowed=bool(matched or found)),
                    basket_preview=list(matched.values()) or None,
                    catalogue_products=list(found.values()) if search_only else None,
                    options_by_name=options_by_name, nutrition_by_name=nutrition)

    def edit_basket(self, basket, edit, memory, personal):
        text = re.sub(r"\b(?:в|из)\s+(?:этой\s+)?корзин\w*", "", edit["body"], flags=re.I)
        chunks = re.split(
            r"(\s+и\s+замени\s+(?:е[её]|его|их)\s+|\s+на\s+|\s+до\s+)", text, maxsplit=1, flags=re.I
        )
        removal = chunks[0]
        replacement = chunks[2] if len(chunks) == 3 else ""
        name = removal.strip(" ,")
        rows = [row for row in basket.basket_items if basket_item_matches(name, row.name)]
        if len(rows) != 1:
            return reply("Какой товар изменить? В корзине есть " + ", ".join(row.name for row in basket.basket_items) + ".")
        old, = rows
        preview = [row for row in basket.basket_items if row.product_id != old.product_id]
        if edit["verb"].lower() in {"увеличь", "уменьши", "измени"}:
            match = AMOUNT.fullmatch(replacement.strip())
            quantity = parse_amount(match) if match else None
            if not quantity:
                return reply("До какого количества изменить товар? Укажите массу или число упаковок.")
            grams, packs = quantity
            if chunks[1].strip().lower() == "на":
                if packs and edit["verb"].lower() == "увеличь":
                    return self.add_packages(basket, packs, name)
                if packs or edit["verb"].lower() == "измени":
                    return reply("Укажите итоговое количество товара.")
                grams = old.grams + (grams if edit["verb"].lower() == "увеличь" else -grams)
                if not 1 <= grams <= 2000:
                    return reply("Укажите итоговую массу от 1 до 2000 г.")
            intent = CatalogueIntent(intent="basket", terms=[], choice=0, grams=0, portions=[
                Portion(product_id=old.product_id, grams=grams, packages=packs)
            ])
            result = self.preview_catalogue_basket(intent, [])
        elif replacement or edit["verb"].lower() in {"замени", "поменяй"}:
            query = replacement.strip()
            if re.fullmatch(r"друг\w* (?:подходящ\w* )?продукт\w*", query, flags=re.I):
                options = ("куриное филе", "филе индейки") if excluded_ingredient("убери рыбу", old.name) else ()
                restrictions = [*memory]
                if personal.profile:
                    restrictions.extend((personal.profile.goal, personal.profile.goalNote))
                query = next((option for option in options
                              if not any(excluded_ingredient(rule, option) for rule in restrictions)), "")
            if not valid_search_name(query):
                return reply("На какой продукт заменить «" + old.name + "»?")
            restrictions = [*memory]
            if personal.profile:
                restrictions.extend((personal.profile.goal, personal.profile.goalNote))
            if any(excluded_ingredient(rule, query) for rule in restrictions):
                return reply("Эта замена противоречит сохранённому ограничению. Какой другой продукт выбрать?")
            intent = CatalogueIntent(intent="basket", terms=[], choice=0, grams=0, portions=[
                Portion(name=query, grams=old.grams)
            ])
            result = self.preview_catalogue_basket(intent, [])
        else:
            result = {}
        if result and not (items := result.get("basket_preview")):
            return result
        if result:
            if any(row.product_id == items[0].product_id for row in preview):
                return reply("Этот товар уже в корзине. Укажите его итоговое количество.")
            preview.extend(items)
        if not preview:
            return reply("После исключения корзина станет пустой. Какой товар добавить взамен?")
        return dict(reply("Состав корзины обновлён. Подтвердите новый состав в разделе действий."),
                    basket_preview=preview, basket_plan_version=basket.basket_plan_version,
                    replaces_basket=basket.id, catalogue_response=True, basket_attempt=True, agents=["nutri"])

    def add_packages(self, basket, count, name):
        products = self.products
        rows = basket.basket_items
        matching = [row for row in rows if name and (
            product_match_score(name, row.name)
            or excluded_ingredient("убери " + name, row.name)
        )]
        product = matching[0] if len(matching) == 1 else rows[0] if not name and len(rows) == 1 else None
        if product is None:
            return reply("Какого товара добавить? В корзине есть " + ", ".join(row.name for row in rows) + ".")
        if not 1 <= count <= 40:
            return reply("Укажите количество от 1 до 40 упаковок.", allowed=False)
        try:
            card = asyncio.run(products.read("get_basket_product", {"product_id": product.product_id}))
        except ProductError as error:
            return reply(str(error), allowed=False)
        if not card.product or suspicious(card.product.name) or not card.package_grams:
            return reply("В карточке нет подтверждённой массы упаковки.", allowed=False)
        if card.sold_by_weight:
            return reply(f"«{card.product.name}» продаётся на вес. Укажите нужное количество в граммах.",
                         allowed=False)
        mass = Decimal(str(card.package_grams))
        total = Decimal(product.grams) + mass * count
        if total != total.to_integral_value() or total > 2000 or total > mass * 40:
            return reply("Итоговая масса должна быть в целых граммах, до 2 кг и 40 упаковок.", allowed=False)
        preview = [row.model_copy(update={"grams": int(total), "name": card.product.name})
                   if row.product_id == product.product_id else row for row in rows]
        return dict(reply("Количество обновлено. Проверьте и подтвердите новый состав в разделе действий."),
                    basket_preview=preview, basket_plan_version=basket.basket_plan_version,
                    replaces_basket=basket.id, catalogue_response=True, agents=["nutri"])
