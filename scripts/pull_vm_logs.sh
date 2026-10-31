#!/usr/bin/env bash
# AMI-56: copy the deployed backend's LOG_DIR from the VM into backend/logs/vm/ (git-ignored):
# interviews/<stem>.log, .summary.json, .report.json and .client.log (the browser's side), and
# client/<date>_<user|anon>.log (pages outside an interview). The owner or the Manager runs it;
# it uses gcloud (ssh + scp) and the VM's Docker, and changes nothing on the VM but a temp file.
#
# Usage: scripts/pull_vm_logs.sh [VM] [ZONE]
#   defaults: ami-backend us-central1-a, or AMI_VM / AMI_ZONE; AMI_REPO_DIR is the clone on the
#   VM (default ~/ai-mock-interview). Files already pulled are refreshed; nothing is deleted.
set -euo pipefail
vm="${1:-${AMI_VM:-ami-backend}}"
zone="${2:-${AMI_ZONE:-us-central1-a}}"
repo="${AMI_REPO_DIR:-~/ai-mock-interview}"   # expanded on the VM
here="$(cd "$(dirname "$0")/.." && pwd)"
dest="$here/backend/logs/vm"
archive="ami-logs-$(date +%Y%m%dT%H%M%S).tgz"
mkdir -p "$dest"

echo "packing LOG_DIR on $vm ($zone)…"
gcloud compute ssh "$vm" --zone="$zone" --command "set -e
  cd $repo/deploy
  rm -rf /tmp/ami-logs
  docker compose cp backend:/app/logs /tmp/ami-logs
  tar -C /tmp/ami-logs -czf /tmp/$archive .
  rm -rf /tmp/ami-logs"
gcloud compute scp --zone="$zone" "$vm:/tmp/$archive" "$dest/$archive"
gcloud compute ssh "$vm" --zone="$zone" --command "rm -f /tmp/$archive"
tar -C "$dest" -xzf "$dest/$archive"
rm -f "$dest/$archive"

echo "VM logs in $dest"
echo "newest interviews:"
ls -t "$dest/interviews" 2>/dev/null | head -8 || true
echo "client logs outside interviews:"
ls -t "$dest/client" 2>/dev/null | head -5 || true
