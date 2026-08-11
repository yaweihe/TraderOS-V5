#!/bin/sh
set -eu

usage() {
  echo "Usage: $0 BACKUP_DIRECTORY --confirm"
}

if [ "$#" -ne 2 ] || [ "$2" != "--confirm" ]; then
  usage
  echo "Restore overwrites current MySQL, Redis, and MinIO data." >&2
  exit 2
fi

backup_dir=$1
for file in mysql.sql redis.rdb minio.tar.gz checksums.sha256; do
  if [ ! -f "$backup_dir/$file" ]; then
    echo "Missing backup file: $backup_dir/$file" >&2
    exit 2
  fi
done
minio_temp=$(mktemp -d "${TMPDIR:-/tmp}/traderos-minio-restore.XXXXXX")
trap 'rm -rf "$minio_temp"' EXIT

echo "Verifying backup checksums..."
(cd "$backup_dir" && shasum -a 256 -c checksums.sha256)

echo "Stopping application services..."
docker compose stop frontend backend quant-service >/dev/null

echo "Restoring MySQL..."
docker compose up -d --wait mysql >/dev/null
docker compose exec -T mysql sh -c \
  'exec mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' \
  < "$backup_dir/mysql.sql"

echo "Restoring Redis..."
docker compose stop redis >/dev/null
docker compose cp "$backup_dir/redis.rdb" redis:/data/dump.rdb >/dev/null
docker compose run --rm --no-deps --user root redis \
  chown redis:redis /data/dump.rdb >/dev/null
docker compose start redis >/dev/null

echo "Restoring MinIO..."
docker compose up -d minio >/dev/null
tar -xzf "$backup_dir/minio.tar.gz" -C "$minio_temp"
docker compose exec -T minio sh -c \
  'rm -rf /data/* /data/.[!.]* /data/..?*'
docker compose cp "$minio_temp/." minio:/data >/dev/null

echo "Starting application services..."
docker compose up -d quant-service backend frontend >/dev/null
echo "Restore completed. Verify health checks before accepting traffic."
