"""Outils du connecteur pour la veille : watch_status (lecture) et watch_ack (administrateur).
Les alertes sont communes à l'instance."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from paddock.core.toolkit import Tool, ToolContext, ToolError, clamp_limit, register_overview, register_tool
from paddock.watch import versions
from paddock.watch.alerts import ANNOUNCEMENTS_URL, alert_to_dict, get_alert
from paddock.watch.http import iso
from paddock.watch import settings as watch_settings

ACK_STATES = ("seen", "done")
ENABLED_BY = {"env": "configuration du serveur", "admin": "Administration > Réglages", "default": "valeur par défaut"}


def _enabled(ctx: ToolContext) -> dict[str, Any]:
    """État réel de la veille : réglage de l'administration, ou configuration du serveur qui prime."""
    settings = watch_settings.load_for(ctx.conn) if ctx.db_path is None else watch_settings.load(ctx.db_path)
    return {"enabled": settings.enabled, "enabled_by": ENABLED_BY.get(settings.source, settings.source),
            "interval_hours": settings.interval_hours}


def _offset(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def watch_status(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    conn = ctx.conn
    limit, offset = clamp_limit(args.get("limit", 10)), _offset(args.get("offset"))
    where = "" if args.get("include_done") else "WHERE state != 'done'"
    total = conn.execute(f"SELECT COUNT(*) FROM watch_alerts {where}").fetchone()[0]
    rows = conn.execute(f"SELECT * FROM watch_alerts {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                        (limit, offset)).fetchall()
    version = versions.latest_version(conn)
    if version:
        version = {k: version[k] for k in ("region", "app_version", "resource_version", "announced_at",
                                           "observed_at", "last_seen_at")}
    schedule = versions.schedule_state(conn)
    schedule.pop("task", None)
    return {
        **_enabled(ctx),
        "settings_hint": "Activation et intervalle : Paddock, Administration > Réglages (section Veille).",
        "version": version,
        "version_source": versions.VERSION_URL,
        "schedule": schedule,
        "alerts": {"items": [alert_to_dict(r) for r in rows], "total": total},
        "announcements_url": ANNOUNCEMENTS_URL,
        "note": "Une alerte signale un changement à vérifier ; le texte des annonces officielles n'est pas lu "
                "par Paddock.",
    }


def watch_ack(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.account_id is None or not ctx.is_admin:   # admin_only appliqué par le socle ; garde pour un appel direct
        raise ToolError("Réservé à un administrateur : les alertes sont communes à l'instance")
    state = args.get("state")
    if state not in ACK_STATES:
        raise ToolError("state doit valoir « seen » (vue) ou « done » (traitée)")
    try:
        alert_id = int(args.get("id"))
    except (TypeError, ValueError):
        raise ToolError("id : identifiant d'alerte entier attendu") from None
    cur = ctx.conn.execute("UPDATE watch_alerts SET state = ?, state_at = ?, state_by = ? WHERE id = ?",
                           (state, iso(datetime.now(timezone.utc)), ctx.account_id, alert_id))
    if cur.rowcount == 0:
        raise ToolError(f"Alerte {alert_id} introuvable")
    return {"alert": get_alert(ctx.conn, alert_id)}


WATCH_STATUS = register_tool(Tool(
    name="watch_status",
    description="Veille des changements du jeu (serveur Global) : dernière version relevée et sa date, état du "
                "relevé, alertes non traitées (version du jeu changée, référentiel modifié avec les objets "
                "touchés). Les alertes renvoient à la page des annonces officielles, à lire par un humain.",
    input_schema={
        "type": "object",
        "properties": {
            "include_done": {"type": "boolean", "description": "inclure les alertes traitées"},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        },
        "additionalProperties": False,
    },
    handler=watch_status,
))

WATCH_ACK = register_tool(Tool(
    name="watch_ack",
    description="Marque une alerte de veille vue (seen) ou traitée (done). Réservé à un administrateur (outil "
                "publié aux seuls administrateurs).",
    input_schema={
        "type": "object",
        "properties": {
            "id": {"type": "integer", "description": "identifiant de l'alerte (watch_status)"},
            "state": {"type": "string", "enum": list(ACK_STATES)},
        },
        "required": ["id", "state"],
        "additionalProperties": False,
    },
    handler=watch_ack,
    write=True,
    admin_only=True,
))


def overview_block(ctx: ToolContext) -> dict[str, Any]:
    """Bloc « watch » de l'outil overview : veille activée, dernière version relevée, alertes ouvertes."""
    version = versions.latest_version(ctx.conn)
    open_alerts = ctx.conn.execute("SELECT COUNT(*) FROM watch_alerts WHERE state != 'done'").fetchone()[0]
    schedule = versions.schedule_state(ctx.conn)
    return {**_enabled(ctx),
            "version": None if version is None else {k: version[k] for k in ("app_version", "resource_version",
                                                                             "observed_at", "last_seen_at")},
            "last_success_at": schedule["last_success_at"], "last_error": schedule["last_error"],
            "open_alerts": open_alerts, "tool": "watch_status"}


register_overview("watch", overview_block)
