# Architecture — How This Server Works

A map of the AI homelab: hardware, network paths, the Docker stacks, data flow, and
operations. For replication steps see `AI_RACK_SETUP.md`; for the change log and the
private security state see `SERVER_LOG.md` (gitignored).

---

## 1. Hardware & OS

| Layer | Detail |
|---|---|
| CPU | AMD EPYC 7742 (64-core) |
| RAM | 256 GB (8× 32 GB DDR4-3200 ECC RDIMM, 8-channel) |
| GPU | 3× AMD RX 6700 (ROCm; ~10 GB VRAM each, `gfx1031` reported, overridden to `10.3.0`) |
| Boot/root | ZFS pool `rpool` (472 GB) |
| Fast storage | NVMe at `/mnt/cloud_storage` (3.7 TB) — all Docker volumes |
| Bulk storage | 5× HDD bays `/mnt/data_1…5` — Jellyfin media + local restic repo |
| OS | Ubuntu + Docker |

---

## 2. Network — two ways in

```
                         INTERNET
                            │
                            ▼
                 ┌────────────────────┐
                 │  Cloudflare edge    │  TLS terminates here
                 │  *.arijitroy.com    │
                 └─────────┬──────────┘
                           │  (outbound-only tunnel, no open inbound ports)
                           ▼
                   ┌───────────────┐
                   │  cloudflared  │  container, tunnel "God-Mode-Uplink"
                   │  (infra)      │  ingress maps hostname → service
                   └──────┬────────┘
                          │ routes DIRECTLY to service containers on cloud-net
                          ▼
        ┌───────────────────────────────────────────────┐
        │            cloud-net (Docker bridge)            │
        │  open-webui  gitea  jellyfin  searxng           │
        │  jupyter  homepage  …                           │
        └───────────────────────────────────────────────┘
                          ▲
                          │  LAN / Tailscale path (separate from the tunnel)
                   ┌──────┴────────┐
                   │     Caddy     │  reverse proxy, `tls internal` certs
                   │   (infra)     │  same hostnames, for local/VPN access
                   └───────────────┘
```

**Two independent entry paths to the same hostnames:**

1. **Public** → Cloudflare → `cloudflared` tunnel → **straight to the service container**
   (e.g. `chat.arijitroy.com → http://open-webui:8080`). Cloudflare does TLS; no inbound
   ports are opened on the host.
2. **Local/VPN** → **Caddy** serves the same subdomains with internal TLS, for LAN and
   Tailscale access. `ollama.arijitroy.com` is **Caddy-only and IP-restricted** to
   LAN/Tailscale ranges — never exposed through the tunnel.

### Public hostnames (in the tunnel)
`chat`→open-webui · `git`→gitea · `media`→jellyfin ·
`search`→searxng · `jupyter`→jupyter-lab · `monitor`→netdata ·
`www`→homepage · `arijitroy.com` (apex)→homepage

### Caddy-only / not public
`ollama` (Tailscale-only) · `comfy` (ComfyUI image/video gen)

> ⚠️ Docker-published ports **bypass ufw**. Only 11434 (Ollama) is
> published — kept for raw-IP LAN clients — plus Netdata's 19999 (host network).
> The host must stay behind NAT/the tunnel, not be directly internet-facing.
> See `SERVER_LOG.md` → Service Exposure Review.

---

## 3. Stacks & services

Each subdirectory is one `docker compose` project; all share the external `cloud-net`
bridge. Driven by the root `Makefile` (`make up/down/update/ps`) with `.env` at the root.

| Stack | Service | Image | Host ports | Role |
|---|---|---|---|---|
| `infra/` | caddy | `caddy:2-alpine` | 80, 443 | Reverse proxy, internal TLS |
| | cloudflared | `cloudflare/cloudflared` | — | Public access tunnel |
| `ai/` | ollama | `ollama/ollama:rocm` | 11434 | Local LLM inference (GPU) |
| | comfyui | `yanwk/comfyui-boot:rocm` | — | Image + video generation (GPU). **Opt-in** (`profiles: [comfy]`) — parked on thermals, skipped by `make up` |
| | open-webui | `open-webui` (pinned release) | — | Chat UI |
| | searxng | `searxng/searxng` | — | Private search for RAG |
| | redis | `redis:8-alpine` | — | SearXNG cache |
| | discord-bot | `discord-bot:local` (built, `ai/discord-bot/`) | — | DM-only Discord bot → Ollama (`qwen3.8:27b`) with `web_search` (SearXNG), `generate_image` (ComfyUI SDXL) and `run_python` tools. Answers `DISCORD_ALLOWED_USERS` only; outbound websocket, no route |
| homepage | site-chat | `site-chat:local` (built, `homepage/site-chat/`) | `arijitroy.com/api/chat` (via the homepage httpd proxy) | Public chat box on the website → main Ollama (`qwen3.5:4b`, fixed) with `web_search` (SearXNG) and `generate_image` (ComfyUI SDXL). All limits (rate, size, daily budgets, image blocklist) live in `app.py`; kill switch `SITE_CHAT_ENABLED=0` / `SITE_CHAT_IMAGES=0` in `.env`. On the internal `sitechat-net` only, so it reaches ollama/searxng/comfyui and nothing else |
| | discord-sandbox | same image, `sandbox.py` | — | Runs `run_python`: `network_mode: none`, Unix socket to the bot, 30 s CPU / 512 MB rlimits, read-only, no caps |
| | kokoro | `remsky/kokoro-fastapi-cpu` | — | TTS for Open-WebUI (CPU) |
| | speaches | `speaches-ai/speaches` | — | Whisper STT for Open-WebUI (CPU) |
| `devops/` | postgres | `postgres:16-alpine` | — (internal) | DB for Open-WebUI |
| | gitea | `gitea/gitea:1` | — | Git repo hosting (SQLite-backed) |
| `compute/` | jupyter-lab | `rocm/pytorch` | — | GPU notebooks |
| `media/` | jellyfin | `linuxserver/jellyfin` | — | Media server (GPU transcode) |
| `monitoring/` | netdata | `netdata/netdata` | 19999 (host net) | System + container metrics |
| `homepage/` | homepage | `httpd:alpine` | — (internal) | Personal website (arijitroy.com) + `/lab.html` dashboard |

Only one service publishes a host port, for raw-IP LAN clients: **11434** (Ollama —
VS Code Continue). MinIO (9000) was removed 2026-12-01. Everything else
is reachable solely through Caddy or the tunnel by container name.

> CI note: there is intentionally **no Gitea Actions runner** — Gitea is repo hosting only.

---

## 4. How the AI stack talks to itself

```
        user ──► open-webui ──► ollama            (LLM inference, GPU)
                    │   ├──────► searxng ──► redis (web search / RAG)
                    └─────────► postgres           (users, chats, settings)

```

- **GPU sharing:** `ollama` and `jupyter-lab` both bind `/dev/kfd` + `/dev/dri` (ROCm).
  Optional isolation via `HIP_VISIBLE_DEVICES` per `AI_RACK_SETUP.md` §15.
- **Databases:** Open-WebUI → Postgres; Gitea → its own bundled SQLite (in
  `/mnt/cloud_storage/gitea_data`, *not* Postgres); SearXNG → Redis cache.

### vLLM

Removed 2026-12-01. vLLM cannot use RDNA2 (gfx1031) at all, and the CPU-only
experiment saw no use. Notes on why are in git history before that date.

## 5. Storage layout

```
/mnt/cloud_storage  (NVMe, 3.7TB)   ← every Docker volume
   ├── ollama_models      jellyfin_config   gitea_data
   ├── webui_data         postgres_data
   ├── searxng            jupyter_workspace
   ├── caddy_data/config  netdata_data/config
   └── media/

/mnt/data_1…5  (HDD bays)
   ├── data_1..3, data_5  → Jellyfin media libraries
   └── data_4             → restic LOCAL backup repo
```

---

## 6. Backups

`scripts/backup.sh` (systemd `cloud-backup.timer`, daily 03:00):

1. `pg_dumpall` of Postgres (via local socket — no password needed).
2. `restic` backup of `gitea_data, webui_data,
   jupyter_workspace, searxng, jellyfin_config, caddy_data` + the dump → **local repo** `/mnt/data_4/restic-repo`.
   `ollama_models` is intentionally not included (large, re-downloadable).
3. `restic copy` → **offsite** `rclone:gdrive:restic-repo` (Google Drive).
4. Prune: local 7d/4w/6m, remote 4w/6m.
5. Sundays: `restic check --read-data-subset=5%` on the local repo.

Encryption: `RESTIC_PASSWORD` (in `.env`) — irrecoverable if lost.
Alerting: script pings `HEALTHCHECK_URL` (`.env`, optional) on success, `/fail` on
error — a dead-man's-switch that also catches the timer never firing.

---

## 7. Secrets & config flow

```
.env  (repo root, gitignored)
   │   CF_TUNNEL_TOKEN, POSTGRES_*,
   │   JUPYTER_TOKEN, RESTIC_PASSWORD
   ▼
docker compose --env-file .env   →   ${VAR} expansion into each service
```

`.env.example` documents every key. Never commit `.env`. See `SERVER_LOG.md` for the
rotation state and the public-history purge runbook (`scripts/purge-secret-history.sh`).

---

## 8. Lifecycle / operations

| Action | Command |
|---|---|
| Start / stop all | `make up` / `make down` |
| Update images | `make update` |
| Status | `make ps` |
| Single service | `docker compose --project-name <stack> --env-file .env -f <stack>/docker-compose.yml up -d <svc>` |
| Auto-start on boot | `cloud-stack.service` (systemd → `make up`) |
| GPU fan curve | `gpu-fan-curve.service` (systemd, root; see §4) |

External edges: **Cloudflare Tunnel** (public), **Tailscale** (admin/LAN), **Caddy**
(internal TLS). No inbound ports are exposed publicly by design.

### Boot: bpool import

Root-on-ZFS layout: `rpool` (`nvme1n1p4`) holds `/`, and the small `bpool`
(`nvme1n1p3`) holds `/boot` with a GRUB-compatible feature set. `/boot/efi` is
`nvme1n1p1`, and `/boot/grub` is a bind mount of `/boot/efi/grub`.

**Fixed 2026-10-09.** `/etc/zfs/zpool.cache` had been 0 bytes since 2026-03-17,
so `zfs-import-cache` was skipped, `zfs-import-scan` was disabled, and bpool was
never imported. `boot.mount` failed, `local-fs.target` failed, and every boot
landed in emergency mode (one unattended reboot meant a 36h outage). Kernel
updates had meanwhile been landing in rpool's shadowed `/boot`, which GRUB never
reads, so the box kept booting the March kernel.

The fix, applied live:

```bash
sudo zpool import -N bpool
sudo zpool set cachefile=/etc/zfs/zpool.cache bpool
sudo zpool set cachefile=/etc/zfs/zpool.cache rpool
sudo systemctl enable zfs-import-scan.service   # fallback; runs only if the cache is empty
sudo systemctl start boot.mount boot-efi.mount boot-grub.mount
KVER=6.8.0-146-generic   # the kernel that was stranded in the shadowed /boot
sudo apt install --reinstall linux-image-$KVER linux-modules-$KVER   # lands on bpool now
sudo update-initramfs -u -k all && sudo update-grub
```

First reboot afterwards: clean, multi-user, new kernel, docker up ~100 s after
boot, all stacks started by `cloud-stack.service`.

Regression check:

```bash
stat -c %s /etc/zfs/zpool.cache                              # must be non-zero
lsinitramfs /boot/initrd.img-$(uname -r) | grep zpool.cache   # must be present
findmnt /boot                                                 # source bpool/BOOT/...
```

**Never `zpool upgrade` bpool.** Its "features not enabled" notice is
deliberate: enabling them makes the pool unreadable to GRUB.
