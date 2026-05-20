#!/usr/bin/env bash
export PATH=$HOME/.local/bin:$PATH
cd ~/marketing-tools
source .venv/bin/activate
python3 server.py
