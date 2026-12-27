#!/bin/sh
set -eu
umask 077
prefix=$1
expected_boot=$2
staging=$3
case "$prefix" in
    sc-????????) ;;
    *) exit 2 ;;
esac
case "${prefix#sc-}" in
    *[!a-f0-9]*) exit 2 ;;
esac
[ "$(id -u)" -eq 0 ]
[ "$(cat /proc/sys/kernel/random/boot_id)" = "$expected_boot" ]
[ "$(cat /proc/1/comm)" = systemd ]
[ "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs ]
[ "$(hostname)" = "$prefix" ]
[ "$staging" = "/home/agentworks/$prefix-upload" ]
[ ! -e "/opt/$prefix" ] && [ ! -e "/run/$prefix" ] && [ ! -e "/home/$prefix" ]
if getent passwd "$prefix" || getent group "$prefix"; then
    exit 3
fi
for executable in /usr/bin/python3 /usr/bin/tmux /usr/bin/setpriv /usr/bin/systemctl /usr/bin/systemd-run; do
    [ -x "$executable" ]
done
/usr/bin/systemctl show --property=SystemState --value
/usr/sbin/useradd --create-home --user-group --shell /bin/sh "$prefix"
/usr/bin/install -d -m 0755 -o root -g root "/opt/$prefix" "/run/$prefix" "/run/$prefix/r"
/usr/bin/install -d -m 0700 -o root -g root "/run/$prefix/e"
/usr/bin/install -m 0755 -o root -g root "$staging/workload.py" "$staging/guest.py" "/opt/$prefix/"
printf '"%s"\n' "$expected_boot" > "/run/$prefix/boot"
namei -l "/opt/$prefix/workload.py" "/run/$prefix/r" "/run/$prefix/e"
printf 'account '
getent passwd "$prefix"
printf 'group '
getent group "$prefix"
