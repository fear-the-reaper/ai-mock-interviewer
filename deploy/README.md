# Deploy the backend on a free GCP e2-micro (AMI-53)

The backend runs in Docker on one **e2-micro VM in us-central1** (Google Cloud's free tier) in
your current project. **Caddy** serves it over HTTPS at a free **DuckDNS** name, WebSockets
included. The VM signs in to Vertex AI through its attached service account, so there is no key
file. The frontend is on Cloudflare Pages (AMI-54, `frontend/README.md`).

```
browser ──https/wss──▶ Caddy :443 ──▶ backend 127.0.0.1:8000 ──▶ Vertex AI (Flash, Live), Supabase
browser ◀──WebRTC audio (UDP 32768-60999)──▶ backend (aiortc)
```

You run every command here; agents never run gcloud or deploy commands. Run them in order. Each
block says where it runs: **your machine** (with `gcloud` signed in to the project) or **the VM**.

## 1. Service account (your machine)

```bash
PROJECT_ID="$(gcloud config get-value project)"
ZONE=us-central1-a
SA="ami-backend@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud services enable compute.googleapis.com aiplatform.googleapis.com

gcloud iam service-accounts create ami-backend --display-name="AI Mock Interviewer backend VM"
gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
  --member="serviceAccount:${SA}" --role="roles/aiplatform.user"
# The backend names the project as its quota project; this role lets the account use it.
gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
  --member="serviceAccount:${SA}" --role="roles/serviceusage.serviceUsageConsumer"
```

## 2. The VM and its firewall (your machine)

```bash
gcloud compute instances create ami-backend \
  --zone="$ZONE" --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --boot-disk-size=30GB --boot-disk-type=pd-standard \
  --service-account="$SA" --scopes=cloud-platform \
  --tags=ami-backend \
  --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring

# HTTPS (and port 80, which Let's Encrypt uses to issue the certificate)
gcloud compute firewall-rules create ami-backend-https \
  --network=default --direction=INGRESS --action=ALLOW \
  --rules=tcp:80,tcp:443 --source-ranges=0.0.0.0/0 --target-tags=ami-backend
# WebRTC audio: see "Why this UDP range" below
gcloud compute firewall-rules create ami-backend-webrtc \
  --network=default --direction=INGRESS --action=ALLOW \
  --rules=udp:32768-60999 --source-ranges=0.0.0.0/0 --target-tags=ami-backend

# The VM's external IP (DuckDNS points at it)
gcloud compute instances describe ami-backend --zone="$ZONE" \
  --format='get(networkInterfaces[0].accessConfigs[0].natIP)'
```

The free tier covers one e2-micro, 30 GB of standard disk and 1 GB of egress a month in this
region. After a day, check Billing, Reports for anything else your account is charged for.

**Why this UDP range.** aiortc (through aioice) opens each interview's UDP socket on port 0, so
Linux picks the port from `net.ipv4.ip_local_port_range`, which is 32768-60999 on Debian. aiortc
has no option to pin a narrower range. The VM only sees its private IP; GCP's 1:1 NAT maps the
external IP to it and keeps the port. So the backend asks Google's STUN server for its public
address, gives the browser that address and the socket's port (a server-reflexive candidate),
and the browser sends audio there. That only works if the whole range is open inbound.
- Only aiortc listens on these ports. ICE checks are authenticated per call, and the audio is
  DTLS-SRTP encrypted.
- To confirm the range on the VM: `cat /proc/sys/net/ipv4/ip_local_port_range`. If it shows
  something else, change the firewall rule to match.
- Networks that block UDP (some offices) can't connect without a TURN server. Add one later to
  `ICE_SERVERS`; the browser gets it from `GET /api/rtc/config`, never from the frontend bundle.

## 3. A DuckDNS name (browser)

Sign in at https://www.duckdns.org, add a subdomain (for example `ami-yourname`), and keep the
token page open for step 5. You don't need to type the IP: the update script below sets it.

## 4. Prepare the VM (the VM)

```bash
gcloud compute ssh ami-backend --zone=us-central1-a   # from your machine
```

On the VM:

```bash
# 2 GB swap (the VM has 1 GB of RAM; building the image and a call need more at peaks)
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf
sudo sysctl --system
free -h

# Docker Engine and the Compose plugin (Docker's apt repository for Debian)
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
exit
```

SSH in again (so the `docker` group applies), then get the code. The image sets its own file
modes, so a clone made under a strict `umask` builds fine (BUGS.md #19); keep `deploy/.env*` at 600. For a private repository, use
a read-only deploy key:

```bash
docker compose version

ssh-keygen -t ed25519 -N "" -f ~/.ssh/ami_deploy -C ami-backend-vm
cat ~/.ssh/ami_deploy.pub
# GitHub: the repository, Settings, Deploy keys, Add deploy key: paste it, leave write access off.
GIT_SSH_COMMAND="ssh -i ~/.ssh/ami_deploy -o IdentitiesOnly=yes" \
  git clone git@github.com:<you>/<repo>.git ~/ai-mock-interview
cd ~/ai-mock-interview
git config core.sshCommand "ssh -i ~/.ssh/ami_deploy -o IdentitiesOnly=yes"
git checkout main
```

## 5. DuckDNS update every 5 minutes (the VM)

The token is typed once, stored in a file only you can read, and never appears in the shell
history or a process list.

```bash
mkdir -p ~/duckdns && chmod 700 ~/duckdns
read -r -p "DuckDNS subdomain (without .duckdns.org): " SUB
read -r -s -p "DuckDNS token: " TOKEN; echo
printf 'DUCKDNS_SUBDOMAIN=%s\nDUCKDNS_TOKEN=%s\n' "$SUB" "$TOKEN" > ~/duckdns/duck.env
chmod 600 ~/duckdns/duck.env
unset TOKEN

cat > ~/duckdns/duck.sh <<'EOF'
#!/bin/sh
# Point the DuckDNS name at this VM's current external IP (empty ip= means the caller's address).
. "$HOME/duckdns/duck.env"
printf 'url = "https://www.duckdns.org/update?domains=%s&token=%s&ip="\n' \
  "$DUCKDNS_SUBDOMAIN" "$DUCKDNS_TOKEN" | curl -fsS -o "$HOME/duckdns/duck.log" -K -
EOF
chmod 700 ~/duckdns/duck.sh

~/duckdns/duck.sh; cat ~/duckdns/duck.log; echo     # prints OK
(crontab -l 2>/dev/null; echo "*/5 * * * * $HOME/duckdns/duck.sh >/dev/null 2>&1"; \
 echo "@reboot $HOME/duckdns/duck.sh >/dev/null 2>&1") | crontab -
crontab -l
getent hosts "$SUB.duckdns.org"                     # the VM's external IP from step 2
```

## 6. Configure (the VM)

```bash
cd ~/ai-mock-interview/deploy
cp .env.production.example .env.production
chmod 600 .env.production
nano .env.production     # fill in every <...>; see the comments in the file
cp .env.example .env
nano .env                # DOMAIN=<your-subdomain>.duckdns.org
```

- `.env.production` is the backend's environment: `ENV=production`, `DEV_ROOM=0`,
  `CORS_ORIGINS` (the Pages URL, https), `ICE_SERVERS`, `LOG_DIR`, Vertex and Supabase.
  It has no key file: the VM's service account signs in to Vertex.
- `.env` holds only `DOMAIN`; Caddy gets nothing else.
- Both are git-ignored. Never commit them or copy them anywhere else.

## 7. Start and check (the VM)

```bash
cd ~/ai-mock-interview/deploy
docker compose up -d --build        # the first build takes several minutes on an e2-micro
docker compose ps                   # backend "healthy", caddy "running"
docker compose logs backend | grep '\[app'
curl -fsS "https://$(. ./.env; echo "$DOMAIN")/health"; echo
docker compose exec backend python -m app.ice_probe
```

- **Startup log:** shows `env=production dev_room=off lm_fake=off`, the CORS origins, the ICE
  server hosts (no credentials) and `interview logs: /app/logs/interviews/`.
- **If the backend won't start:** it refuses `DEV_ROOM=1` or `LM_FAKE=1` with
  `ENV=production`, or a bad `CORS_ORIGINS` or `ICE_SERVERS`. `docker compose logs backend`
  says which.
- **`/health`:** returns `{"status":"ok"}` over HTTPS. Caddy gets the certificate on the first
  request, so the first one can take a few seconds.
- **`app.ice_probe`:** must end with `OK` and list a `srflx` candidate with the VM's external
  IP. That confirms the WebRTC path behind GCP's NAT. During each interview the backend log
  also shows `local ICE candidates host=… srflx=…`, and a WARNING if no srflx was gathered.

Then sign in on the Pages site and run one short interview.

## 8. Logs: the server's and the browser's (the VM)

There are two sides to every interview (AMI-56), and both live in the `ami_backend-logs` volume
(`/app/logs` in the container), which survives rebuilds:

| File | What |
|---|---|
| `interviews/<stem>.log` | the server's DEBUG log: `[ws]`, `[rtc]`, `[live]`, `[brain]`, `[lm]` and the other actors |
| `interviews/<stem>.summary.json` | timings, plus `client` (user agent, WebSocket and WebRTC timings, the client log's name) |
| `interviews/<stem>.client.log` | the browser's own log of that interview: socket, ICE, media and room events |
| `client/<YYYY-MM-DD>_<user id or anon>.log` | the browser's log of pages outside an interview, for example a sign-in that failed |

`docker compose logs backend` adds one `[http]` line per request: method, path, status, ms,
user, IP, and the reason for an error such as a 401. It also has the `[ws]` connect, auth and
close lines and the `[clog]` lines for each client log received.

```bash
cd ~/ai-mock-interview/deploy
docker compose logs -f backend                    # live; Ctrl+C to stop following
docker compose logs --since 1h backend | grep -E '\[(http|ws|rtc|clog)'
docker compose logs --since 1h caddy
docker compose exec backend ls -lt /app/logs/interviews | head
docker compose exec backend ls -lt /app/logs/client | head
SID=<session id>                                  # from the room's URL or the logs
docker compose exec backend sh -c "cat /app/logs/interviews/*_$SID.client.log"
docker compose exec backend sh -c "cat /app/logs/interviews/*_$SID.log" | less
docker compose cp backend:/app/logs ./logs-copy   # everything, onto the VM's disk
```

To copy everything to your machine, use one command from the repository. It runs gcloud ssh
and scp, and unpacks into `backend/logs/vm/`, which is git-ignored:

```bash
scripts/pull_vm_logs.sh                       # or: scripts/pull_vm_logs.sh ami-backend us-central1-a
ls -t backend/logs/vm/interviews | head
```

- Container logs rotate at 5 × 10 MB for the backend.
- A client log file stops at 5 MB.
- The logs hold interview transcripts and IP addresses: keep the copies private and never commit
  them.

## 9. Update to a new commit, or roll back (the VM)

A restart ends any interview in progress, so update between interviews.

```bash
cd ~/ai-mock-interview
git fetch
git checkout main
git pull --ff-only
cd deploy
docker compose up -d --build
docker compose ps
docker image prune -f
```

Roll back to an earlier commit the same way:

```bash
cd ~/ai-mock-interview
git log --oneline -10
git checkout <commit>
cd deploy
docker compose up -d --build
```

To return to the latest code later: `git checkout main && git pull --ff-only`, then rebuild.

## 10. Invite-only sign-up (Supabase dashboard)

- **Turn off sign-up:** Authentication, Sign In / Providers, "Allow new users to sign up": off.
- **Invite people:** Authentication, Users, Invite user.
- **URLs:** the Site URL and Redirect URLs for the Pages domain are in `frontend/README.md`
  (AMI-54).

## Never

- `DEV_ROOM=1` or `LM_FAKE=1` in production. The backend refuses to start with either.
- A service-account key file on the VM. The attached account is the only credential.
- Opening port 8000 in the firewall. Caddy is the only public entry.
