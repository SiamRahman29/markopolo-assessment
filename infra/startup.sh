#!/bin/sh
# Runs at every boot; safe to repeat.
set -eu
command -v docker >/dev/null || curl -fsSL https://get.docker.com | sh
id deploy >/dev/null 2>&1 && usermod -aG docker deploy
if [ ! -f /swapfile ]; then   # the VM has 1 GB of memory
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile
fi
swapon /swapfile 2>/dev/null || true
install -d -o deploy -g deploy /opt/support-agent
