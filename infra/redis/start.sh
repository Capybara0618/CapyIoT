#!/bin/sh
set -eu
umask 077
password=$(cat /run/secrets/redis-password)
case "$password" in ''|*[!A-Za-z0-9_-]*) exit 1 ;; esac
printf 'bind 0.0.0.0\nprotected-mode yes\nrequirepass %s\nmaxmemory 64mb\nmaxmemory-policy noeviction\nsave ""\nappendonly no\n' "$password" > /tmp/capyiot-redis.conf
unset password
exec redis-server /tmp/capyiot-redis.conf
