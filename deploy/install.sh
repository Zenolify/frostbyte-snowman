#!/bin/sh
set -eu
umask 077
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$repo" != "$HOME/frostbyte-snowman" ]; then
  echo 'Clone the repo into ~/frostbyte-snowman before installing the service.' >&2
  exit 1
fi
config="$HOME/.config/frostbyte"
mkdir -p "$config" "$HOME/.config/systemd/user"
python3 - "$config/station.env" <<'PY'
from pathlib import Path
import secrets
import sys
try:
    f = Path(sys.argv[1]).open("x")
except FileExistsError:
    pass
else:
    with f:
        for name in ("FROSTBYTE_OPERATOR_KEY", "FROSTBYTE_DIARY_KEY"):
            print(f"{name}={secrets.token_urlsafe(32)}", file=f)
        print("FROSTBYTE_DIARY=local", file=f)
PY
install -m 0644 "$repo/deploy/frostbyte.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable frostbyte.service
systemctl --user restart frostbyte.service
