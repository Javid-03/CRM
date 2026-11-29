#!/bin/sh
set -eu
for service in gateway crm inventory mes billing; do
  case "$service" in
    gateway) role_password="$GATEWAY_PASSWORD" ;;
    crm) role_password="$CRM_PASSWORD" ;;
    inventory) role_password="$INVENTORY_PASSWORD" ;;
    mes) role_password="$MES_PASSWORD" ;;
    billing) role_password="$BILLING_PASSWORD" ;;
  esac
  export role_password
  psql --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 --set role="$service" <<'SQL'
\getenv pwd role_password
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'role', :'pwd') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'role', :'role') \gexec
SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', :'role') \gexec
SQL
done
