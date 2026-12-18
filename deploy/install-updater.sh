#!/usr/bin/env bash
# Installation (une seule fois) du service paddock-updater sur l'hôte : mise à jour depuis l'administration.
#
# Usage, dans le dossier du dépôt, avec le compte qui en est propriétaire (membre du groupe docker ; sudo demandé
# pour copier les unités dans /etc/systemd/system et les activer) :
#   ./deploy/install-updater.sh            prépare control/ et status/, vérifie docker-compose.yml, installe et
#                                          active les unités, lance une première vérification
#   ./deploy/install-updater.sh --check    compare les unités installées à celles du dépôt (rendues pour ce
#                                          dossier) : 0 identiques, 1 différentes, 2 non installées
#
# Les unités du dépôt (deploy/systemd) sont des exemples génériques : le chemin /opt/paddock y est remplacé par le
# dossier du dépôt, User et Group par son propriétaire. Variables : PADDOCK_GID (1000, groupe de l'utilisateur du
# conteneur), SYSTEMD_DIR (/etc/systemd/system).

set -euo pipefail

UNITS=(paddock-updater.path paddock-updater.service paddock-updater.timer)
# Lignes que docker-compose.yml (copie locale de l'exemple, que git ne met pas à jour) doit contenir.
COMPOSE_LINES=("PADDOCK_CONTROL_DIR: /control" "PADDOCK_STATUS_DIR: /status" "- ./control:/control"
               "- ./status:/status:ro")

main() {
    repo="$(cd "$(dirname "$0")/.." && pwd)"
    cd "$repo"
    units_dir="${SYSTEMD_DIR:-/etc/systemd/system}"
    owner="$(stat -c %U .)"
    group="$(stat -c %G .)"
    case "$repo" in
        *[\#\&\\]*|*$'\n'*)
            echo "Chemin du dépôt non pris en charge (caractère # & \\ ou retour à la ligne) : $repo" >&2
            exit 1 ;;
    esac
    if [ "${1:-}" = --check ]; then
        check
        return
    fi
    install_all
}

# Unité du dépôt rendue pour ce dossier et ce propriétaire.
render() {
    sed -e "s#/opt/paddock#$repo#g" -e "s#^User=.*#User=$owner#" -e "s#^Group=.*#Group=$group#" \
        "deploy/systemd/$1"
}

check() {
    local unit present=0 differ=0
    for unit in "${UNITS[@]}"; do
        if [ -f "$units_dir/$unit" ]; then
            present=1
            render "$unit" | cmp -s - "$units_dir/$unit" || differ=1
        else
            differ=1
        fi
    done
    if [ "$present" = 0 ]; then
        echo "Service paddock-updater non installé (docs/fr/installation.md, Mises à jour)." >&2
        exit 2
    fi
    if [ "$differ" = 1 ]; then
        echo "Unités paddock-updater installées différentes de celles du dépôt :" \
             "relancer ./deploy/install-updater.sh" >&2
        exit 1
    fi
    echo "Unités paddock-updater à jour."
}

install_all() {
    local me line missing=() gid="${PADDOCK_GID:-1000}"
    me="$(id -un)"
    if [ "$me" != "$owner" ]; then
        echo "Lancer ce script avec le compte propriétaire du dépôt ($owner), pas $me : le service tournera sous ce" \
             "compte." >&2
        exit 1
    fi
    if [ ! -f docker-compose.yml ]; then
        echo "docker-compose.yml absent : le copier depuis docker-compose.example.yml (docs/fr/installation.md)." >&2
        exit 1
    fi

    # Dossiers à créer avant le démarrage du conteneur (sinon Docker les crée en root).
    if [ ! -d control ]; then
        install -d -m 2775 -g "$gid" control 2>/dev/null || { install -d -m 2775 control; sudo chgrp "$gid" control; }
    elif [ "$(stat -c %U control)" != "$owner" ] || [ "$(stat -c %g control)" != "$gid" ]; then
        # Dossier créé par Docker (root) au premier démarrage, ou avec un autre groupe : remis en état.
        sudo chown "$owner:$gid" control
        sudo chmod 2775 control
    fi
    [ -d status ] || install -d -m 755 status
    if [ -L control ] || [ -L status ]; then
        echo "control/ ou status/ est un lien symbolique : refusé." >&2
        exit 1
    fi

    for line in "${COMPOSE_LINES[@]}"; do
        grep -qF -- "$line" docker-compose.yml || missing+=("$line")
    done
    if [ "${#missing[@]}" -gt 0 ]; then
        {
            echo "docker-compose.yml ne contient pas les lignes de la mise à jour depuis l'interface :"
            printf '  %s\n' "${missing[@]}"
            echo "Les reprendre de docker-compose.example.yml (service paddock : environment et volumes), puis relancer"
            echo "ce script. Rien n'a été installé (control/ et status/ sont prêts)."
        } >&2
        exit 1
    fi

    # tmp reste globale : le piège de sortie la lit après la fin de la fonction.
    tmp="$(mktemp -d)"
    trap 'rm -rf -- "$tmp"' EXIT
    for unit in "${UNITS[@]}"; do
        render "$unit" > "$tmp/$unit"
    done
    sudo install -m 644 "${UNITS[@]/#/$tmp/}" "$units_dir/"
    sudo systemctl daemon-reload
    sudo systemctl enable --now paddock-updater.path paddock-updater.timer
    # Première vérification : publie l'état dans status/ (l'interface affiche alors le service comme installé).
    sudo systemctl start paddock-updater.service
    echo "Service paddock-updater installé pour $repo (compte $owner)."
    cat status/state status/info 2>/dev/null || true
    echo
    echo "Dernière étape, si le conteneur tournait avant d'ajouter les montages à docker-compose.yml :"
    echo "  docker compose up -d"
}

main "$@"
