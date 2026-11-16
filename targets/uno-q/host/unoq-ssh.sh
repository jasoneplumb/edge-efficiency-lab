#!/bin/sh
# Open an SSH session on the UNO Q, or run one command there.
#
#   targets/uno-q/host/unoq-ssh.sh                 # interactive shell
#   targets/uno-q/host/unoq-ssh.sh uname -a        # one command
#   UNOQ_HOST=192.168.1.50 targets/uno-q/host/unoq-ssh.sh
#
# Why SSH and not adb (issue #27): the board's USB device port does not come
# back after a suspend, so adb is lost until a reboot. SSH over Wi-Fi answered
# again after an s2idle resume (docs/VALIDATION.md).
#
# The board's address comes from DHCP and it does not answer to an mDNS name
# (avahi is not running on the image measured), so the address is found in this
# order:
#   1. $UNOQ_HOST, used as given and never remembered
#   2. adb, when the board is on USB: the address of its wlan0, read from the
#      board itself and then remembered
#      ($UNOQ_SERIAL picks the board when more than one device is attached)
#   3. the address remembered from the last adb lookup, announced on stderr
#      because a DHCP address can have changed since
#
# Key-only: BatchMode never prompts for a password. Install your public key in
# ~arduino/.ssh/authorized_keys on the board first.
#
# The remembered address and the board's host key are both kept per board,
# under $UNOQ_SERIAL (or "default" when it is not set), so a second board never
# inherits the first one's address or key. The host key is recorded under that
# name on first contact and checked from then on, whatever address the board
# has; a board that answers with a different key is refused.
set -eu

user=${UNOQ_USER:-arduino}
unit=${UNOQ_SERIAL:-default}
cache=${XDG_CACHE_HOME:-$HOME/.cache}/edge-efficiency-lab/unoq-host-$unit

host=${UNOQ_HOST:-}
if [ -z "$host" ] && command -v adb >/dev/null 2>&1; then
    host=$(adb ${UNOQ_SERIAL:+-s "$UNOQ_SERIAL"} shell 'ip -4 -o addr show wlan0' 2>/dev/null |
        awk '{ split($4, a, "/"); print a[1]; exit }')
    if [ -n "$host" ]; then
        mkdir -p "$(dirname "$cache")"
        printf '%s\n' "$host" > "$cache"
    fi
fi
if [ -z "$host" ] && [ -r "$cache" ]; then
    host=$(cat "$cache")
    echo "unoq-ssh: using the remembered address $host (set UNOQ_HOST if the board has moved)" >&2
fi
if [ -z "$host" ]; then
    echo "unoq-ssh: no address for the board. Set UNOQ_HOST, or attach it by USB so adb can read its wlan0 address." >&2
    exit 2
fi

exec ssh -o BatchMode=yes -o ConnectTimeout=8 \
    -o HostKeyAlias="unoq-$unit" -o StrictHostKeyChecking=accept-new \
    "$user@$host" "$@"
