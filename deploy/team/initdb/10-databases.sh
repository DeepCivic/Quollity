#!/bin/bash
# Runs once, when the PostgreSQL volume is first initialised. One login role per service, so a
# leaked Keycloak password does not open MLflow's tables and the reverse. Passwords come from the
# container's environment (deploy/team/compose.yaml) and are passed as psql variables, never
# written into this file.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" \
     -v kc_pw="$QUOLLITY_PG_KEYCLOAK_PASSWORD" -v ml_pw="$QUOLLITY_PG_MLFLOW_PASSWORD" <<'SQL'
CREATE ROLE keycloak LOGIN PASSWORD :'kc_pw';
CREATE DATABASE keycloak OWNER keycloak;
CREATE ROLE mlflow LOGIN PASSWORD :'ml_pw';
-- Tracking store and auth store are separate databases, as MLflow keeps them.
CREATE DATABASE mlflow OWNER mlflow;
CREATE DATABASE mlflow_auth OWNER mlflow;
SQL
