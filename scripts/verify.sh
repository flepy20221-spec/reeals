#!/bin/sh
set -eu
node --check dist/app.js
python3 -m unittest discover -s tests -v
