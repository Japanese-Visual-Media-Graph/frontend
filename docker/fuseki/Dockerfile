FROM eclipse-temurin:21-jre

ARG JENA_VERSION=6.1.0
ENV FUSEKI_HOME=/fuseki

RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && curl --fail --location --silent --show-error --remote-name "https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-${JENA_VERSION}.tar.gz" \
    && curl --fail --location --silent --show-error --remote-name "https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-${JENA_VERSION}.tar.gz.sha512" \
    && sha512sum --check "apache-jena-fuseki-${JENA_VERSION}.tar.gz.sha512" \
    && mkdir --parents /fuseki \
    && tar --extract --gzip --file "apache-jena-fuseki-${JENA_VERSION}.tar.gz" --strip-components=1 --directory /fuseki \
    && rm "apache-jena-fuseki-${JENA_VERSION}.tar.gz" "apache-jena-fuseki-${JENA_VERSION}.tar.gz.sha512" \
    && groupadd --system fuseki \
    && useradd --system --gid fuseki --home-dir /fuseki fuseki \
    && mkdir --parents /fuseki/databases \
    && chown --recursive fuseki:fuseki /fuseki

COPY config/fuseki/jvmg.container.ttl /fuseki/config.ttl
COPY docker/fuseki/entrypoint.sh /usr/local/bin/fuseki-entrypoint
COPY docker/fuseki/preload.sh /usr/local/bin/fuseki-preload
COPY data/jvmg_dataset /seed-input
RUN set -eu; \
       chmod 755 /usr/local/bin/fuseki-entrypoint /usr/local/bin/fuseki-preload; \
       /fuseki/fuseki-server --conf=/fuseki/config.ttl >/tmp/fuseki.log 2>&1 & fuseki_pid=$!; \
       until curl --fail --silent "http://127.0.0.1:3030/jvmg/sparql?query=ASK%20%7B%7D" >/dev/null; do sleep 2; done; \
       /usr/local/bin/fuseki-preload; \
       kill "$fuseki_pid"; wait "$fuseki_pid" || true; \
       cp --archive /fuseki/databases /fuseki/seed-database; \
       rm --recursive --force /seed-input /fuseki/databases/*; \
       chown --recursive fuseki:fuseki /fuseki

EXPOSE 3030
VOLUME ["/fuseki/databases"]
ENTRYPOINT ["/usr/local/bin/fuseki-entrypoint"]
