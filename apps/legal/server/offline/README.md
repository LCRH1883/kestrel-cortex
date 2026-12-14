# Kestrel Cortex offline Docker deployment

Use this Compose file to run Cortex Case with preloaded images on a new Docker host.
For builds from a checkout, use the [production setup](../../../../docs/operations/running.md#production-startup-composeprodyaml).

1. Copy `compose.yaml` and `env.sample` into a private deployment directory outside
   the repository. Rename the copy of `env.sample` to `.env` and set its mode to 0600.
   Run the following commands from that directory.
2. Set `PUBLIC_URL` to the external HTTPS origin. Configure your reverse proxy to
   forward requests to the web service, which listens on loopback port 18173 by
   default. Set unique random values for the Django secret and both database
   passwords. Keep the database owner and runtime roles separate.
3. Set `DATA_ROOT` to an absolute directory on the Docker host. Create its
   `postgres`, `vault`, `backups`, `imports`, `models` and `agent-data` subdirectories.
   Ensure the PostgreSQL image can write to its empty data directory. Grant UID
   1000 read access to imports and write access to the remaining app directories.
4. Load trusted server and web images for the same release and a pgvector
   PostgreSQL 17 image for the host architecture. Set `SERVER_IMAGE`, `WEB_IMAGE`
   and `POSTGRES_IMAGE` to their local references. Compose never pulls images.
   See [building and loading packages](../../../../docs/operations/updates.md#build-your-own-release).
5. Validate the configuration and start the services.

   ```sh
   docker compose config -q
   docker compose up -d --pull never
   docker compose ps -a
   ```

   The migration must exit successfully before dependent services start.
   If it fails, preserve the logs and data for review. Once the API is healthy,
   create the first administrator locally. Remote first-owner setup is disabled.

   ```sh
   docker compose exec app python manage.py createsuperuser
   docker compose exec app python manage.py setup_db_hardening --check
   ```

   Verify `/api/health/ready` through the configured HTTPS origin.

## Test a clean installation

From the repository root, run `python3 scripts/cortex/rehearse_compose.py SERVER WEB POSTGRES`
with the three preloaded image references. This checks migration failure handling,
startup, readiness, database roles and vault integrity in a disposable Docker project.
It uses isolated volumes with no published ports or host data mounts.
