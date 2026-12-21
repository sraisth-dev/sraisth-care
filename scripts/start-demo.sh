#!/bin/bash
# Demo only: a throwaway in-container Redis for CARE's cache and locks (state is lost on scale-to-zero).
set -e
redis-server --daemonize yes --save "" --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru
export REDIS_URL=redis://localhost:6379/0
exec ./start.sh
