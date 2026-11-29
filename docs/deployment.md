# Deployment

Hindsight runs on one small Linux server with the same containers as `compose.yaml`, plus
[Caddy](https://caddyserver.com) in front for HTTPS. The images are built once by GitHub Actions,
tagged with the commit SHA, and pulled by the server: what CI tested is what runs.

```
Internet ──443──▶ caddy (HTTPS) ──▶ web (nginx: the React app, /api/* forwarded) ──▶ api (uvicorn, 2 workers)
                                                                                        │
                         worker (reports) ─────────────────────────────▶ db (PostgreSQL, volume, not published)
                              └──────▶ Tiingo (each user's own key, or the server's for a few free stocks)
```

| File | What it is |
|---|---|
| `deploy/compose.prod.yaml` | The production stack: images by SHA, no published ports except Caddy's 80/443, restarts, log rotation |
| `deploy/Caddyfile` | HTTPS for `HINDSIGHT_DOMAIN`, HSTS, forwards to nginx |
| `deploy/production.env.example` | The server's settings and secrets (copy to `~/hindsight/.env`, never commit it) |
| `.github/workflows/deploy.yml` | Build and push the images, copy the files, `pull` + `up -d`, smoke test |

## First install (once)

1. **A server**: Ubuntu 24.04, 2 GB RAM is enough. Open only ports 22 (SSH), 80 and 443 in its firewall.
   Give it a DNS name (on Azure, a free `<name>.<region>.cloudapp.azure.com` label works).
2. **Docker**, from Ubuntu's own packages:
   ```bash
   sudo apt update && sudo apt install -y docker.io docker-compose-v2
   sudo usermod -aG docker "$USER"     # then log out and in again
   ```
3. **The settings**:
   ```bash
   mkdir -p ~/hindsight && cd ~/hindsight
   nano .env                            # paste deploy/production.env.example and fill every value
   chmod 600 .env
   ```
4. **A deploy-only SSH key** (on your own computer): `ssh-keygen -t ed25519 -f hindsight-deploy -N ""`.
   Append `hindsight-deploy.pub` to the server's `~/.ssh/authorized_keys`.
5. **GitHub** (repository Settings > Secrets and variables > Actions):
   secrets `DEPLOY_SSH_KEY` (contents of `hindsight-deploy`) and `DEPLOY_HOST`;
   variables `DEPLOY_USER` and `DEPLOY_DOMAIN`. Then delete the private key file from your computer.

## Deploy

Actions > **Deploy** > Run workflow (or push a tag such as `v1.2.0`). The run builds both images, then on the
server: records the release in `release.env`, pulls, and starts. `migrate` applies new migrations first and
the API starts only after it succeeded (every migration so far is expand-only, so the old version keeps
working on the new schema). The run ends by checking `https://<domain>/api/health/ready`.

Demo users (optional, uses `HINDSIGHT_SEED_PASSWORD` from the server's `.env`):
```bash
cd ~/hindsight && docker compose -f compose.prod.yaml --env-file .env --env-file release.env exec api python -m hindsight.seed
```

## Operate

```bash
cd ~/hindsight
alias hs='docker compose -f compose.prod.yaml --env-file .env --env-file release.env'
hs ps                       # what runs, and its health
hs logs -f api worker       # JSON logs; follow one request with its requestId
```

**Rollback**: the previous release is kept in `release.previous.env`.
```bash
cp release.previous.env release.env && hs up -d
```

**Backups** (nightly, keep 7):
```bash
( crontab -l; echo '0 3 * * * cd ~/hindsight && docker compose -f compose.prod.yaml --env-file .env --env-file release.env exec -T db pg_dump -U hindsight hindsight | gzip > ~/backup-$(date +\%a).sql.gz' ) | crontab -
```

## Production settings worth knowing

- `HINDSIGHT_ENV=production`: the outage switch (`HINDSIGHT_SIMULATE_PRICE_OUTAGE`) refuses to start.
- `HINDSIGHT_TIINGO_API_KEY` empty: users bring their own key (Settings). Set: each user also gets
  `HINDSIGHT_FREE_STOCKS` stocks on it.
- The API logs its loaded configuration at startup with every secret hidden (only "set" / "missing").
- Sign-in and sign-up limits live in each API process's memory (2 workers count separately); a shared store
  such as Redis is the next step if the limits must be exact.
- The conformance suite refuses to write to non-local servers on purpose; run it against the Compose stack.
