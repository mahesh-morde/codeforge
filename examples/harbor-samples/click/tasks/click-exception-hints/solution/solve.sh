#!/bin/bash
set -euo pipefail

cd /app
if ! git apply --whitespace=nowarn /solution/reference.patch; then
  patch -p1 --forward --batch < /solution/reference.patch
fi
