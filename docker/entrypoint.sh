#!/bin/sh
# Starts the web server or the worker. Local development only: plan Step 12 sets up production.
set -e

# Development keys are made once and kept in a volume, so none is stored in the repo
secret() {
    if [ ! -s "/data/$1" ]; then
        (umask 077 && python -c "$2" > "/data/$1.new") && mv "/data/$1.new" "/data/$1"
    fi
    cat "/data/$1"
}
export SECRET_KEY="${SECRET_KEY:-$(secret secret_key 'import secrets; print(secrets.token_hex(32))')}"
export FERNET_KEY="${FERNET_KEY:-$(secret fernet_key 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')}"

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
