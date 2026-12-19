import httpx

BASE_URL = "https://api.star-citizen.wiki/api/v2"
UEX_URL  = "https://uexcorp.space/api/2.0"


async def _search_items(query: str, limit: int = 3) -> list:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{BASE_URL}/items", params={
            "filter[name]": query,
            "include": "shops",
            "limit": limit
        })
        r.raise_for_status()
        return r.json().get("data", [])


async def _search_vehicles(query: str, limit: int = 3) -> list:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{BASE_URL}/vehicles", params={
            "filter[name]": query,
            "limit": limit
        })
        r.raise_for_status()
        return r.json().get("data", [])


async def search_item(query: str) -> dict | None:
    """
    Recherche intelligente : essaie plusieurs variantes du nom
    pour gérer les cas comme "Badger 227" → "CF-227 Badger Repeater".
    """
    tokens = query.split()

    # Liste de requêtes à tenter dans l'ordre
    attempts = [query]

    # Chaque token seul (si > 2 caractères)
    for t in tokens:
        if len(t) > 2 and t not in attempts:
            attempts.append(t)

    # Combinaisons de 2 tokens
    for i in range(len(tokens)):
        for j in range(len(tokens)):
            if i != j:
                combo = f"{tokens[i]} {tokens[j]}"
                if combo not in attempts:
                    attempts.append(combo)

    for attempt in attempts:
        items = await _search_items(attempt, limit=10)
        if items:
            scored = []
            for item in items:
                name = item.get("name", "").lower()
                # Score 1: tokens de la query présents dans le nom
                name_score = sum(1 for t in tokens if t.lower() in name)
                # Score 2: bonus si des données de prix existent
                has_prices = len(item.get("uex_prices", {}).get("purchase", [])) > 0
                price_bonus = 1 if has_prices else 0
                scored.append((name_score, price_bonus, item))
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            return scored[0][2]

    return None


async def get_vehicles(name: str) -> dict | None:
    tokens = name.split()
    attempts = [name] + [t for t in tokens if len(t) > 2]

    for attempt in attempts:
        items = await _search_vehicles(attempt)
        if items:
            return items[0]
    return None


async def get_trade_routes(max_scu: int = 8, top_n: int = 5) -> str:
    """
    Récupère les meilleures routes de trading depuis UEX Corp.
    Classe par profit/SCU (price_sell - price_buy).
    max_scu : capacité cargo du vaisseau (filtre les boites trop grandes).
    """
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.get(
                f"{UEX_URL}/commodities",
                params={"limit": 200},
                headers={"User-Agent": "ARIA/1.0"}
            )
            r.raise_for_status()
            data = r.json().get("data", [])
    except Exception:
        return ""

    routes = []
    for c in data:
        if not c.get("is_available_live"):
            continue
        buy  = c.get("price_buy", 0) or 0
        sell = c.get("price_sell", 0) or 0
        if buy <= 0 or sell <= 0:
            continue
        margin = sell - buy
        if margin <= 0:
            continue
        # Filtrer si la plus petite boite est > max_scu
        boxes = c.get("box_sizes_scu", [0])
        min_box = min(boxes) if boxes else 1
        if min_box > max_scu:
            continue
        routes.append({
            "name":   c.get("name", "?"),
            "kind":   c.get("kind", ""),
            "buy":    buy,
            "sell":   sell,
            "margin": margin,
            "illegal": bool(c.get("is_illegal")),
        })

    routes.sort(key=lambda x: x["margin"], reverse=True)
    top = routes[:top_n]

    if not top:
        return ""

    lines = [f"Top {top_n} routes de trading (données UEX Corp en temps réel) :"]
    for i, r in enumerate(top, 1):
        flag = " [ILLÉGAL]" if r["illegal"] else ""
        lines.append(
            f"{i}. {r['name']}{flag} — achat {r['buy']:,} / vente {r['sell']:,} "
            f"= +{r['margin']:,} aUEC/SCU"
        )
    return "\n".join(lines)


def format_item(item: dict) -> str:
    if not item:
        return "Item not found in database."

    lines = [f"Name: {item.get('name', 'Unknown')}"]

    classification = item.get("classification_label") or item.get("type")
    if classification:
        lines.append(f"Type: {classification}")
    if item.get("size"):
        lines.append(f"Size: {item['size']}")
    if item.get("mass"):
        lines.append(f"Mass: {item['mass']} kg")
    if item.get("rarity"):
        lines.append(f"Rarity: {item['rarity']}")

    desc_data = item.get("description_data", [])
    for entry in desc_data:
        name = entry.get("name", "")
        value = entry.get("value", "")
        if name and value:
            lines.append(f"{name}: {value}")

    # Prix et lieux d'achat via uex_prices
    uex = item.get("uex_prices", {})
    purchases = uex.get("purchase", [])
    if purchases:
        lines.append("Disponible chez :")
        for p in purchases[:5]:
            terminal = p.get("terminal_name", "?")
            location = p.get("starmap_location", {})
            loc_name = location.get("name", "") if isinstance(location, dict) else ""
            parent = location.get("parent_name", "") if isinstance(location, dict) else ""
            price = p.get("price_buy")
            loc_str = f"{loc_name}, {parent}" if parent and parent != loc_name else loc_name
            if price:
                lines.append(f"  - {terminal} ({loc_str}) : {price} aUEC")
            else:
                lines.append(f"  - {terminal} ({loc_str})")

    desc = item.get("description", {})
    if isinstance(desc, dict):
        text = desc.get("fr_FR") or desc.get("en_EN") or ""
        if text:
            lines.append(f"Description: {text[:300]}")

    return "\n".join(lines)
