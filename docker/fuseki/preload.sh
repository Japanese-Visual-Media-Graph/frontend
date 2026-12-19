#!/bin/sh
set -eu

endpoint="http://127.0.0.1:3030/jvmg/data"

delete_graph() {
    graph_uri="$1"
    status=$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
        --request DELETE "${endpoint}?graph=${graph_uri}")

    case "$status" in
        200|204|404) ;;
        *)
            echo "Could not clear ${graph_uri}: HTTP ${status}" >&2
            return 1
            ;;
    esac
}

load_graph() {
    graph_uri="$1"
    directory="$2"

    delete_graph "$graph_uri"
    find "$directory" -type f -name '*.ttl' -print | LC_ALL=C sort | while IFS= read -r turtle_file; do
        echo "Loading ${turtle_file} into ${graph_uri}"
        curl --fail --silent --show-error --request POST \
            --header "Content-Type: text/turtle" \
            --data-binary "@${turtle_file}" \
            "${endpoint}?graph=${graph_uri}"
    done
}

load_file() {
    graph_uri="$1"
    turtle_file="$2"

    echo "Loading ${turtle_file} into ${graph_uri}"
    curl --fail --silent --show-error --request POST \
        --header "Content-Type: text/turtle" \
        --data-binary "@${turtle_file}" \
        "${endpoint}?graph=${graph_uri}"
}

load_graph "http://mediagraph.link/graph/acdb" /seed-input/acdb
load_graph "http://mediagraph.link/graph/aclick" /seed-input/aclick
load_graph "http://mediagraph.link/graph/anidb" /seed-input/anidb
load_graph "http://mediagraph.link/graph/cluster" /seed-input/cluster
load_graph "http://mediagraph.link/graph/externalonts" /seed-input/external_onts
load_graph "http://mediagraph.link/graph/gps" /seed-input/gps
load_graph "http://mediagraph.link/graph/jvmg" /seed-input/jvmg
load_graph "http://mediagraph.link/graph/madb" /seed-input/madb
load_graph "http://mediagraph.link/graph/nuaimdblinks" /seed-input/niigata
load_graph "http://mediagraph.link/graph/tvtropes" /seed-input/tvtropes
delete_graph "http://mediagraph.link/graph/vndb"
load_file "http://mediagraph.link/graph/vndb" /seed-input/vndb/final_vndb.ttl
delete_graph "http://mediagraph.link/graph/vndb_nsfw"
load_file "http://mediagraph.link/graph/vndb_nsfw" /seed-input/vndb/final_vndb_nsfw.ttl
