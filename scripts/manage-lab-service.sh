#!/usr/bin/env bash
set -euo pipefail

service="smartloan-process-lab.service"

case "${1:-}" in
  status)
    systemctl is-active "$service"
    ;;
  start|stop|restart)
    sudo systemctl "$1" "$service"
    systemctl is-active "$service" || true
    ;;
  *)
    echo "Usage: $0 {status|start|stop|restart}" >&2
    exit 2
    ;;
esac
