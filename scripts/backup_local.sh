#!/bin/sh
set -eu

usage() {
  echo "Usage: $0 OUTPUT_DIRECTORY"
}

if [ "$#" -ne 1 ]; then
  usage
  exit 2
fi

backup_dir=$1
if [ -e "$backup_dir" ] && [ "$(find "$backup_dir" -mindepth 1 -maxdepth 1 2>/dev/null | head -n 1)" ]; then
  echo "Backup directory must be empty: $backup_dir" >&2
  exit 2
fi

mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
minio_temp=$(mktemp -d "${TMPDIR:-/tmp}/traderos-minio-backup.XXXXXX")
trap 'rm -rf "$minio_temp"' EXIT

docker compose up -d --wait mysql redis minio >/dev/null

echo "Backing up MySQL..."
docker compose exec -T mysql sh -c \
  'exec mysqldump --single-transaction --routines --triggers --add-drop-table -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' \
  > "$backup_dir/mysql.sql"

echo "Backing up Redis..."
docker compose exec -T redis redis-cli SAVE >/dev/null
docker compose cp redis:/data/dump.rdb "$backup_dir/redis.rdb" >/dev/null

echo "Backing up MinIO..."
docker compose cp minio:/data/. "$minio_temp" >/dev/null
tar -czf "$backup_dir/minio.tar.gz" -C "$minio_temp" .

(
  cd "$backup_dir"
  shasum -a 256 mysql.sql redis.rdb minio.tar.gz > checksums.sha256
)
chmod 600 "$backup_dir"/*

echo "Backup completed: $backup_dir"
