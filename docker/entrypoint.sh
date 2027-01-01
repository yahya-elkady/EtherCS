#!/bin/sh
# Starts the web server or the worker.
set -e

# Development keys are made once and kept in a volume, so none is stored in the repo.
# Staging and production must be given theirs: a key made here would be lost with the volume.
secret() {
    if [ ! -s "/data/$1" ]; then
        (umask 077 && python -c "$2" > "/data/$1.new") && mv "/data/$1.new" "/data/$1"
    fi
    cat "/data/$1"
}
if [ "$APP_ENV" = "development" ]; then
    export SECRET_KEY="${SECRET_KEY:-$(secret secret_key 'import secrets; print(secrets.token_hex(32))')}"
    export FERNET_KEY="${FERNET_KEY:-$(secret fernet_key 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')}"
fi

case "$1" in
    web)
        flask --app app db upgrade
        if [ "$APP_ENV" = "development" ]; then flask --app app seed; fi
        exec gunicorn --bind 0.0.0.0:3000 --workers 2 app:app
        ;;
    worker)
        exec flask --app app worker
        ;;
    *)
        exec "$@"
        ;;
esac
