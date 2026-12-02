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
#   3. the address remembered from the last adb lookup under the same name,
#      announced on stderr because a DHCP address can have changed since
#   4. with $UNOQ_SERIAL set and nothing remembered under it: the address
#      remembered without $UNOQ_SERIAL, unless that entry says it was read from
#      another board, and announced on stderr as what it is (issue #67)
# With none of them it exits 2 and says what to set.
#
# Key-only: BatchMode never prompts for a password. Install your public key in
# ~arduino/.ssh/authorized_keys on the board first.
#
# The remembered address and the board's host key are both kept per board,
# under $UNOQ_SERIAL (or "default" when it is not set), so a second board never
# inherits the first one's address or key. The host key is recorded under that
# name on first contact and checked from then on, whatever address the board
# has; a board that answers with a different key is refused.
#
# A remembered entry is the address on its first line and, on its second, the
# adb serial of the board it was read from: $UNOQ_SERIAL, or what
# `adb get-serialno` said. An entry written before the serial was kept has one
# line and does not say which board it is. That second line is what lets an
# address remembered without $UNOQ_SERIAL serve a later call that names the
# board (4 above); the host key is still the one kept under the name asked for.
set -eu

user=${UNOQ_USER:-arduino}
unit=${UNOQ_SERIAL:-default}
dir=${XDG_CACHE_HOME:-$HOME/.cache}/edge-efficiency-lab
cache=$dir/unoq-host-$unit

# Sets $host and $from to the address and the serial in the entry $1; both empty when there is no such entry.
entry() {
    host='' from=''
    [ -r "$1" ] || return 0
    { read -r host || :; read -r from || :; } < "$1"
}

host=${UNOQ_HOST:-} from='' why=''
if [ -z "$host" ] && command -v adb >/dev/null 2>&1; then
    # Every adb call here gets no stdin: `adb shell` reads ours, and ssh below must receive it whole (issue #120).
    host=$(adb ${UNOQ_SERIAL:+-s "$UNOQ_SERIAL"} shell 'ip -4 -o addr show wlan0' 2>/dev/null </dev/null |
        awk '{ split($4, a, "/"); print a[1]; exit }')
    if [ -n "$host" ]; then
        # Without -s adb answers only when one device is attached, so the serial it names is the board just read.
        from=${UNOQ_SERIAL:-$(adb get-serialno 2>/dev/null </dev/null | awk 'NF == 1 && $1 != "unknown" { s = $1 } END { if (NR == 1) print s }')}
        mkdir -p "$dir"
        printf '%s\n' "$host" ${from:+"$from"} > "$cache"
    fi
fi
if [ -z "$host" ]; then
    entry "$cache"
    if [ -n "$host" ]; then
        echo "unoq-ssh: using the remembered address $host (set UNOQ_HOST if the board has moved)" >&2
    fi
fi
if [ -z "$host" ] && [ -n "${UNOQ_SERIAL:-}" ]; then
    entry "$dir/unoq-host-default"
    if [ -n "$host" ] && [ -n "$from" ] && [ "$from" != "$UNOQ_SERIAL" ]; then
        why=" The address remembered without UNOQ_SERIAL was read from board $from, not $UNOQ_SERIAL, and is not used."
        host=''
    elif [ -n "$host" ]; then
        said="which was read from this board (set UNOQ_HOST if the board has moved)"
        [ -n "$from" ] || said="in an entry that does not say which board it was read from (set UNOQ_HOST if it is another board's, or the board has moved)"
        echo "unoq-ssh: nothing is remembered under UNOQ_SERIAL=$UNOQ_SERIAL; using the address $host remembered without UNOQ_SERIAL, $said" >&2
    fi
fi
if [ -z "$host" ]; then
    if [ -z "${UNOQ_SERIAL:-}" ]; then
        for f in "$dir"/unoq-host-*; do
            entry "$f"  # only a serial's entry that holds an address is worth naming; $cache has just been found empty
            if [ -n "$host" ] && [ "$f" != "$cache" ]; then
                why="$why${why:+ or }${f##*/unoq-host-}"
            fi
        done
        why=${why:+" An address is remembered under a serial: set UNOQ_SERIAL to $why to use it."}
    fi
    echo "unoq-ssh: no address for the board. Set UNOQ_HOST to its address, or attach it by USB so adb can read its wlan0 address. None is remembered in $cache.$why" >&2
    exit 2
fi

exec ssh -o BatchMode=yes -o ConnectTimeout=8 \
    -o HostKeyAlias="unoq-$unit" -o StrictHostKeyChecking=accept-new \
    "$user@$host" "$@"
