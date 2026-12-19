# Docker deployment

Docker Compose runs three roles: the public Django/Gunicorn frontend, a private
Fuseki service, and an on-demand named-graph loader. The Fuseki image contains
the complete JVMG Turtle dataset, preloaded into its TDB2 database and Jena
Text/Lucene index. Its persistent `fuseki-data` volume is seeded from that
database only when it is empty.

## First start

Create a deployment environment file and a Django secret key file:

```sh
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())" > secret_key.txt
```

Set `DJANGO_ALLOWED_HOSTS` in `.env` to the host names used by your proxy. Build
and start the frontend and private Fuseki service:

```sh
docker compose up --build -d
```

The first full image build is intentionally large and slow: it imports every
remaining `data/jvmg_dataset/**/*.ttl` file into the named graph specified by
its original update script. The resulting image is expected to be multiple
gigabytes. Once published to your own registry, ordinary users only pull and
run it; they do not import RDF data themselves.

The frontend is published on `JVMG_PORT` (8000 by default). Fuseki is published
on port 3030 so administrators can query it directly. Restrict that port with
the host firewall when it must not be public. Put the existing TLS reverse
proxy in front of the frontend port when TLS is required.

The frontend enables Django's static-file handler so the image is usable by
itself. A reverse proxy may serve `/static/` directly instead for larger
deployments.

## Portable preloaded image archive

The deployment archive contains both explicitly named images: the preloaded
Fuseki database and the Django frontend. Create and load it with:

```sh
docker save -o images/jvmg-stack-preloaded.tar \
  jvmg-fuseki:6.1.0-preloaded jvmg-frontend:latest
docker load -i images/jvmg-stack-preloaded.tar
```

After loading the archive, `docker compose up -d` uses those images. Compose
still requires the repository's `compose.yaml`, `.env`, and secret-key file.
Do not pass `--build` unless source files or bundled RDF data have changed.

Alternatively, run `./load_and_start.sh /path/to/jvmg-stack-preloaded.tar`.
The archive path is required; relative paths are resolved from the current
working directory. Distribute the script alongside `compose.yaml`, `.env.example`, and the
`images/jvmg-stack-preloaded.tar` archive. Only Docker with Compose is required
on the destination machine. The script creates a missing `.env` with localhost
defaults and generates a missing Django secret key using the loaded image.
It preserves existing configuration, keys, and database volumes, starts without
building or pulling images, and waits up to 15 minutes for readiness. It prints
the published ports and a command for replacing a named graph with new data.
The generated key file is readable by the unprivileged container user; protect
the deployment directory from access by other users.

## Load a named graph

The loader replaces exactly one named graph and accepts Turtle (`*.ttl`) files
from a directory mounted at `/imports`. It validates every input file before it
deletes the current graph.

The loader uses `jvmg-frontend:latest`, which includes `deployment/load_data.py`.
After changing the loader or its Dockerfile, rebuild with
`docker compose build frontend` before running it. Previously exported archives
retain their original image versions until you export the updated images again.

```sh
docker compose run --rm \
  -e GRAPH_URI=http://mediagraph.link/graph/aclick \
  -v "$PWD/aclick-data:/imports:ro" \
  load-data
```

Run the command once per graph URI when intentionally replacing bundled data.
The loader communicates only over the
internal Compose network. Because it uses Fuseki's Graph Store endpoint, the
configured Jena Text/Lucene index is updated automatically.

Importing multiple files is not a single transaction: if a network failure
occurs after the old graph is deleted, rerun the same command to restore it.
Keep source Turtle files and regular backups of `fuseki-data`.

## Operations

```sh
docker compose logs -f frontend fuseki
docker compose down
```

`docker compose down` preserves the named volume. Do not run
`docker compose down --volumes` unless you intentionally want to remove all
loaded RDF data and the search index.
