#!/usr/bin/env bash
set -e

cd aura
python manage.py collectstatic --noinput
python manage.py migrate