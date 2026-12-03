# Azure target shape (not deployed)

`main.bicep` describes the intended shape: a Container Apps environment with an internal `api` app,
an external `ui` app that proxies to it, and PostgreSQL Flexible Server for the coordinator tables.

Not verified here: no Azure deployment, no `az bicep build`, and no managed identity wiring.
Before use, move the database password and API keys into Key Vault references, enable private
networking for PostgreSQL, and run `deploy/init.sql` as a migration step.
