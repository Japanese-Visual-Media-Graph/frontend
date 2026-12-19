#!/bin/sh
# Load the portable JVMG images and start their Compose services.
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
    echo "Usage: $0 path/to/jvmg-stack-preloaded.tar" >&2
    exit 2
fi

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# Resolve a supplied relative archive path before changing directory.
archive=$1
case "$archive" in
    /*) ;;
    *) archive="$PWD/$archive" ;;
esac
cd "$script_dir"

command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }
docker compose version >/dev/null
docker info >/dev/null
test -f "$archive" || { echo "Archive not found: $archive" >&2; exit 1; }

if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env with localhost defaults. Set public host names and WEB_BASE there for remote access."
fi

# Let Compose interpret .env; do not execute it as a shell script.
compose_environment=$(docker compose -f compose.yaml config --environment)
secret_source=$(printf '%s\n' "$compose_environment" | sed -n 's/^DJANGO_SECRET_KEY_SOURCE=//p')
secret_source=${secret_source:-./secret_key.txt}
frontend_port=$(printf '%s\n' "$compose_environment" | sed -n 's/^JVMG_PORT=//p')
frontend_port=${frontend_port:-8000}
web_base=$(printf '%s\n' "$compose_environment" | sed -n 's/^WEB_BASE=//p')
web_base=${web_base:-http://127.0.0.1:8000/}

echo "Loading Docker images from $archive ..."
docker load -i "$archive"

if [ ! -e "$secret_source" ]; then
    secret_temp=$(mktemp "${secret_source}.XXXXXX")
    trap 'rm -f -- "$secret_temp"' EXIT HUP INT TERM
    docker run --rm --entrypoint python jvmg-frontend:latest \
        -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())' > "$secret_temp"
    test -s "$secret_temp"
    # Compose mounts file secrets; the container's unprivileged user must read it.
    chmod 644 "$secret_temp"
    mv -- "$secret_temp" "$secret_source"
    trap - EXIT HUP INT TERM
    echo "Created Django secret key: $secret_source"
fi
test -s "$secret_source" || { echo "Django secret key file is empty: $secret_source" >&2; exit 1; }

echo "Starting services; seeding a new Fuseki volume can take several minutes ..."
docker compose -f compose.yaml up -d --no-build --pull never --wait --wait-timeout 900 frontend fuseki

cat <<EOF

JVMG is ready.
Frontend: $web_base (host port $frontend_port -> container port 8000)
Fuseki:   http://127.0.0.1:3030/jvmg/sparql (host port 3030 -> container port 3030)
Both ports are published on all host interfaces. Use your server address for remote access.
Configure DJANGO_ALLOWED_HOSTS and WEB_BASE in .env for that address.

Load new Turtle data from an absolute directory path:
  cd "$script_dir"
  docker compose run --rm --no-deps -e GRAPH_URI=http://mediagraph.link/graph/gps -v /absolute/path/to/ttl-files:/imports:ro load-data

This REPLACES the selected named graph after validating all *.ttl files in that directory.
The text index is updated automatically. Other graphs are preserved.
An existing Fuseki volume is preserved when starting; loading a new image does not replace its data.

Logs: docker compose logs -f frontend fuseki
Stop: docker compose down
EOF
