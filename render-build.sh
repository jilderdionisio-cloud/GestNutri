#!/usr/bin/env bash
set -o errexit
cd frontend
npm ci
npm run build
cd ../backend
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
# Crea el usuario inicial si se definieron las variables y aún no existe.
if [ -n "$DJANGO_SUPERUSER_USERNAME" ]; then
  python manage.py createsuperuser --noinput || echo "El usuario inicial ya existe."
fi
