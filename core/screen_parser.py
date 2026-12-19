"""
Envoie un screenshot à Claude Vision avec un prompt structuré pour extraire
les données de prix (commodités, équipements, vaisseaux) en JSON.
"""
import base64
import json
import re
import io
from pathlib import Path
from PIL import Image
from dotenv import load_dotenv
from core import llm
from core.logger import log
load_dotenv()

_log = log("screen_parser")

# Schéma JSON pour structured outputs (garantit un JSON valide, jamais tronqué)
_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "screen_type": {"type": "string"},
        "location": {"type": "string"},
        "commodities": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "price_buy": {"type": ["integer", "null"]},
                    "price_sell": {"type": ["integer", "null"]}
                },
                "required": ["name", "price_buy", "price_sell"]
            }
        },
        "equipment": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "category": {"type": ["string", "null"]},
                    "price": {"type": ["integer", "null"]}
                },
                "required": ["name", "category", "price"]
            }
        },
        "ships": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "price": {"type": ["integer", "null"]}
                },
                "required": ["name", "price"]
            }
        },
        "blueprints": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "category": {"type": ["string", "null"]},
                    "price": {"type": ["integer", "null"]},
                    "tier": {"type": ["integer", "null"]},
                    "fabrication_time": {"type": "string"},
                    "ingredients": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "name": {"type": "string"},
                                "slot": {"type": ["string", "null"]},
                                "quantity": {"type": ["number", "null"]},
                                "unit": {"type": ["string", "null"]},
                                "available": {"type": ["string", "null"]}
                            },
                            "required": ["name", "slot", "quantity", "unit", "available"]
                        }
                    },
                    "stats": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "attribute": {"type": "string"},
                                "base_value": {"type": ["number", "null"]},
                                "enhanced_value": {"type": ["number", "null"]},
                                "delta": {"type": "string"}
                            },
                            "required": ["attribute", "base_value", "enhanced_value", "delta"]
                        }
                    }
                },
                "required": ["name", "category", "price", "tier", "fabrication_time", "ingredients", "stats"]
            }
        },
        "summary": {"type": "string"}
    },
    "required": ["screen_type", "location", "commodities", "equipment", "ships", "blueprints", "summary"]
}

_EXTRACTION_PROMPT_SINGLE = """Tu es un extracteur de données pour Star Citizen. Analyse ce screenshot de jeu.

Réponds UNIQUEMENT avec un objet JSON valide, rien d'autre :
{
  "screen_type": "trading_terminal | equipment_shop | ship_dealer | blueprint_shop | fabrication_kiosk | other",
  "location": "nom du lieu/terminal/magasin visible ou chaine vide",
  "commodities": [
    {"name": "...", "price_buy": 1234, "price_sell": 5678}
  ],
  "equipment": [
    {"name": "...", "category": "weapon|armor|component|medical|other", "price": 1234}
  ],
  "ships": [
    {"name": "...", "price": 1234567}
  ],
  "blueprints": [
    {
      "name": "...",
      "category": "weapon|armor|component|ship_part|consumable|other ou le fil d'ariane visible (ex: Vehicles > Shields)",
      "price": 1234,
      "tier": 1,
      "fabrication_time": "13m 0s",
      "ingredients": [
        {"name": "Stileron", "slot": "SHELL", "quantity": 1, "unit": "unité|SCU|g|kg", "available": "ok|insuffisant"}
      ],
      "stats": [
        {"attribute": "Integrity", "base_value": 750.0, "enhanced_value": 750.0, "delta": null}
      ]
    }
  ],
  "summary": "description courte en français de ce qui est visible"
}

Interface Star Citizen — comment lire les prix :
- Terminal de trading : liste de commodités avec colonnes PRICE/BUY/SELL et chiffres en aUEC (ex: 4,370 ou 117,302). Les onglets en haut indiquent BUY ou SELL.
- Magasin équipement : liste d'items avec prix à droite en aUEC, souvent format "1,234 aUEC"
- Concessionnaire vaisseaux : noms de vaisseaux avec prix en aUEC très élevés (millions)
- Blueprint_shop (magasin qui VEND des blueprints) : nom, catégorie, prix — pas de fabrication_time ni stats, null si absents (tier/price) ou chaine vide (fabrication_time).
- Fabrication_kiosk (écran "FABRICATION KIOSK//FABRICATE" en jeu) : un blueprint DÉJÀ POSSÉDÉ, à fabriquer avec des matériaux.
  - "name" = nom de l'item à fabriquer (ex: FR-76), "category" = fil d'ariane affiché (ex: "Vehicles > SHIELDS")
  - "tier" = chiffre dans le badge Tier à côté du nom
  - "fabrication_time" = texte brut du champ "Fabrication Time" (ex: "13m 0s")
  - "ingredients" = une entrée par emplacement de matériau (SHELL, FIELD ARRAY, FREQUENCY CONTROLLER…) : "slot" = nom de l'emplacement, "name" = matériau choisi (ex: Stileron), "quantity"/"unit" = quantité requise si affichée, "available" = "insuffisant" si le texte "Not enough material" apparaît sur cette ligne, sinon "ok"
  - "stats" = chaque ligne du tableau STATISTICS : "attribute" = nom (Integrity, Max Shield Strength…), "base_value"/"enhanced_value" = les deux colonnes numériques, "delta" = colonne Delta (chaine vide si "-" ou vide)
- Les chiffres avec virgules sont des séparateurs de milliers (4,370 = quatre mille trois cent soixante-dix)
- TOUT ce qui ressemble à un prix numérique visible à l'écran doit être extrait
- screen_type = "other" seulement si vraiment aucune interface SC reconnue
- Ne jamais inventer de données — null si illisible (chaine vide "" pour location/fabrication_time/delta/summary, qui n'acceptent pas null)
"""

_EXTRACTION_PROMPT_TILED = """Tu es un extracteur de données pour Star Citizen.
L'image est fournie en 3 tuiles horizontales qui se chevauchent légèrement (tuile gauche, centrale, droite).
Analyse les 3 tuiles ensemble, fusionne les données et déduplique les items présents sur plusieurs tuiles.

Réponds UNIQUEMENT avec un objet JSON valide, rien d'autre :
{
  "screen_type": "trading_terminal | equipment_shop | ship_dealer | blueprint_shop | fabrication_kiosk | other",
  "location": "nom du lieu/terminal/magasin visible ou chaine vide",
  "commodities": [{"name": "...", "price_buy": 1234, "price_sell": 5678}],
  "equipment": [{"name": "...", "category": "weapon|armor|component|medical|other", "price": 1234}],
  "ships": [{"name": "...", "price": 1234567}],
  "blueprints": [{
    "name": "...", "category": "... ou fil d'ariane (ex: Vehicles > Shields)", "price": 1234,
    "tier": 1, "fabrication_time": "13m 0s",
    "ingredients": [{"name": "Stileron", "slot": "SHELL", "quantity": 1, "unit": "unité|SCU|g|kg", "available": "ok|insuffisant"}],
    "stats": [{"attribute": "Integrity", "base_value": 750.0, "enhanced_value": 750.0, "delta": ""}]
  }],
  "summary": "description courte en français de ce qui est visible"
}

Interface Star Citizen — comment lire les prix :
- Terminal de trading : liste de commodités avec colonnes PRICE/BUY/SELL et chiffres en aUEC (ex: 4,370 ou 117,302)
- Magasin équipement : liste d'items avec prix à droite en aUEC
- Concessionnaire vaisseaux : noms de vaisseaux avec prix en millions d'aUEC
- Blueprint_shop (magasin qui VEND des blueprints) : name/category/price, tier = null si absent, fabrication_time/stats = chaine vide/absents.
- Fabrication_kiosk ("FABRICATION KIOSK//FABRICATE" en jeu) : blueprint déjà possédé, à fabriquer.
  "tier" = badge Tier, "fabrication_time" = texte du champ Fabrication Time, "ingredients" = un par emplacement
  (slot = SHELL/FIELD ARRAY/... , available = "insuffisant" si "Not enough material" est affiché sur la ligne),
  "stats" = chaque ligne du tableau STATISTICS (attribute, base_value, enhanced_value, delta).
- Les chiffres avec virgules sont des séparateurs de milliers (4,370 = 4370)
- TOUT ce qui ressemble à un prix numérique visible doit être extrait
- Ne jamais inventer — null si illisible (chaine vide "" pour location/fabrication_time/delta/summary, qui n'acceptent pas null)
"""

# Limite max côté API pour Haiku (au-delà l'API redimensionne elle-même)
_MAX_TILE_PX = 1568


def _img_to_b64(img: Image.Image) -> str:
    """Convertit une image PIL en base64 PNG."""
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.standard_b64encode(buf.getvalue()).decode()


def _resize_to_max(img: Image.Image, max_px: int = _MAX_TILE_PX) -> Image.Image:
    """Redimensionne si le plus grand côté dépasse max_px."""
    w, h = img.size
    if max(w, h) <= max_px:
        return img
    if w >= h:
        return img.resize((max_px, int(h * max_px / w)), Image.LANCZOS)
    return img.resize((int(w * max_px / h), max_px), Image.LANCZOS)


def _make_tiles(img: Image.Image, n: int = 3, overlap: float = 0.10) -> list[Image.Image]:
    """
    Découpe img en n tuiles verticales avec overlap de chevauchement.
    Pour 5120px wide, n=3, overlap=0.10 → tuiles ~1900px avec ~190px de recouvrement.
    """
    w, h = img.size
    tile_w = int(w / (n - overlap * (n - 1)))
    step   = int(tile_w * (1 - overlap))
    tiles  = []
    for i in range(n):
        x0 = i * step
        x1 = min(x0 + tile_w, w)
        tiles.append(img.crop((x0, 0, x1, h)))
    return tiles


def _load_and_prep(image_path: Path) -> tuple[Image.Image, bool]:
    """Charge l'image et indique si elle nécessite le mode tiling."""
    img = Image.open(image_path)
    return img, img.size[0] > 3000


async def extract_screen_data(image_path: Path) -> dict:
    """
    Envoie le screenshot à Claude Vision (tiling pour ultra-wide, image unique sinon).
    Premier passage : image unique. Si peu de données → second passage en tiling.
    """
    import asyncio

    img, is_ultrawide = _load_and_prep(image_path)

    def _call_single(image: Image.Image) -> dict:
        b64 = _img_to_b64(_resize_to_max(image))
        resp = llm.messages(
            "screen_parser",
            model=llm.vision_model(),
            max_tokens=2500,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text",  "text": _EXTRACTION_PROMPT_SINGLE}
            ]}],
            output_config={"format": {"type": "json_schema", "schema": _JSON_SCHEMA}}
        )
        if resp.stop_reason == "max_tokens":
            _log.warning("Vision single tronquée")
        return json.loads(resp.content[0].text.strip())

    def _call_tiled(image: Image.Image) -> dict:
        tiles   = _make_tiles(image, n=3, overlap=0.10)
        content = []
        for t in tiles:
            b64 = _img_to_b64(_resize_to_max(t))
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        content.append({"type": "text", "text": _EXTRACTION_PROMPT_TILED})
        resp = llm.messages(
            "screen_parser",
            model=llm.vision_model(),
            max_tokens=2500,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": _JSON_SCHEMA}}
        )
        if resp.stop_reason == "max_tokens":
            _log.warning("Vision tiled tronquée")
        return json.loads(resp.content[0].text.strip())

    def _data_count(d: dict) -> int:
        return (len(d.get("commodities", [])) + len(d.get("equipment", []))
                + len(d.get("ships", [])) + len(d.get("blueprints", [])))

    def _log_result(data: dict, mode: str):
        _log.info(f"Vision {mode}: type={data.get('screen_type')} loc={data.get('location')} "
                  f"comms={len(data.get('commodities',[]))} equip={len(data.get('equipment',[]))} "
                  f"ships={len(data.get('ships',[]))} bp={len(data.get('blueprints',[]))}")

    def _call_tiled_sonnet(image: Image.Image) -> dict:
        """Fallback : même tiling mais avec le modèle vision de secours (plus précis, plus cher)."""
        tiles   = _make_tiles(image, n=3, overlap=0.10)
        content = []
        for t in tiles:
            b64 = _img_to_b64(_resize_to_max(t))
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        content.append({"type": "text", "text": _EXTRACTION_PROMPT_TILED})
        resp = llm.messages(
            "screen_parser",
            model=llm.vision_fallback_model(),
            max_tokens=2500,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": _JSON_SCHEMA}}
        )
        if resp.stop_reason == "max_tokens":
            _log.warning("Vision sonnet-fallback tronquée")
        return json.loads(resp.content[0].text.strip())

    try:
        if is_ultrawide:
            _log.info("Mode tiling (ultra-wide détecté)")
            data = await asyncio.to_thread(_call_tiled, img)
            _log_result(data, "tiled")

            # Si 0 données et pas clairement "other", retenter avec Sonnet (1 seul essai)
            if _data_count(data) == 0 and data.get("screen_type") != "other":
                _log.info("Tiling Haiku = 0 données, fallback Sonnet")
                data = await asyncio.to_thread(_call_tiled_sonnet, img)
                _log_result(data, "tiled-sonnet-fallback")
        else:
            _log.info("Mode single image")
            data = await asyncio.to_thread(_call_single, img)
            _log_result(data, "single")

            # Si 0 données sur résolution normale, retenter avec Sonnet
            if _data_count(data) == 0 and data.get("screen_type") != "other":
                _log.info("Single Haiku = 0 données, fallback Sonnet")
                def _call_single_sonnet(image: Image.Image) -> dict:
                    b64 = _img_to_b64(_resize_to_max(image))
                    resp = llm.messages(
                        "screen_parser",
                        model=llm.vision_fallback_model(),
                        max_tokens=2500,
                        messages=[{"role": "user", "content": [
                            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                            {"type": "text",  "text": _EXTRACTION_PROMPT_SINGLE}
                        ]}],
                        output_config={"format": {"type": "json_schema", "schema": _JSON_SCHEMA}}
                    )
                    return json.loads(resp.content[0].text.strip())
                data = await asyncio.to_thread(_call_single_sonnet, img)
                _log_result(data, "single-sonnet-fallback")

        return data

    except Exception as e:
        _log.error(f"Vision erreur: {e}")
        return {}


def format_extraction(data: dict) -> str:
    """Formate les données extraites pour l'affichage dans l'overlay."""
    if not data or data.get("screen_type") == "other":
        return data.get("summary", "")

    lines = []
    loc = data.get("location")
    stype = data.get("screen_type", "")

    if stype == "trading_terminal":
        lines.append(f"Terminal : {loc or 'inconnu'}")
        comms = data.get("commodities", [])
        if comms:
            # Trier par marge décroissante
            def margin(c):
                b, s = c.get("price_buy") or 0, c.get("price_sell") or 0
                return s - b if b and s else 0
            comms.sort(key=margin, reverse=True)
            for c in comms[:8]:
                b = f"{c['price_buy']:,}" if c.get("price_buy") else "—"
                s = f"{c['price_sell']:,}" if c.get("price_sell") else "—"
                m = margin(c)
                mstr = f" +{m:,}" if m > 0 else ""
                lines.append(f"  {c['name']} | achat {b} | vente {s}{mstr}")

    elif stype == "equipment_shop":
        lines.append(f"Magasin : {loc or 'inconnu'}")
        for e in data.get("equipment", [])[:10]:
            p = f"{e['price']:,} aUEC" if e.get("price") else "prix inconnu"
            lines.append(f"  {e['name']} ({e.get('category','')}) — {p}")

    elif stype == "ship_dealer":
        lines.append(f"Concessionnaire : {loc or 'inconnu'}")
        for s in data.get("ships", [])[:8]:
            p = f"{s['price']:,} aUEC" if s.get("price") else "prix inconnu"
            lines.append(f"  {s['name']} — {p}")

    elif stype == "blueprint_shop":
        lines.append(f"Blueprints : {loc or 'inconnu'}")
        for b in data.get("blueprints", [])[:8]:
            p = f"{b['price']:,} aUEC" if b.get("price") else "prix inconnu"
            tier = f" (Tier {b['tier']})" if b.get("tier") else ""
            lines.append(f"  {b['name']}{tier} — {p}")
            for ing in b.get("ingredients", [])[:6]:
                q = f"{ing['quantity']} " if ing.get("quantity") else ""
                u = ing.get("unit", "")
                lines.append(f"    · {q}{u} {ing['name']}")

    elif stype == "fabrication_kiosk":
        lines.append(f"Fabrication : {loc or 'inconnu'}")
        for b in data.get("blueprints", [])[:3]:
            tier = f" (Tier {b['tier']})" if b.get("tier") else ""
            cat  = f" — {b['category']}" if b.get("category") else ""
            lines.append(f"  {b['name']}{tier}{cat}")
            if b.get("fabrication_time"):
                lines.append(f"    Temps : {b['fabrication_time']}")
            for ing in b.get("ingredients", [])[:8]:
                slot = f"[{ing['slot']}] " if ing.get("slot") else ""
                q    = f"{ing['quantity']} " if ing.get("quantity") else ""
                u    = ing.get("unit", "")
                warn = " ⚠ insuffisant" if (ing.get("available") or "").lower().startswith("insuffis") else ""
                lines.append(f"    · {slot}{q}{u} {ing['name']}{warn}")
            for st in b.get("stats", [])[:6]:
                base = st.get("base_value")
                enh  = st.get("enhanced_value")
                if base is not None and enh is not None:
                    delta = f" ({st['delta']})" if st.get("delta") else ""
                    lines.append(f"    {st['attribute']} : {base:g} → {enh:g}{delta}")

    if data.get("summary"):
        lines.append(data["summary"])

    return "\n".join(lines)
