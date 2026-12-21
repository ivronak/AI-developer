#!/bin/bash
# PROTOTYPE launcher: run a command as d1-test inside a bwrap room that shows ONLY its workspace + live folder.
# usage: d1-run.sh WORKSPACE_DIR LIVE_DIR command...
W="$1"; L="$2"; shift 2
dirs=()
for P in "$W" "$L"; do                       # every parent of the two bound folders is made world-traversable (bwrap's own default is 0700 root)
  cur=""; IFS=/ read -ra parts <<< "${P#/}"
  for ((i=0; i<${#parts[@]}-1; i++)); do cur="$cur/${parts[$i]}"; dirs+=(--perms 0755 --dir "$cur"); done
done
exec bwrap --die-with-parent --new-session --unshare-pid --unshare-ipc --unshare-uts --cap-drop ALL --cap-add CAP_SETUID --cap-add CAP_SETGID \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc /etc --tmpfs /etc/ai-dashboard --tmpfs /etc/letsencrypt --tmpfs /etc/cyberpanel --tmpfs /etc/sudoers.d \
  --tmpfs /home --tmpfs /srv --tmpfs /root --tmpfs /var/lib --tmpfs /var/tmp --perms 1777 --tmpfs /tmp --tmpfs /run --tmpfs /mnt --tmpfs /opt \
  --proc /proc --dev /dev \
  "${dirs[@]}" \
  --bind /var/lib/d1/d1-test /d1home \
  ${D1_CRED:+--bind "$D1_CRED" /d1home/.claude/.credentials.json} \
  --bind "$W" "$W" --bind "$L" "$L" \
  ${D1_CHAT:+--perms 0755 --dir /var/lib/aidash-term --bind "$D1_CHAT" /var/lib/aidash-term/chat-7684 --ro-bind "$D1_CHAT/decide" /var/lib/aidash-term/chat-7684/decide} \
  ${D1_RUN:+--bind "$D1_RUN" /d1run} \
  --setenv HOME /d1home --setenv USER d1-test --setenv SHELL /bin/bash --setenv LANG C.UTF-8 --setenv CLAUDE_CONFIG_DIR /d1home/.claude --setenv TERM xterm-256color \
  setpriv --reuid=d1-test --regid=d1-test --clear-groups --bounding-set=-all --inh-caps=-all --no-new-privs sh -c 'cd "$0" && exec "$@"' "$W" "$@"
