"""
Regression -- l'API Anthropic rejette les schemas de structured outputs avec
plus de 16 parametres nullable/union ("Schemas contains too many parameters
with union types... limit: 16 parameters with unions"). _JSON_SCHEMA en
avait 18 (location, fabrication_time, delta, summary en plus des champs prix)
-> extract_screen_data() echouait a CHAQUE screenshot avec une erreur 400,
silencieusement masquee en "Rien de notable detecte" par screenshot_watcher.py
(aucune distinction entre "rien trouve" et "l'appel API a plante").

Confirme sur un vrai screenshot utilisateur (magasin equipement, LEVSKI) :
0 resultat/erreur 400 avant le fix, extraction correcte de 6 items apres.
"""
from core.screen_parser import _JSON_SCHEMA


def _count_union_types(schema) -> int:
    """Compte recursivement les proprietes dont 'type' est une liste
    (ex: ["string","null"]) -- c'est ce qu'Anthropic limite a 16."""
    count = 0
    if isinstance(schema, dict):
        if isinstance(schema.get("type"), list):
            count += 1
        for key, value in schema.items():
            if key == "type":
                continue
            count += _count_union_types(value)
    elif isinstance(schema, list):
        for item in schema:
            count += _count_union_types(item)
    return count


def test_schema_stays_under_anthropic_union_type_limit():
    """Limite documentee par l'API (erreur 400 reelle observee a 18) : 16."""
    n = _count_union_types(_JSON_SCHEMA)
    assert n <= 16, (
        f"{n} parametres nullable/union dans _JSON_SCHEMA -- l'API Anthropic "
        "rejette au-dela de 16 (erreur 400 'too many parameters with union "
        "types'), chaque screenshot echouerait silencieusement"
    )


def test_schema_still_requires_all_top_level_fields():
    """Le passage a des types non-nullables (location/fabrication_time/
    delta/summary) ne doit pas les rendre optionnels."""
    required = set(_JSON_SCHEMA["required"])
    assert {"screen_type", "location", "commodities", "equipment",
           "ships", "blueprints", "summary"} <= required


def test_formerly_nullable_fields_are_plain_string_not_union():
    """Ces 4 champs sont passes de ["string","null"] a "string" (sentinelle
    "" ) pour liberer de la marge sous la limite -- sans casser les checks
    falsy existants en aval (verifie : aucun 'is None' strict sur ces champs)."""
    props = _JSON_SCHEMA["properties"]
    assert props["location"]["type"] == "string"
    assert props["summary"]["type"] == "string"
    bp_props = props["blueprints"]["items"]["properties"]
    assert bp_props["fabrication_time"]["type"] == "string"
    stats_props = bp_props["stats"]["items"]["properties"]
    assert stats_props["delta"]["type"] == "string"


def test_price_and_numeric_fields_remain_nullable():
    """Les champs numeriques restent ["type","null"] -- pas de sentinelle 0
    qui casserait 'if base is not None and enh is not None' (base_value/
    enhanced_value) ou introduirait un faux prix '0 aUEC' affiche."""
    props = _JSON_SCHEMA["properties"]
    bp_props = props["blueprints"]["items"]["properties"]
    stats_props = bp_props["stats"]["items"]["properties"]
    assert stats_props["base_value"]["type"] == ["number", "null"]
    assert stats_props["enhanced_value"]["type"] == ["number", "null"]
    comm_props = props["commodities"]["items"]["properties"]
    assert comm_props["price_buy"]["type"] == ["integer", "null"]
