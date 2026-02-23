#!/bin/bash
source ~/.zshrc 2>/dev/null
cd "$(dirname "$0")"
exec python3 app.py
