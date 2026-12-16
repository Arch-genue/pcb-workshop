#!/bin/sh
set -eu
exec /usr/bin/python3 "$(dirname "$0")/main.py" "$@"
