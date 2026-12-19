#!/bin/sh
set -eu

mkdir -p /fuseki/databases
if [ -z "$(find /fuseki/databases -mindepth 1 -maxdepth 1 -print -quit)" ]; then
    echo "Seeding the empty Fuseki volume from the image dataset."
    cp -a /fuseki/seed-database/. /fuseki/databases/
fi
chown -R fuseki:fuseki /fuseki/databases

# Fuseki otherwise defaults its writable base directory to /run, which is owned
# by root in this image.  The application directory belongs to the fuseki user.
export FUSEKI_BASE=/fuseki
exec su -s /bin/sh fuseki -c 'exec /fuseki/fuseki-server --conf=/fuseki/config.ttl'
