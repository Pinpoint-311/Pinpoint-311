# The town database: PostgreSQL 15 with PostGIS, built here rather than taken
# from a third-party PostGIS image.
#
# Why: every town ran ghcr.io/baosystems/postgis:15-3.3 -- PostgreSQL 15.4 on
# Debian 11, published in 2023 -- with glibc and FreeType bugs on CISA's
# exploited-in-the-wild list inside it (scripts/vuln-scan.sh). No third-party
# PostGIS image with an ARM build was current: the newest were 15.13 and 15.14,
# a year or more old. The official postgres image IS rebuilt as each minor
# release and Debian fix lands, on both architectures, and PostGIS comes from
# the PostgreSQL project's own apt repository, which that image already trusts.
#
# Same major version (15) and the same data directory layout as before, so a
# town moves to this image with a restart: no dump, no pg_upgrade. Afterwards
# `ALTER EXTENSION postgis UPDATE;` takes PostGIS 3.3 to 3.5.
ARG PG_MAJOR=15
FROM postgres:${PG_MAJOR}-bookworm

ARG POSTGIS_MAJOR=3
RUN set -eux; \
    apt-get update; \
    apt-get upgrade -y --no-install-recommends; \
    apt-get install -y --no-install-recommends \
        "postgresql-${PG_MAJOR}-postgis-${POSTGIS_MAJOR}" \
        "postgresql-${PG_MAJOR}-postgis-${POSTGIS_MAJOR}-scripts"; \
    rm -rf /var/lib/apt/lists/*

LABEL org.opencontainers.image.title="pinpoint-311-db" \
      org.opencontainers.image.description="PostgreSQL with PostGIS for Pinpoint 311, rebuilt with current security fixes"
