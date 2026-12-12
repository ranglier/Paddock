"""Commandes de Paddock : `python -m paddock create-admin <identifiant>`, `python -m paddock backup`,
`python -m paddock import-ref <master.mdb>`, `python -m paddock import-doc <fichier> --title … --version …`,
`python -m paddock doc-source add|list|check` (sources des textes de référence ; voie normale : l'interface).

Le mot de passe d'un administrateur n'est jamais un argument (il resterait dans l'historique du shell et dans la
liste des processus) : saisi au clavier sans écho, deux fois, ou lu dans un fichier de secret (--password-file).
"""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from paddock.core import accounts, backup, db
from paddock.core.config import load_settings


class PasswordError(Exception):
    pass


def _read_password(path: str | None) -> str:
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise PasswordError(f"Lecture du fichier de mot de passe impossible : {exc.strerror}") from None
    first = getpass.getpass("Mot de passe : ")
    if getpass.getpass("Mot de passe (confirmation) : ") != first:
        raise PasswordError("Les deux saisies diffèrent : aucun compte créé.")
    return first


def create_admin(args: argparse.Namespace) -> int:
    if not re.fullmatch(accounts.USERNAME_PATTERN, args.username):
        print("Identifiant invalide : lettres, chiffres, point, tiret ou tiret bas (2 à 40 caractères).",
              file=sys.stderr)
        return 2
    try:
        password = _read_password(args.password_file)
    except PasswordError as exc:
        print(exc, file=sys.stderr)
        return 1
    if not accounts.PASSWORD_MIN <= len(password) <= accounts.PASSWORD_MAX:
        print(f"Mot de passe invalide : {accounts.PASSWORD_MIN} à {accounts.PASSWORD_MAX} caractères.",
              file=sys.stderr)
        return 2
    cfg = load_settings()
    db.migrate(cfg.db_path)
    try:
        accounts.create_account(cfg.db_path, args.username, password, role="admin",
                                display_name=args.display_name or "")
    except accounts.AccountExists as exc:
        print(f"{exc} : aucun compte créé.", file=sys.stderr)
        return 1
    except ValidationError:
        print("Données du compte invalides : aucun compte créé.", file=sys.stderr)
        return 2
    print(f"Administrateur « {args.username} » créé.")
    return 0


def run_backup(args: argparse.Namespace) -> int:
    cfg = load_settings()
    if not cfg.db_path.exists():
        print(f"Aucune base à sauvegarder dans {cfg.data_dir}.", file=sys.stderr)
        return 1
    try:
        print(backup.backup(cfg, args.keep, args.suffix))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


def import_ref(args: argparse.Namespace) -> int:
    """Délègue à la chaîne du référentiel (ref/pipeline.py) : import, copie gardée, comparaison, alerte."""
    from paddock.ref import importer, pipeline
    source = Path(args.master)
    if not source.is_file():
        print(f"Fichier introuvable : {source}", file=sys.stderr)
        return 2
    cfg = load_settings()
    db.migrate(cfg.db_path)
    try:
        result = pipeline.install_master(cfg.db_path, cfg.data_dir, source, resource_version=args.resource_version)
    except pipeline.MasterError as exc:
        print(exc, file=sys.stderr)
        return 1
    with db.transaction(cfg.db_path, write=False) as conn:
        summary = json.loads(conn.execute("SELECT summary FROM ref_imports WHERE id = ?",
                                          (result["import"]["import_id"],)).fetchone()[0])
    print(importer.format_summary({**result["import"], "tables": summary, "warnings": result["warnings"]}))
    comparison = result["comparison"]
    if comparison is None:
        print("Première copie gardée : comparaison au prochain import.")
    else:
        counts = ", ".join(f"{k} : {v}" for k, v in sorted(comparison["objects_count"].items())) or "aucun"
        print(f"Comparaison avec la copie précédente : objets touchés {counts} ; alerte "
              f"{result['alert_id'] or 'aucune'} ; {result['flagged_notes']} fait(s) signalé(s) à revoir.")
    return 0


def import_doc(args: argparse.Namespace) -> int:
    """Délègue à la commande de la base de connaissance (python -m paddock.knowledge.docs)."""
    from paddock.knowledge import docs
    if not Path(args.file).is_file():
        print(f"Fichier introuvable : {args.file}", file=sys.stderr)
        return 2
    argv = ["--db", str(load_settings().db_path), "--title", args.title, "--version", args.version]
    for flag, value in (("--date", args.date), ("--url", args.url)):
        if value:
            argv += [flag, value]
    return docs.main([*argv, args.file])


def _print_check(result: dict) -> None:
    from paddock.knowledge import sources
    label = sources.STATUS_LABELS.get(result["status"], result["status"])
    line = f"{result['title']} : vérification {label}"
    summary = result.get("summary")
    if summary:
        line += (f" ; {summary['sections']} section(s), {summary['added']} ajoutée(s), {summary['modified']} "
                 f"modifiée(s), {summary['removed']} retirée(s), {summary['flagged_facts']} fait(s) à revoir")
    if result.get("message"):
        line += f" ; {result['message']}"
    print(f"{line} ; prochaine échéance {result.get('next_due_at') or '-'}.")


def doc_source(args: argparse.Namespace) -> int:
    """Sources des textes de référence : déclaration, liste, vérification immédiate (knowledge/fetch.py)."""
    from paddock.knowledge import fetch, sources
    db_path = load_settings().db_path
    db.migrate(db_path)
    if args.action == "add":
        try:
            with db.transaction(db_path) as conn:
                source = sources.create_source(conn, args.title, args.url, interval_days=args.interval_days)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"Source « {source['title']} » déclarée (n° {source['id']}, tous les {source['interval_days']} j).")
        if not args.no_check:
            _print_check(fetch.check_source(db_path, source["id"], manual=True))
        return 0
    if args.action == "list":
        with db.transaction(db_path, write=False) as conn:
            listed = sources.list_sources(conn)
        if not listed:
            print("Aucune source déclarée.")
        for s in listed:
            print(f"n° {s['id']} {s['title']} [{'activée' if s['enabled'] else 'désactivée'}, tous les "
                  f"{s['interval_days']} j] {s['url']}\n    version {s['doc_version'] or '-'}, vérifiée "
                  f"{s['last_checked_at'] or 'jamais'} ({s['last_status_label']}"
                  f"{' : ' + s['last_error'] if s['last_error'] else ''}), prochaine {s['next_due_at'] or '-'}")
        return 0
    try:
        results = ([fetch.check_source(db_path, args.id, manual=True)] if args.id is not None
                   else fetch.check_all(db_path))
    except LookupError:
        print(f"Source introuvable : {args.id}", file=sys.stderr)
        return 1
    if not results:
        print("Aucune source activée.")
    for result in results:
        _print_check(result)
    return 1 if any(r["status"] == "error" for r in results) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m paddock", description="Commandes d'exploitation de Paddock",
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="crée un compte administrateur", allow_abbrev=False)
    admin.add_argument("username", help="identifiant du compte")
    admin.add_argument("--display-name", help="nom affiché")
    admin.add_argument("--password-file", help="fichier contenant le mot de passe (secret Docker par exemple) ; "
                                               "sans lui, saisie au clavier sans écho")
    admin.set_defaults(func=create_admin)
    save = commands.add_parser("backup", help="copie la base dans <données>/backups", allow_abbrev=False)
    save.add_argument("--keep", type=int, default=None,
                      help="sauvegardes gardées (0 : toutes ; défaut : PADDOCK_BACKUP_KEEP, sinon 14)")
    save.add_argument("--suffix", default=None,
                      help="suffixe du nom (maj : sauvegarde d'avant mise à jour, gardée à part, 3 par défaut)")
    save.set_defaults(func=run_backup)
    ref = commands.add_parser("import-ref", help="importe master.mdb dans le référentiel", allow_abbrev=False)
    ref.add_argument("master", help="fichier master.mdb (copié dans <données>/reference)")
    ref.add_argument("--resource-version", help="version des ressources du jeu, si connue")
    ref.set_defaults(func=import_ref)
    doc = commands.add_parser("import-doc", help="importe un texte de référence par sections", allow_abbrev=False)
    doc.add_argument("file", help="fichier texte (UTF-8)")
    doc.add_argument("--title", required=True, help="titre du document")
    doc.add_argument("--version", required=True, help="version ou date du document")
    doc.add_argument("--date", help="date de la version (AAAA-MM-JJ)")
    doc.add_argument("--url", help="adresse du document")
    doc.set_defaults(func=import_doc)
    source = commands.add_parser("doc-source", help="sources des textes de référence (adresses vérifiées "
                                                    "périodiquement)", allow_abbrev=False)
    actions = source.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="déclare une source et la vérifie aussitôt", allow_abbrev=False)
    add.add_argument("--title", required=True, help="titre du document")
    add.add_argument("--url", required=True, help="adresse (lien Google Docs public, ou hôte de PADDOCK_DOC_HOSTS)")
    add.add_argument("--interval-days", type=int, default=None, help="intervalle de vérification (7 par défaut)")
    add.add_argument("--no-check", action="store_true", help="ne pas vérifier tout de suite")
    actions.add_parser("list", help="liste les sources et leur état", allow_abbrev=False)
    check = actions.add_parser("check", help="vérifie maintenant une source ou toutes les sources activées",
                               allow_abbrev=False)
    check.add_argument("--id", type=int, default=None, help="numéro de la source (toutes les activées sinon)")
    source.set_defaults(func=doc_source)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
