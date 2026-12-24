"""Chaîne d'import d'un master.mdb reçu (envoi du script de synchronisation, page de dépôt, commande import-ref).

1. Le fichier est posé dans <données>/reference/master.incoming.mdb et reconnu comme base du jeu.
2. ref.importer.import_master le charge dans les tables ref_*.
3. La copie courante devient master.previous.mdb, le fichier reçu devient master.mdb (renommages atomiques).
4. S'il y avait une copie précédente : watch.diff.compare(ancienne, nouvelle), alerte « référentiel modifié »
   (watch.diff.record_reference_change) et faits rattachés aux objets modifiés signalés à revoir
   (knowledge.hygiene.flag_after_reference_change).
5. watch.notify.notify_pending, sans jamais faire échouer l'import si la notification échoue.

Le référentiel est commun à l'instance : qui peut envoyer master.mdb est décidé par l'appelant (reference_policy).
"""

from __future__ import annotations

import contextlib
import fcntl
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.knowledge import hygiene, model as knowledge_model
from paddock.ref import event_skills
from paddock.ref.importer import import_master
from paddock.watch import diff, http, notify
from paddock.watch import settings as watch_settings

log = logging.getLogger("paddock.ref")

REFERENCE_DIR = "reference"
CURRENT = "master.mdb"
PREVIOUS = "master.previous.mdb"
INCOMING = "master.incoming.mdb"
# Tables qu'une base du jeu doit contenir pour être reconnue.
REQUIRED_TABLES = ("text_data", "skill_data", "card_data")
RESPONSE_IDS = 50
POLICY_ENV = "PADDOCK_REF_UPLOAD"
LOCK_FILE = ".import.lock"
_lock = threading.Lock()


class MasterError(ValueError):
    """Fichier reçu qui n'est pas une base du jeu (message en français, sans chemin)."""


def reference_policy(env: Mapping[str, str] | None = None) -> str:
    """PADDOCK_REF_UPLOAD : « admin » (défaut, administrateurs seulement) ou « any » (tout compte)."""
    value = (os.environ if env is None else env).get(POLICY_ENV, "").strip().lower()
    return "any" if value == "any" else "admin"


def may_upload(is_admin: bool, env: Mapping[str, str] | None = None) -> bool:
    return is_admin or reference_policy(env) == "any"


REFUSED = ("master.mdb non importé : le référentiel est commun à l'instance, son envoi est réservé aux "
           "administrateurs (réglage PADDOCK_REF_UPLOAD=any pour l'ouvrir à tout compte). Les fichiers d'export "
           "ont été traités ; lancer le script avec -SkipMaster pour ne plus l'envoyer.")


def reference_dir(data_dir: Path) -> Path:
    path = Path(data_dir) / REFERENCE_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def lock_path(data_dir: Path) -> Path:
    return reference_dir(data_dir) / LOCK_FILE


@contextlib.contextmanager
def import_lock(data_dir: Path) -> Iterator[None]:
    """Un seul import à la fois : verrou du processus (fils de travail du serveur) et verrou de fichier dans le
    dossier de données (fcntl.flock), qu'une commande import-ref lancée à côté du serveur prend aussi (intégration
    C9). Attente sans limite : un import dure quelques secondes."""
    with _lock, lock_path(data_dir).open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def clean_leftovers(data_dir: Path) -> int:
    """Au démarrage : retire les fichiers reçus restés après un arrêt brutal (master.*.part, master.incoming.mdb).
    Rien n'est retiré si un import tient le verrou (commande import-ref lancée à côté). Renvoie le nombre retiré."""
    folder = reference_dir(data_dir)
    if not _lock.acquire(blocking=False):
        return 0
    try:
        with lock_path(data_dir).open("a+", encoding="utf-8") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            removed = 0
            for path in [*folder.glob("master.*.part"), folder / INCOMING]:
                if path.is_file():
                    path.unlink(missing_ok=True)
                    removed += 1
            fcntl.flock(handle, fcntl.LOCK_UN)
            return removed
    finally:
        _lock.release()


def check_master(path: Path) -> None:
    """Lève MasterError si le fichier n'est pas une base SQLite du jeu."""
    try:
        conn = diff.open_read_only(path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            conn.close()
    except (sqlite3.DatabaseError, FileNotFoundError):
        raise MasterError("master.mdb : fichier illisible (base SQLite du jeu attendue)") from None
    missing = [t for t in REQUIRED_TABLES if t not in tables]
    if missing:
        raise MasterError(f"master.mdb : base du jeu non reconnue (tables absentes : {', '.join(missing)})")


def _objects_for_knowledge(objects: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """Types d'objets de la comparaison connus de la base de connaissance (skill, uma, support_card…)."""
    return {kind: ids for kind, ids in objects.items() if kind in knowledge_model.OBJECT_TYPES}


def _comparison(summary: dict[str, Any]) -> dict[str, Any]:
    return {"changed": summary["changed"],
            "objects": {k: ids[:RESPONSE_IDS] for k, ids in summary["objects"].items()},
            "objects_count": {k: len(ids) for k, ids in summary["objects"].items()},
            "objects_truncated": summary["objects_truncated"] or any(
                len(ids) > RESPONSE_IDS for ids in summary["objects"].values())}


def install_master(db_path: Path, data_dir: Path, source: Path, *, move: bool = False,
                   notify_transport: http.Transport | None = None,
                   resource_version: str | None = None) -> dict[str, Any]:
    """Importe le master.mdb source et enchaîne comparaison, alerte, signalements et notification.
    move : le fichier source (temporaire, dans le dossier de données) est déplacé au lieu d'être copié.
    Lève MasterError si le fichier n'est pas reconnu (rien n'est importé)."""
    folder = reference_dir(data_dir)
    incoming, current, previous = folder / INCOMING, folder / CURRENT, folder / PREVIOUS
    # Import, renommages, comparaison et alerte sous le même verrou : un second envoi ne remplace pas les copies
    # pendant que la comparaison les lit.
    with import_lock(data_dir):
        try:
            if move:
                os.replace(source, incoming)
            else:
                shutil.copyfile(source, incoming)
            check_master(incoming)
            imported = import_master(db_path, incoming, resource_version)
        except BaseException:
            incoming.unlink(missing_ok=True)
            raise
        # Skills d'événements écartés faute de carte ou de skill connu : ceux que cet import apporte entrent.
        try:
            with db.transaction(db_path) as conn:
                event_skills.promote(conn)
        except Exception:  # noqa: BLE001 : donnée annexe, reprise au prochain relevé ; l'import va à son terme
            log.exception("Skills d'événements : mise à jour après import en échec")
        had_previous = current.is_file()
        if had_previous:
            os.replace(current, previous)
        os.replace(incoming, current)

        out: dict[str, Any] = {
            "status": "imported",
            "import": {k: imported[k] for k in ("import_id", "imported_at", "sha256", "duration_ms", "changed")},
            "warnings": imported["warnings"],
            "comparison": None, "alert_id": None, "flagged_notes": 0, "notified": 0,
        }
        if had_previous:
            summary = diff.compare(previous, current)
            out["comparison"] = _comparison(summary)
            with db.transaction(db_path) as conn:
                out["alert_id"] = diff.record_reference_change(conn, summary)
                if summary["changed"]:
                    out["flagged_notes"] = hygiene.flag_after_reference_change(
                        conn, _objects_for_knowledge(summary["objects"]))
    try:
        conn = db.connect(db_path)
        try:
            out["notified"] = notify.notify_pending(conn, watch_settings.load(db_path),
                                                    notify_transport or http.urllib_transport)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - une notification ne fait jamais échouer un import
        log.exception("Notification après import du référentiel")
    return out
