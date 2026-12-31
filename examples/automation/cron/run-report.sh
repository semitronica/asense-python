#!/usr/bin/env bash
# Daily Asense report from a server you own (Linux or macOS).
#
# One-time setup:
#   python3 -m venv ~/asense-report/.venv
#   ~/asense-report/.venv/bin/pip install "git+https://github.com/semitronica/asense-python.git"
#   cp asense_report.py run-report.sh ~/asense-report/
#   cp asense-report.env.example ~/asense-report/asense-report.env   # then edit it
#   chmod 600 ~/asense-report/asense-report.env
# crontab -e:
#   5 6 * * * $HOME/asense-report/run-report.sh >> $HOME/asense-report/report.log 2>&1
set -euo pipefail
cd "$(dirname "$0")"
set -a
. ./asense-report.env
set +a
exec ./.venv/bin/python asense_report.py "$@"
