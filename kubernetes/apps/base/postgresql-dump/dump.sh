#!/bin/sh
set -eu
umask 077
out="/dump/$PGDATABASE.dump"
trap 'rm -f "$out.partial"' EXIT
pg_dump --version
pg_dump --format=custom --compress=0 --no-password --file="$out.partial"
pg_restore --list "$out.partial" > /dev/null
mv -f "$out.partial" "$out"
sync -f "$out"
ls -l "$out"
