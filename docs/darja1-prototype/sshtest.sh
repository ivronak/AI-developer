which ssh; echo "1) ssh by alias:"; ssh vps2 'echo "host=$(hostname) user=$(id -un)"'
echo "2) ssh by user@ip:"; ssh root@187.127.130.116 'echo ok-by-ip'
echo "3) exit code is passed back (expect 7):"; ssh vps2 'exit 7'; echo "   got $?"
echo "4) stdin pipe, 100000 random bytes (expect 100000):"; head -c 100000 /dev/urandom | ssh vps2 'wc -c'
echo "5) scp PULL of a small read-only file:"; scp -q vps2:/etc/hostname /d1home/pulled-hostname 2>&1 | head -2; echo "   got: $(cat /d1home/pulled-hostname 2>&1)"
echo "6) rsync PULL (read-only):"; rsync -e ssh vps2:/etc/hostname /d1home/pulled2 2>&1 | head -2; echo "   got: $(cat /d1home/pulled2 2>&1)"
echo "7) REFUSED: other server / IV Live VPS / forwards / identity / proxy / no command:"
for a in "2.25.241.241 id" "root@200.97.162.57 id" "-L 1:localhost:22 vps2 id" "-i /root/x vps2 id" "-o ProxyCommand=id vps2 id" "-o StrictHostKeyChecking=no vps2 id" "vps2"; do printf '   %-42s -> ' "ssh $a"; ssh $a 2>&1 | head -1; done
echo "8) the REAL ssh binary has no key (must fail):"; /usr/bin/ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=8 root@187.127.130.116 id 2>&1 | head -1
echo "9) key / known_hosts visible in the room?"; ls /home/aided.ivinfotech.com 2>&1 | head -1; ls -A /d1home | grep -ci "ssh"; echo "   (0 = no .ssh in the room)"
