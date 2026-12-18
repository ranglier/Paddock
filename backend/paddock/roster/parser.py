"""Validation et normalisation des trois fichiers produits par umadump.

Format établi sur un export réel (décembre 2026), décrit dans docs/fr/roster.md. Les clés inconnues sont ignorées :
une version plus récente d'umadump peut en ajouter. Les identifiants du jeu sont gardés tels quels ; leur traduction
en noms relève du référentiel (domaine ref).

Identifiant du compte de jeu de l'utilisateur (viewer_id) : lu pour être reconnu, puis oublié. Il n'entre dans
aucune structure renvoyée, ni dans aucun message d'erreur. Le propriétaire d'un ancêtre (owner_viewer_id) n'est
gardé que s'il diffère de l'utilisateur et de 0 : c'est alors un autre joueur, le prêteur. Les viewer_id vus dans
tous les fichiers de l'envoi sont réunis ; si aucun n'est lisible, aucun propriétaire n'est gardé (sinon l'identifiant
de l'utilisateur serait pris pour celui d'un prêteur) et le résumé le signale (revue de sécurité, B2).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

CARD_FILE = "card_data.json"
SUPPORT_FILE = "support_card_data.json"
TRAINED_FILE = "trained_chara_data.json"
EXPORT_FILES = (CARD_FILE, SUPPORT_FILE, TRAINED_FILE)

# Positions des ancêtres dans succession_chara_array : 10 et 20 les parents, 11 et 12 les parents de 10,
# 21 et 22 ceux de 20.
ANCESTOR_POSITIONS = (10, 20, 11, 12, 21, 22)
# Aptitudes : clé Paddock -> clé de l'export. Valeurs 1 à 8 (1 = G … 7 = A, 8 = S).
APTITUDE_KEYS = {
    "turf": "proper_ground_turf", "dirt": "proper_ground_dirt",
    "short": "proper_distance_short", "mile": "proper_distance_mile",
    "middle": "proper_distance_middle", "long": "proper_distance_long",
    "front": "proper_running_style_nige", "pace": "proper_running_style_senko",
    "late": "proper_running_style_sashi", "end": "proper_running_style_oikomi",
}
APTITUDE_MIN, APTITUDE_MAX = 1, 8
GAME_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


class ParseError(ValueError):
    """Fichier d'export qui n'a pas la forme attendue. Message en français, sans valeur d'identifiant de joueur."""


@dataclass(frozen=True)
class OwnedUma:
    card_id: int
    rarity: int
    talent_level: int
    obtained_at: str
    skills: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class OwnedSupport:
    support_card_id: int
    limit_break_count: int
    level: int
    max_level: int
    exp: int
    stock: int
    favorite: bool
    obtained_at: str


@dataclass(frozen=True)
class Skill:
    skill_id: int
    level: int


@dataclass(frozen=True)
class Factor:
    factor_id: int
    level: int


@dataclass(frozen=True)
class Ancestor:
    position_id: int
    card_id: int
    rank: int
    rarity: int
    talent_level: int
    factors: tuple[Factor, ...]
    saddles: tuple[int, ...]
    lender_viewer_id: int | None


@dataclass(frozen=True)
class DeckCard:
    slot: int
    support_card_id: int
    limit_break_count: int
    exp: int


@dataclass(frozen=True)
class Veteran:
    trained_chara_id: int
    card_id: int
    speed: int
    stamina: int
    power: int
    wiz: int
    guts: int
    aptitudes: dict[str, int]
    running_style: int
    rank: int
    rank_score: int
    chara_grade: int
    rarity: int
    talent_level: int
    scenario_id: int
    fans: int
    wins: int
    locked: bool
    created_at: str
    skills: list[Skill]
    factors: list[Factor]
    ancestors: list[Ancestor]
    deck: list[DeckCard]
    saddles: list[int]

    def fingerprint(self) -> str:
        """Empreinte du contenu, pour ne réécrire un vétéran que s'il a changé."""
        payload = json.dumps(_plain(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class ParsedExport:
    """Familles absentes de l'envoi : None (l'import ne les touche pas)."""

    umas: list[OwnedUma] | None = None
    supports: list[OwnedSupport] | None = None
    veterans: list[Veteran] | None = None
    hashes: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


NO_VIEWER_ID = ("Aucun viewer_id lisible dans l'envoi : les prêteurs des parents ne sont pas enregistrés (votre "
                "propre identifiant de joueur ne pourrait pas être distingué du leur).")


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {k: _plain(getattr(value, k)) for k in value.__dataclass_fields__}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


class _Reader:
    """Lecture d'un objet JSON avec un chemin lisible pour les messages d'erreur."""

    def __init__(self, file: str, where: str, data: Any) -> None:
        if not isinstance(data, dict):
            raise ParseError(f"{file}, {where} : objet JSON attendu")
        self.file, self.where, self.data = file, where, data

    def fail(self, key: str, problem: str) -> ParseError:
        return ParseError(f"{self.file}, {self.where}, clé « {key} » : {problem}")

    def raw(self, key: str) -> Any:
        if key not in self.data:
            raise self.fail(key, "absente")
        return self.data[key]

    def int(self, key: str, low: int | None = None, high: int | None = None) -> int:
        value = self.raw(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise self.fail(key, "entier attendu")
        if (low is not None and value < low) or (high is not None and value > high):
            raise self.fail(key, f"valeur hors de l'intervalle {low} à {high}")
        return value

    def date(self, key: str) -> str:
        value = self.raw(key)
        try:
            parsed = datetime.strptime(value, GAME_TIME_FORMAT) if isinstance(value, str) else None
        except ValueError:
            parsed = None
        if parsed is None:
            raise self.fail(key, "date attendue au format AAAA-MM-JJ HH:MM:SS")
        return parsed.strftime("%Y-%m-%dT%H:%M:%S")

    def list(self, key: str) -> list[Any]:
        value = self.raw(key)
        if not isinstance(value, list):
            raise self.fail(key, "liste attendue")
        return value

    def child(self, key: str, index: int, item: Any) -> _Reader:
        return _Reader(self.file, f"{self.where}, {key}[{index + 1}]", item)

    def object(self, key: str) -> _Reader:
        return _Reader(self.file, f"{self.where}, {key}", self.raw(key))


def _load(file: str, content: bytes) -> list[Any]:
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise ParseError(f"{file} : le fichier n'est pas un texte UTF-8") from None
    except RecursionError:
        raise ParseError(f"{file} : JSON trop profondément imbriqué") from None
    except json.JSONDecodeError as exc:
        raise ParseError(f"{file} : JSON invalide (ligne {exc.lineno}, colonne {exc.colno})") from None
    if not isinstance(data, list):
        raise ParseError(f"{file} : une liste d'objets est attendue au premier niveau")
    return data


def _items(file: str, data: list[Any]) -> list[_Reader]:
    return [_Reader(file, f"élément {i + 1}", item) for i, item in enumerate(data)]


def _check_unique(file: str, key: str, values: list[int]) -> None:
    seen: set[int] = set()
    for value in values:
        if value in seen:
            raise ParseError(f"{file} : « {key} » {value} en double")
        seen.add(value)


def _viewer_ids(items: list[_Reader]) -> set[int]:
    """Identifiants du compte de jeu présents dans le fichier (champ viewer_id de chaque élément)."""
    found: set[int] = set()
    for item in items:
        if "viewer_id" in item.data:
            found.add(item.int("viewer_id"))
    return found


def parse_umas(content: bytes) -> list[OwnedUma]:
    items = _items(CARD_FILE, _load(CARD_FILE, content))
    umas = []
    for item in items:
        skills = []
        for i, raw in enumerate(item.data.get("skill_data_array") or []):
            skill = item.child("skill_data_array", i, raw)
            skills.append((skill.int("skill_id"), skill.int("level")))
        umas.append(OwnedUma(card_id=item.int("card_id"), rarity=item.int("rarity", 1, 5),
                             talent_level=item.int("talent_level", 1, 5), obtained_at=item.date("create_time"),
                             skills=tuple(skills)))
    _check_unique(CARD_FILE, "card_id", [u.card_id for u in umas])
    return umas


def support_viewer_ids(content: bytes) -> set[int]:
    return _viewer_ids(_items(SUPPORT_FILE, _load(SUPPORT_FILE, content)))


def parse_supports(content: bytes) -> list[OwnedSupport]:
    items = _items(SUPPORT_FILE, _load(SUPPORT_FILE, content))
    _viewer_ids(items)
    cards = []
    for item in items:
        extra = item.object("extra_data")
        cards.append(OwnedSupport(
            support_card_id=item.int("support_card_id"), limit_break_count=item.int("limit_break_count", 0, 4),
            level=extra.int("level", 1), max_level=extra.int("max_level", 1), exp=item.int("exp", 0),
            stock=item.int("stock", 0), favorite=bool(item.int("favorite_flag")),
            obtained_at=item.date("possess_time")))
    _check_unique(SUPPORT_FILE, "support_card_id", [c.support_card_id for c in cards])
    return cards


def _factors(reader: _Reader) -> tuple[Factor, ...]:
    out = []
    for i, raw in enumerate(reader.list("factor_info_array")):
        factor = reader.child("factor_info_array", i, raw)
        out.append(Factor(factor.int("factor_id"), factor.int("level")))
    return tuple(out)


def _saddles(reader: _Reader) -> tuple[int, ...]:
    values = reader.list("win_saddle_id_array")
    if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
        raise reader.fail("win_saddle_id_array", "liste d'entiers attendue")
    return tuple(dict.fromkeys(values))


def _ancestor(reader: _Reader, self_ids: set[int] | None) -> Ancestor:
    """self_ids None : utilisateur inconnu, aucun propriétaire n'est gardé."""
    position = reader.raw("position_id")
    if position not in ANCESTOR_POSITIONS or isinstance(position, bool):
        raise reader.fail("position_id", "valeur inconnue (attendu : 10, 20, 11, 12, 21 ou 22)")
    owner = reader.int("owner_viewer_id", 0) if "owner_viewer_id" in reader.data else 0
    return Ancestor(position_id=position, card_id=reader.int("card_id"), rank=reader.int("rank"),
                    rarity=reader.int("rarity"), talent_level=reader.int("talent_level"),
                    factors=_factors(reader), saddles=_saddles(reader),
                    lender_viewer_id=None if owner == 0 or self_ids is None or owner in self_ids else owner)


def parse_veterans(content: bytes, self_ids: set[int] | None = None) -> list[Veteran]:
    return _parse_veterans(content, self_ids)[0]


def _parse_veterans(content: bytes, self_ids: set[int] | None) -> tuple[list[Veteran], bool]:
    """(vétérans, utilisateur reconnu). self_ids : viewer_id vus dans les autres fichiers de l'envoi (ceux de ce
    fichier y sont ajoutés) ; s'il n'y en a aucun, aucun propriétaire d'ancêtre n'est gardé."""
    items = _items(TRAINED_FILE, _load(TRAINED_FILE, content))
    known = (set(self_ids or ()) | _viewer_ids(items)) or None
    veterans = []
    for item in items:
        skills = []
        for i, raw in enumerate(item.list("skill_array")):
            skill = item.child("skill_array", i, raw)
            skills.append(Skill(skill.int("skill_id"), skill.int("level")))
        ancestors = [_ancestor(item.child("succession_chara_array", i, raw), known)
                     for i, raw in enumerate(item.list("succession_chara_array"))]
        positions = [a.position_id for a in ancestors]
        if len(set(positions)) != len(positions):
            raise item.fail("succession_chara_array", "position d'ancêtre en double")
        deck = []
        for i, raw in enumerate(item.list("support_card_list")):
            card = item.child("support_card_list", i, raw)
            deck.append(DeckCard(card.int("position"), card.int("support_card_id"),
                                 card.int("limit_break_count", 0, 4), card.int("exp", 0)))
        veterans.append(Veteran(
            trained_chara_id=item.int("trained_chara_id"), card_id=item.int("card_id"),
            speed=item.int("speed", 0), stamina=item.int("stamina", 0), power=item.int("power", 0),
            wiz=item.int("wiz", 0), guts=item.int("guts", 0),
            aptitudes={k: item.int(src, APTITUDE_MIN, APTITUDE_MAX) for k, src in APTITUDE_KEYS.items()},
            running_style=item.int("running_style"), rank=item.int("rank"), rank_score=item.int("rank_score", 0),
            chara_grade=item.int("chara_grade"), rarity=item.int("rarity"), talent_level=item.int("talent_level"),
            scenario_id=item.int("scenario_id"), fans=item.int("fans", 0), wins=item.int("wins", 0),
            locked=bool(item.int("is_locked")), created_at=item.date("create_time"),
            skills=skills, factors=list(_factors(item)), ancestors=ancestors, deck=deck,
            saddles=list(_saddles(item))))
    _check_unique(TRAINED_FILE, "trained_chara_id", [v.trained_chara_id for v in veterans])
    return veterans, known is not None


PARSERS = {CARD_FILE: parse_umas, SUPPORT_FILE: parse_supports, TRAINED_FILE: parse_veterans}


def parse_files(files: dict[str, bytes]) -> ParsedExport:
    """Lit un envoi (nom de fichier -> contenu). Un, deux ou trois des fichiers d'export ; tout autre nom est
    refusé. Lève ParseError au premier problème."""
    unknown = sorted(set(files) - set(EXPORT_FILES))
    if unknown:
        raise ParseError(f"Fichier inconnu : {', '.join(unknown)} (attendus : {', '.join(EXPORT_FILES)})")
    if not files:
        raise ParseError(f"Aucun fichier d'export fourni (attendus : {', '.join(EXPORT_FILES)})")
    parsed = ParsedExport()
    for name, content in files.items():
        parsed.hashes[name] = hashlib.sha256(content).hexdigest()
    if CARD_FILE in files:
        parsed.umas = parse_umas(files[CARD_FILE])
    if SUPPORT_FILE in files:
        parsed.supports = parse_supports(files[SUPPORT_FILE])
    if TRAINED_FILE in files:
        self_ids = support_viewer_ids(files[SUPPORT_FILE]) if SUPPORT_FILE in files else set()
        parsed.veterans, known = _parse_veterans(files[TRAINED_FILE], self_ids)
        if not known:
            parsed.warnings.append(NO_VIEWER_ID)
    return parsed
