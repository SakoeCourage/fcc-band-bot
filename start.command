#!/bin/zsh
set -e
cd "${0:A:h}"
umask 077
exec /usr/bin/caffeinate -i .venv/bin/python -u bot.py
