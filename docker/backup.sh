#!/bin/sh
# A compressed copy of the database once a day. `sh backup.sh once` makes one and stops.
set -eu

backup() {
    file="/backups/ethercs-$(date -u +%Y%m%d-%H%M%S).sql.gz"
    # Written under another name first, so a failed dump is never mistaken for a backup
    if mysqldump -h db -u ethercs --single-transaction --no-tablespaces ethercs > /tmp/dump.sql \
        && gzip -c /tmp/dump.sql > "$file.part" && mv "$file.part" "$file"; then
        echo "Backup written: $file"
    else
        echo "ERROR: backup failed" >&2
        rm -f "$file.part"
        return 1
    fi
    rm -f /tmp/dump.sql
    find /backups -name 'ethercs-*.sql.gz' -mtime +"${BACKUP_KEEP_DAYS:-14}" -delete
}

umask 077
if [ "${1:-}" = "once" ]; then
    backup
    exit
fi
while true; do
    backup || true
    sleep 86400
done
