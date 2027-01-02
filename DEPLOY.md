# Deploying EtherCS

This runs the site on one Linux server with Docker: Caddy (HTTPS), the web app, the worker,
MySQL, Redis and a daily backup. **Read [SHIP_CHECKLIST.md](SHIP_CHECKLIST.md) first: the site
cannot take real payments yet, so production refuses purchases.**

## What you need
- A Linux server with Docker and Docker Compose, 2 GB of memory or more.
- A domain whose DNS A (and AAAA) record points at the server.
- Ports 80 and 443 open. Nothing else needs to be.

## First deploy

```bash
git clone https://github.com/yahya-elkady/EtherCS.git && cd EtherCS
```

```bash
cp docker/production.example .env.production && chmod 600 .env.production
```

Fill in `.env.production`. Each secret has the command that makes it. Then:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
```

Caddy gets the certificate on the first request. The database is migrated when `web` starts.

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec web flask --app app catalog import
```

Sign in once, then give yourself the admin role (your user ID is usually 1):

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec web flask --app app make-staff 1 admin
```

Check `https://your-domain/healthz`, that `http://` redirects to `https://`, and that signing in works.

## Update

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec backup sh /backup.sh once
```

```bash
git pull
```

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
```

To go back, check out the previous commit and run the last command again. If the update added a
migration, restore the backup taken just before it.

## HTTPS
Caddy issues and renews certificates and redirects http. The app adds `Strict-Transport-Security`,
marks its cookie `Secure`, and refuses to start in production without an `https://` `BASE_URL`.
`TRUST_PROXY=1` is set by the compose file; never set it if the app is reachable without the proxy.

## Backups
- One compressed dump a day in `./backups`, kept 14 days (`BACKUP_KEEP_DAYS`).
- **Copy them off the server** (for example with `rclone` or `rsync` from cron). A backup on the
  same disk does not survive losing the disk. They hold personal data, so encrypt the copies.
- **Keep `FERNET_KEY` somewhere else.** Without it the saved Steam API keys and trade links are lost.

Restore (this replaces the data in the database):

```bash
gunzip -c backups/ethercs-DATE.sql.gz | docker compose -f docker-compose.prod.yml --env-file .env.production exec -T db sh -c 'MYSQL_PWD=$MYSQL_PASSWORD mysql -h 127.0.0.1 -u ethercs ethercs'
```

Practise a restore on a spare machine before launch, and again every few months.

## Error monitoring
- Create a project at Sentry (or a compatible service) and set `SENTRY_DSN`. Cookies, headers,
  query strings, request bodies and local variables are removed before a report is sent.
- Watch `https://your-domain/healthz` from an outside uptime service.
- Logs: `docker compose -f docker-compose.prod.yml --env-file .env.production logs -f web worker backup`.
  A failed backup is logged as `ERROR: backup failed`.

## Trying it locally
Set `SITE_DOMAIN=localhost`, `BASE_URL=https://localhost:8443`, `HTTP_PORT=8080`,
`HTTPS_PORT=8443` and `COMPOSE_PROJECT_NAME=ethercs-prodtest`. The certificate is self-signed.

## The full-flow test
A sale from sign-in to completion, in a real browser, with pretend Steam and simulated money.
The fake sign-in exists only in `scripts/demo_server.py`, which is left out of the Docker image.

```bash
python scripts/demo_server.py 3200
```

```bash
node scripts/e2e.mjs
```
