#!/usr/bin/env bash
# Mise à jour de Paddock sur le serveur : récupération du code, construction de l'image, sauvegarde, redémarrage et
# contrôle de santé ; retour automatique à la version précédente si la nouvelle ne répond pas.
# Repris de Maze (deploy/update.sh, commit 15efcb8) : voir backend/paddock/core/PROVENANCE.md.
#
# Usage : ./deploy/update.sh [branche]     (branche : argument, sinon PADDOCK_BRANCH, sinon main)
#         FORCE=1 ./deploy/update.sh       (reconstruit même si la version en service est déjà la dernière)
#
# Codes de sortie (lus par deploy/paddock-updater.sh) :
#   0  mise à jour faite, ou version en service déjà à jour
#   1  échec avant le redémarrage (code, construction, sauvegarde…) : la version précédente est toujours en
#      service, et le code (git) est remis à cette version
#   3  la nouvelle version ne répondait pas : retour automatique à la précédente (image paddock:previous, code au
#      commit d'avant, base restaurée depuis la sauvegarde « -maj » si la nouvelle l'avait migrée), de nouveau en
#      service
#   4  échec du retour automatique, ou rien à quoi revenir : intervention nécessaire
#   5  retour automatique interrompu : la nouvelle version avait migré la base et sa restauration a échoué (ou
#      aucune sauvegarde « -maj ») ; Paddock est laissé ARRÊTÉ plutôt que relancé sur une base qu'il ne connaît
#      pas : intervention nécessaire (marche à suivre affichée, docs/fr/installation.md « Mises à jour »)
#
# Variables : HEALTH_TIMEOUT (180 s) délai pour répondre après le démarrage, sans compter les migrations,
# elles-mêmes bornées par MIGRATION_TIMEOUT (1200 s) ; MIN_FREE_MB (1500) ; PADDOCK_GID (1000) ; FORCE.

set -euo pipefail

# Restauration de la sauvegarde « -maj » par le retour arrière, dans un conteneur jetable (Paddock arrêté), avec
# sh seul : elle ne dépend pas de la version de l'image. Base actuelle (et son WAL) gardée en
# « -avant-restauration » dans backups/, jamais supprimée ; seule une archive de backups/ est acceptée.
RESTORE_SH='set -eu
d="${PADDOCK_DATA_DIR:-/data}"
a="$1"
case "$(basename -- "$a")" in paddock-*.db) ;; *) echo "Archive refusée : $a" >&2; exit 2 ;; esac
if [ "$(dirname -- "$a")" != "$d/backups" ] || [ ! -f "$a" ] || [ -L "$a" ]; then
    echo "Archive refusée ou introuvable : $a" >&2; exit 2
fi
keep="$d/backups/paddock-$(date -u +%Y%m%d-%H%M%S)-avant-restauration"
for f in db db-wal db-shm; do
    if [ -e "$d/paddock.$f" ]; then cp -p "$d/paddock.$f" "$keep.$f"; fi
done
cp -p "$a" "$d/paddock.db.restauration"
mv -f "$d/paddock.db.restauration" "$d/paddock.db"
rm -f "$d/paddock.db-wal" "$d/paddock.db-shm"
echo "Base restaurée depuis $a ; état précédent gardé dans $keep.db"
'

# Tout le script est dans main() : bash le lit en entier avant de l'exécuter, ce qui évite tout effet de bord quand
# « git merge » ou « git reset » ci-dessous modifient ce fichier.
main() {
cd "$(dirname "$0")/.."

BRANCH="${1:-${PADDOCK_BRANCH:-main}}"
if ! git check-ref-format --branch "$BRANCH" >/dev/null 2>&1 || [ "${BRANCH#-}" != "$BRANCH" ]; then
    echo "Branche invalide : $BRANCH" >&2
    exit 1
fi
log() { printf '\n[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

app_ok() {
    docker compose exec -T paddock python -c \
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" \
        >/dev/null 2>&1
}

# Temps total accordé à ce script, en secondes depuis son lancement (vide : pas de limite). Lancé par le service
# paddock-updater (INVOCATION_ID, posé par systemd), systemd l'arrête au bout du TimeoutStartSec de l'unité
# INSTALLÉE (30 min dans deploy/systemd, lu avec systemctl). Lancé à la main : aucune limite. UPDATE_BUDGET l'emporte.
service_budget() {
    if [ -n "${UPDATE_BUDGET:-}" ]; then echo "$UPDATE_BUDGET"; return 0; fi
    [ -n "${INVOCATION_ID:-}" ] || return 0
    local span us
    span=$(systemctl show -P TimeoutStartUSec paddock-updater.service 2>/dev/null || true)
    case "$span" in
        infinity) return 0 ;;
        "") echo 1800; return 0 ;;
    esac
    us=$(systemd-analyze timespan "$span" 2>/dev/null | awk '$2 ~ /^[0-9]+$/ {print $2; exit}')
    case "$us" in ''|*[!0-9]*) echo 1800 ;; *) echo $((us / 1000000)) ;; esac
}

# Contrôle de santé : HEALTH_TIMEOUT secondes (180 par défaut) pour répondre. Avec l'argument « migrations »
# (nouvelle version), le temps des migrations ne compte pas : tant que <données>/.migration-en-cours existe (posé
# par core/db.migrate), le délai repart ; la migration est bornée par MIGRATION_TIMEOUT (1200 s) et, sous systemd,
# s'arrête assez tôt pour laisser ROLLBACK_RESERVE secondes (600) au retour arrière. Sans l'argument (version
# précédente relancée), la marque est ignorée. Échec immédiat si le conteneur s'arrête ou redémarre en boucle.
wait_healthy() {
    local follow="${1:-}" timeout="${HEALTH_TIMEOUT:-180}" interval="${HEALTH_INTERVAL:-2}" migrating="" cid state
    local deadline=$((SECONDS + timeout)) migration_end=$((SECONDS + ${MIGRATION_TIMEOUT:-1200})) limit=""
    if [ -n "$budget" ]; then
        limit=$((budget - ${ROLLBACK_RESERVE:-600}))
        [ "$limit" -ge "$migration_end" ] || migration_end=$limit
    fi
    while :; do
        app_ok && return 0
        cid=$(docker compose ps -a -q paddock 2>/dev/null | head -n1)
        state=$(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$cid" 2>/dev/null || true)
        case "$state" in
            restarting*|exited*|dead*|*" "[1-9]*)
                echo "Le conteneur s'arrête ou redémarre en boucle (état : $state) : échec sans attendre." >&2
                return 1 ;;
        esac
        if [ "$follow" = migrations ] && docker compose exec -T paddock sh -c \
                'test -e "${PADDOCK_DATA_DIR:-/data}/.migration-en-cours"' >/dev/null 2>&1; then
            if [ "$SECONDS" -ge "$migration_end" ]; then
                if [ -n "$limit" ] && [ "$migration_end" = "$limit" ]; then
                    echo "Migration de la base toujours en cours après $SECONDS s de mise à jour : le reste des" \
                         "$budget s accordés par systemd (TimeoutStartSec) est gardé pour le retour arrière :" \
                         "échec." >&2
                else
                    echo "Migration de la base toujours en cours après ${MIGRATION_TIMEOUT:-1200} s : échec." >&2
                fi
                return 1
            fi
            if [ -z "$migrating" ]; then
                echo "Migration de la base en cours : attente de sa fin" \
                     "(le délai de santé ne court pas pendant ce temps)."
                migrating=1
            fi
            deadline=$((SECONDS + timeout))
        elif [ "$SECONDS" -ge "$deadline" ]; then
            echo "Paddock ne répond pas après $timeout s." >&2
            return 1
        fi
        sleep "$interval"
    done
}

# Version de la base (PRAGMA user_version), lue dans le conteneur en service (exec) ou dans un conteneur jetable de
# l'image courante, application arrêtée (run).
SCHEMA_PY="import os, sqlite3; \
path = os.path.join(os.environ.get('PADDOCK_DATA_DIR', '/data'), 'paddock.db'); \
print(sqlite3.connect(path).execute('PRAGMA user_version').fetchone()[0])"

# Commit complet désigné par une version (hash abrégé de PADDOCK_VERSION) ; vide si inconnu (« dev », « 0.1.0 »…).
commit_of() {
    case "$1" in ''|*[!0-9a-f]*) return 0 ;; esac
    git rev-parse -q --verify "$1^{commit}" 2>/dev/null || true
}

# Code remis à la version en service (échec avant le redémarrage, ou retour arrière).
restore_code() {
    [ -n "$rollback_to" ] || return 0
    [ "$(git rev-parse HEAD)" = "$rollback_to" ] && return 0
    if git reset -q --keep "$rollback_to"; then
        echo "Code remis au commit $(git rev-parse --short HEAD) (version en service)."
    else
        echo "Impossible de remettre le code au commit $rollback_to (modifications locales ?) : git status" >&2
    fi
}

# Une seule mise à jour à la fois (bouton de l'administration et ./deploy/update.sh lancés ensemble se marcheraient
# dessus). Verrou dans .git (toujours présent, jamais remplacé par git).
lock="$(git rev-parse --git-dir)/paddock-update.lock"
exec 8>>"$lock"
if ! flock -n 8; then
    echo "Une autre mise à jour est déjà en cours (verrou $lock) : rien n'est fait." >&2
    exit 1
fi

budget=$(service_budget)

if [ ! -f docker-compose.yml ]; then
    echo "docker-compose.yml absent : le copier depuis docker-compose.example.yml (docs/fr/installation.md)." >&2
    exit 1
fi
# Le docker-compose.yml de l'hôte est une copie locale de l'exemple, que git ne met pas à jour : sans les montages,
# l'administration dit « service non installé ».
for line in "./control:/control" "./status:/status:ro" "PADDOCK_CONTROL_DIR: /control" "PADDOCK_STATUS_DIR: /status"; do
    if ! grep -qF -- "$line" docker-compose.yml; then
        echo "Attention : docker-compose.yml ne contient pas « $line » : la mise à jour depuis l'interface reste" \
             "indisponible. Reprendre les lignes de docker-compose.example.yml (docs/fr/installation.md)." >&2
    fi
done

# Espace disque : une construction complète demande environ 1 Go (image + cache), plus la sauvegarde.
MIN_FREE_MB=${MIN_FREE_MB:-1500}
docker_root=$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
for dir in . "$docker_root"; do
    [ -d "$dir" ] || continue
    free_mb=$(df -Pm "$dir" | awk 'NR==2 {print $4}')
    if [ "${free_mb:-0}" -lt "$MIN_FREE_MB" ]; then
        echo "Espace disque insuffisant sur $(df -P "$dir" | awk 'NR==2 {print $6}') : ${free_mb} Mo libres," \
             "${MIN_FREE_MB} Mo nécessaires." >&2
        echo "Libérer de la place (docker builder prune -af, docker image prune -f) ou agrandir le disque," \
             "puis relancer." >&2
        exit 1
    fi
done

# Unités systemd installées différentes de celles du dépôt (rendues pour ce dossier) : le signaler.
if [ -x deploy/install-updater.sh ]; then
    deploy/install-updater.sh --check >/dev/null 2>&1 && units=0 || units=$?
    if [ "$units" = 1 ]; then
        echo "Attention : unités paddock-updater installées différentes de celles du dépôt. Réinstaller :" \
             "cd $PWD && ./deploy/install-updater.sh" >&2
    fi
fi

# Version en service (PADDOCK_VERSION du conteneur) : c'est elle, et non le code local, qui décide si Paddock est
# à jour (une sauvegarde refusée ou une construction ratée laissent l'ancienne version en service).
running=""
was_running=0
if app_ok; then
    was_running=1
    running=$(docker compose exec -T paddock printenv PADDOCK_VERSION 2>/dev/null | tr -d '\r\n' || true)
fi
service_commit=$(commit_of "$running")
before=$(git rev-parse HEAD)
# Commit auquel remettre le code en cas d'échec : celui de la version en service s'il précède le code local (mise à
# jour précédente arrêtée après le git merge), sinon le code local.
rollback_to="$before"
if [ -n "$service_commit" ] && git merge-base --is-ancestor "$service_commit" "$before" 2>/dev/null; then
    rollback_to="$service_commit"
fi

# Toute erreur avant le redémarrage : la version précédente reste en service, le code y est remis.
phase=prepare
trap on_prepare_exit EXIT

log "Récupération du code (branche $BRANCH)"
git fetch --prune origin
# Garde-fou, avant tout changement de branche : la branche suivie doit exister à l'origine et contenir le code
# installé. Sinon la « mise à jour » ferait reculer Paddock (ou construirait une branche sans rapport), et le dépôt
# resterait sur cette branche après l'échec.
if ! git rev-parse -q --verify "refs/remotes/origin/$BRANCH^{commit}" >/dev/null; then
    echo "La branche $BRANCH n'existe pas à l'origine : mise à jour refusée. Branche suivie : PADDOCK_BRANCH" \
         "(docs/fr/installation.md, Mises à jour)." >&2
    exit 1
fi
if ! git merge-base --is-ancestor "$before" "origin/$BRANCH"; then
    echo "La branche $BRANCH ne contient pas la version installée ($(git rev-parse --short "$before")) : mise à" \
         "jour refusée, rien n'a été changé. Branche suivie : PADDOCK_BRANCH (docs/fr/installation.md, Mises à" \
         "jour)." >&2
    exit 1
fi
git checkout -q "$BRANCH"
git merge --ff-only "origin/$BRANCH"
after=$(git rev-parse HEAD)

if [ "${FORCE:-0}" != "1" ] && [ -n "$service_commit" ] && [ "$service_commit" = "$after" ]; then
    echo "Déjà à jour ($(git rev-parse --short HEAD)) et en service. FORCE=1 pour reconstruire quand même."
    exit 0
fi
if [ -n "$running" ] && [ "$service_commit" != "$after" ] && [ "$before" = "$after" ]; then
    echo "Le code est à jour ($(git rev-parse --short HEAD)) mais la version en service est $running : reconstruction."
fi
[ "$before" != "$after" ] && git --no-pager log --oneline "$before..$after"

# Image en service, gardée sous l'étiquette paddock:previous pour le retour arrière.
previous=""
container=$(docker compose ps -q paddock 2>/dev/null | head -n1 || true)
if [ "$was_running" = 1 ] && [ -n "$container" ]; then
    previous=$(docker inspect -f '{{.Image}}' "$container" 2>/dev/null || true)
    [ -z "$previous" ] || docker image tag "$previous" paddock:previous
fi

log "Construction de l'image"
# Version affichée dans l'administration (argument de construction PADDOCK_VERSION du compose).
PADDOCK_VERSION=$(git rev-parse --short HEAD)
export PADDOCK_VERSION
docker compose build --pull

# Dossier partagé avec le service paddock-updater (doit exister avant le démarrage, sinon Docker le crée en root et
# ni le conteneur ni le service ne peuvent y écrire). Groupe : celui de l'utilisateur du conteneur (gid 1000 du
# Dockerfile, PADDOCK_GID s'il diffère) : sinon le conteneur ne peut pas y déposer sa demande (503).
gid="${PADDOCK_GID:-1000}"
if [ ! -d control ]; then
    if ! install -d -m 2775 -g "$gid" control 2>/dev/null; then
        install -d -m 2775 control
        echo "Attention : control/ créé sans le groupe $gid du conteneur." >&2
        echo "La mise à jour depuis l'interface restera indisponible jusqu'à : sudo chgrp $gid $PWD/control" >&2
    fi
elif [ "$(stat -c %g control)" != "$gid" ]; then
    echo "Attention : control/ a le groupe $(stat -c %g control) et non le groupe $gid du conteneur :" >&2
    echo "la mise à jour depuis l'interface peut échouer (503). Correction : sudo chgrp $gid $PWD/control" >&2
fi
# État du service paddock-updater, écrit par l'hôte seul et monté en lecture seule dans le conteneur. Normalement
# créé par git (dossier suivi) ; recréé ici s'il a disparu (sinon Docker le créerait en root).
[ -d status ] || install -d -m 755 status
if [ ! -w status ]; then
    echo "Attention : status/ n'est pas modifiable par $(id -un) : le service paddock-updater ne pourra pas" \
         "publier son état." >&2
    echo "Correction : sudo chown $(id -un): $PWD/status" >&2
fi

archive=""
schema_before=""
if [ "$was_running" = 1 ]; then
    log "Sauvegarde avant mise à jour"
    schema_before=$(docker compose exec -T paddock python -c "$SCHEMA_PY" 2>/dev/null | tr -d '\r' || true)
    # Sauvegarde « -maj », qui tourne à part des sauvegardes quotidiennes, si le Paddock en service connaît --suffix ;
    # sinon (version antérieure encore en service), sauvegarde ordinaire.
    backup_help=$(docker compose exec -T paddock python -m paddock backup --help 2>/dev/null || true)
    case "$backup_help" in
        *--suffix*) suffix=(--suffix maj) ;;
        *) suffix=() ;;
    esac
    archive=$(docker compose exec -T paddock python -m paddock backup "${suffix[@]}" | tr -d '\r' | tail -n1)
    echo "$archive"
    case "$archive" in /*/backups/paddock-*.db) ;; *) archive="" ;; esac
else
    log "Conteneur absent ou arrêté : pas de sauvegarde préalable"
fi

log "Redémarrage"
phase=switch
if docker compose up -d --remove-orphans; then
    log "Contrôle de santé"
    if wait_healthy migrations; then
        echo "Paddock est opérationnel (version $(git rev-parse --short HEAD))."
        # Ménage : anciennes images sans étiquette, cache de construction inutilisé depuis 24 h. paddock:previous
        # (version d'avant) est gardée pour un retour arrière manuel.
        docker image prune -f >/dev/null || true
        docker builder prune -f --filter until=24h >/dev/null || true
        exit 0
    fi
    echo "La nouvelle version ne répond pas. Derniers journaux :" >&2
else
    echo "Le démarrage de la nouvelle version a échoué. Derniers journaux :" >&2
fi
docker compose logs --tail 50 paddock >&2 || true
rollback
}

# Toute erreur avant le redémarrage : la version précédente reste en service, le code y est remis.
on_prepare_exit() {
    local code=$?
    trap - EXIT
    if [ "$code" -ne 0 ] && [ "$phase" = prepare ]; then
        restore_code
        echo "Échec avant le redémarrage : la version en service (${running:-aucune}) est inchangée." >&2
        exit 1
    fi
    exit "$code"
}

# Retour automatique à la version d'avant : image paddock:previous, code au commit d'avant, et base restaurée depuis
# la sauvegarde « -maj » faite juste avant le redémarrage si la nouvelle version l'a migrée (l'ancien code ne connaît
# pas le nouveau schéma). La base migrée est gardée en « -avant-restauration » : rien de ce qui a été écrit
# entre-temps n'est perdu. La copie restaurée est exacte (comptes, sessions et jetons de la sauvegarde, faite quelques
# minutes avant).
rollback() {
    set +e
    phase=rollback
    if [ -z "$previous" ]; then
        echo "Aucune version précédente en service avant la mise à jour : pas de retour automatique possible." >&2
        echo "Retour manuel : git checkout $rollback_to && docker compose up -d --build" >&2
        exit 4
    fi
    log "Retour automatique à la version précédente (${running:-inconnue})"
    docker compose stop paddock
    restore_code
    docker image tag paddock:previous paddock:latest
    local db_problem="" schema_now
    schema_now=$(docker compose run --rm --no-deps -T --name "paddock-retour-$$" paddock python -c "$SCHEMA_PY" \
                 2>/dev/null | tr -d '\r' | tail -n1)
    case "$schema_now" in *[!0-9]*) schema_now="" ;; esac
    if [ -n "$schema_before" ] && [ -z "$schema_now" ]; then
        echo "Version de la base illisible après la mise à jour (avant : schéma $schema_before) :" \
             "peut-être migrée par la nouvelle version." >&2
        left_stopped
    elif [ -z "$schema_before" ] || [ -z "$schema_now" ]; then
        echo "Version de la base inconnue (avant : ${schema_before:-?}, maintenant : ${schema_now:-?}) :" \
             "base laissée telle quelle." >&2
        db_problem=1
    elif [ "$schema_now" != "$schema_before" ]; then
        if [ -n "$archive" ]; then
            log "Base migrée par la nouvelle version (schéma $schema_before > $schema_now) : restauration de $archive"
            if ! docker compose run --rm --no-deps -T --name "paddock-retour-$$" --entrypoint sh paddock \
                    -c "$RESTORE_SH" restore "$archive"; then
                echo "Échec de la restauration de $archive : la base est restée au schéma $schema_now." >&2
                left_stopped
            fi
        else
            echo "Base migrée par la nouvelle version (schéma $schema_before > $schema_now) et aucune sauvegarde" \
                 "d'avant mise à jour." >&2
            left_stopped
        fi
    else
        echo "Base non migrée (schéma $schema_now) : gardée telle quelle."
    fi
    docker compose up -d --no-build --force-recreate --remove-orphans
    if wait_healthy; then
        echo "Version précédente (${running:-inconnue}) de nouveau en service."
        if [ -n "$db_problem" ]; then
            echo "Base à vérifier : voir les messages ci-dessus." \
                 "Sauvegarde d'avant mise à jour : ${archive:-aucune}." >&2
            exit 4
        fi
        exit 3
    fi
    echo "La version précédente ne répond pas non plus. Derniers journaux :" >&2
    docker compose logs --tail 50 paddock >&2
    echo "Intervention nécessaire. Sauvegarde d'avant mise à jour : ${archive:-aucune}." >&2
    exit 4
}

# Base migrée par la nouvelle version (ou dont la version est devenue illisible) et non remise en l'état : l'ancien
# code ne doit pas tourner dessus. Paddock reste arrêté (aucune interface) : l'état est dans la sortie, donc dans
# status/update.log, et paddock-updater.sh le reporte dans status/ et dans son journal (journalctl -u paddock-updater).
left_stopped() {
    local source="${archive:-/data/backups/SAUVEGARDE_D_AVANT_LA_MISE_A_JOUR.db}" new_short
    local run="docker compose run --rm --no-deps -T --entrypoint sh paddock -c"
    new_short=$(git rev-parse --short "$after" 2>/dev/null || echo "$after")
    cat >&2 <<EOF

ÉCHEC, INTERVENTION REQUISE : Paddock est laissé ARRÊTÉ.
La base est au schéma ${schema_now:-illisible (avant la mise à jour : $schema_before)} (nouvelle version $new_short),
que l'ancien code (${running:-inconnu}) ne connaît pas, et elle n'a pas pu être remise en l'état d'avant.
Code et image sont déjà revenus à la version précédente (paddock:latest = paddock:previous). Au choix, dans $PWD :
  1. Revenir à la version précédente : corriger d'abord la cause de l'échec (message ci-dessus ; par exemple
     libérer de la place), garder une copie de la base actuelle, restaurer la sauvegarde d'avant mise à jour et
     redémarrer :
       $run 'cp -p /data/paddock.db /data/backups/paddock-base-migree.db'
       $run 'cp -p $source /data/paddock.db && rm -f /data/paddock.db-wal /data/paddock.db-shm'
       docker compose up -d --no-build
     (sauvegardes disponibles : docker compose run --rm --no-deps -T --entrypoint ls paddock -l /data/backups)
  2. Ou relancer la nouvelle version, sur la base migrée (après avoir compris l'échec, journaux ci-dessus) :
       git reset --keep $after && PADDOCK_VERSION=$new_short docker compose up -d --build
EOF
    exit 5
}

main "$@"
