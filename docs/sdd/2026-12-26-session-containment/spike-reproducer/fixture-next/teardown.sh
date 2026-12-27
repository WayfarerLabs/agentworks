#!/bin/sh
set -eu
umask 077
prefix=$1
expected_boot=$2
case "$prefix" in
    sc-????????) ;;
    *) exit 2 ;;
esac
case "${prefix#sc-}" in
    *[!a-f0-9]*) exit 2 ;;
esac
[ "$(id -u)" -eq 0 ]
[ "$(cat /proc/sys/kernel/random/boot_id)" = "$expected_boot" ]
[ "$(hostname)" = "$prefix" ]
units=$(/usr/bin/systemctl list-units --all --no-legend --plain "$prefix-*.service" "$prefix-*.scope")
if [ -n "$units" ]; then
    printf 'Remaining loaded units:\n%s\n' "$units" >&2
    exit 4
fi
groups=$(find /sys/fs/cgroup -type d -name "$prefix-*")
if [ -n "$groups" ]; then
    printf 'Remaining cgroups:\n%s\n' "$groups" >&2
    exit 4
fi
if account=$(getent passwd "$prefix"); then
    uid=$(printf '%s\n' "$account" | /usr/bin/cut -d: -f3)
    # ps returns one when no processes matched. Treat further errors as unknown.
    status=0
    pids=$(/usr/bin/ps -o pid= -u "$uid") || status=$?
    [ "$status" -eq 1 ] && [ -z "$pids" ]
    /usr/sbin/userdel --remove "$prefix"
fi
if getent passwd "$prefix" || getent group "$prefix"; then
    exit 3
fi
rm -rf -- "/opt/$prefix" "/run/$prefix" "/home/agentworks/$prefix-upload"
[ ! -e "/opt/$prefix" ] && [ ! -e "/run/$prefix" ] && [ ! -e "/home/$prefix" ]
[ ! -e "/home/agentworks/$prefix-upload" ]
printf '%s\n' 'Owned fixture account, workload groups, sockets and staged files are absent.'
