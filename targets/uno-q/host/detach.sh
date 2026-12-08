#!/bin/sh
# Power the UNO Q down cleanly, so that it can be unplugged (issue #150).
#
#   targets/uno-q/host/detach.sh
#   UNOQ_HOST=192.0.2.50 targets/uno-q/host/detach.sh
#
# The board is reached through host/unoq-ssh.sh, which finds its address (and
# reads UNOQ_HOST, UNOQ_SERIAL and UNOQ_USER) as it always does.
#
# The arduino user has no passwordless sudo, so `systemctl poweroff` over SSH
# fails with "Interactive authentication required". The image's own
# python-apps-base container runs as root with the host's PID namespace, and
# nsenter into PID 1 asks systemd itself to power off: a clean shutdown, as
# `poweroff` at the console would be (docs/VALIDATION.md, #150).
# $UNOQ_ROOT_IMAGE names another image already on the board.
#
# The board closes the connection as it shuts down, so ssh's exit 255 is what
# success looks like. The script then waits, up to $DETACH_WAIT seconds (60 by
# default), until the board no longer answers over SSH, and only then says it
# is safe to unplug. Exit 0 then; 1 if the command failed or the board still
# answers; 2 if the board did not answer to begin with, when nothing is sent.
set -eu

ssh_to_board=$(dirname "$0")/unoq-ssh.sh
image=${UNOQ_ROOT_IMAGE:-ghcr.io/arduino/app-bricks/python-apps-base:0.5.0}
wait_for=${DETACH_WAIT:-60}

if ! "$ssh_to_board" true; then
    echo "detach: the board does not answer over SSH, so nothing was sent; it may already be off" >&2
    exit 2
fi

status=0
"$ssh_to_board" "sync; docker run --rm --privileged --pid=host --user 0:0 --entrypoint nsenter $image -t 1 -m -u -i -n -- systemctl poweroff" || status=$?
case $status in
0 | 255) ;;
*)
    echo "detach: the power-off command failed (exit $status); the board is still on" >&2
    exit 1
    ;;
esac

waited=0
while [ "$waited" -lt "$wait_for" ]; do
    if ! "$ssh_to_board" true 2>/dev/null; then
        echo "detach: the board no longer answers. Wait for its LEDs to go out, then unplug it."
        exit 0
    fi
    sleep 1
    waited=$((waited + 1))
done
echo "detach: the board still answers after ${wait_for} s; do not unplug it" >&2
exit 1
