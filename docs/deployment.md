# Deployment

Use the Docker Compose stack for a local installation or a single-host deployment. The application listens on loopback by default. Put a TLS reverse proxy in front of this port for remote access and preserve the same origin for the UI and API.

1. Set a random stable `SECRET_KEY` and set `POSTGRES_PASSWORD` before creating the database volume. Hex credentials avoid escaping in the Compose database URL. An existing PostgreSQL volume retains the initial password. Use PostgreSQL's password rotation procedures if you change it later.
2. Keep `APP_HOST_PORT` and `POSTGRES_HOST_PORT` on free loopback ports. If you use a different database, set `COMPOSE_DATABASE_URL` for the container and `DATABASE_URL` for host commands.
3. Use `docker compose up --build -d --wait` to run migrations and start the API and scheduler. Use `docker compose ps` and `docker compose logs app worker migrate` for status and diagnostics. `/health` checks the API process. `/ready` also checks PostgreSQL.
4. Run one scheduler and one API worker with the shipped in-memory limiter. For a reverse proxy, configure appropriate per-client gateway limits and trust forwarded client addresses only from that proxy.
5. Enable only job boards whose terms permit your intended use. Set `JOB_DISCOVERY_BOARDS` to the provider, token and display company array and enable `JOB_DISCOVERY_ENABLED`. The monitor on Candidate profile shows job discovery and follow-up worker status.
6. Configure Gmail with a Google OAuth web client. Match the exact public HTTPS callback in `GMAIL_REDIRECT_URI` and register it with Google. Supply a separate Fernet encryption key and preserve it securely alongside your backup process. Sensitive scopes may require Google verification. Keep callback query strings out of proxy and HTTP logs. [Google OAuth setup](https://developers.google.com/identity/protocols/oauth2/web-server) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)
7. Back up PostgreSQL before upgrading. Backups may contain candidate PDFs, draft materials and ciphertext. Restrict database and backup access and set a retention policy appropriate for your installation.

Keep `.env`, tokens and encryption keys out of Git. The Compose image runs the application as a non-root user. The database service remains accessible only through its loopback-published port or Compose network.
