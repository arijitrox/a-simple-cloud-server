# CLAUDE.md

AI homelab: one `docker compose` stack per subdir (`infra/ ai/ devops/ compute/
media/ monitoring/ homepage/`), shared external `cloud-net` bridge, `.env` at repo
root. Maps: `ARCHITECTURE.md` (how it works), `AI_RACK_SETUP.md` (replication),
`SERVER_LOG.md` (gitignored,
private security state).

## Commands

- `make up` / `down` / `update` / `ps` — lifecycle (order matters: devops before ai)
- `make check` — validate all compose files + Caddyfile; run before any apply
- `make logs s=<stack>` · `make reload-caddy`
- Single stack: `docker compose --project-name <stack> --env-file .env -f <stack>/docker-compose.yml up -d`

## Rules of the road

- **Delegate bulk work to local models first** (token economy) via the `homelab`
  MCP tools: `ask_model` (code → qwen3-coder:30b, text/summaries → qwen3.8:27b,
  reasoning → gpt-oss:20b, quick → qwen3:4b), `embed`, `transcribe`, `speak`.
  Good for: summarizing long logs, drafting boilerplate, first-pass doc text,
  code sketches. Say when delegating; always review output before using; never
  send `.env` or other secrets to any model. Fallback if the tools are missing:
  `scripts/ollama-agent.sh [-m model] "prompt"` (`-l` lists models).
- `docs/` is gitignored on purpose — local-model output may embed cleartext creds.
- Passwordless sudo is NOT available. For privileged commands, have the user run
  `! <command>` typed into the Claude Code prompt (not a bash terminal, where
  leading `!` negates the exit status and breaks `&&` chains).
- Images: risky services are tag-pinned (open-webui, gitea:1, minio, portainer).
  Bump deliberately, release notes first; never pin open-webui backward
  (forward-only DB migrations).
- Docker-published ports bypass ufw. Only 9000 (MinIO S3) and 11434 (Ollama) may
  be published; everything else goes through Caddy / the tunnel by container name.
