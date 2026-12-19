# Fuseki deployment

The repository's Fuseki data-service descriptor is
[`config/fuseki/jvmg.ttl`](../../config/fuseki/jvmg.ttl). It configures the
`/jvmg` dataset, TDB2 storage, and Fuseki's Jena Text/Lucene index for
`rdfs:label` values. The Django search feature uses this index through
SPARQL `text:query`; it does not require Elasticsearch.

## Install the descriptor

For Fuseki Full, copy or symlink the descriptor to
`$FUSEKI_BASE/configuration/jvmg.ttl`, then restart Fuseki. For Fuseki Main,
pass the descriptor explicitly with `--conf`. Do not edit the repository copy
for host-specific paths: deploy a reviewed local copy with the following paths
set for that server:

- `tdb2:location` for the TDB2 database;
- `text:directory` for the Lucene index.

Both directories must be writable by the Fuseki service user and retained
together during backups and restores.

## Endpoint boundary

The descriptor exposes these endpoints:

- `/jvmg/sparql` for read-only SPARQL queries used by Django;
- `/jvmg/update` for SPARQL Update;
- `/jvmg/data` for the writable Graph Store Protocol.

The frontend only sends read-only requests to `/jvmg/sparql`. Keep the update
and data endpoints reachable only from trusted internal hosts, as in the
current deployment. If that network boundary becomes shared or untrusted, add
a Fuseki service account and endpoint ACLs before exposing the service more
broadly. Do not put credentials in this repository.
