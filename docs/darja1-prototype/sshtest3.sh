echo "5) scp PULL (read-only):"; scp -q vps2:/etc/hostname /d1home/pulled-hostname 2>&1 | head -2; echo "   got: $(cat /d1home/pulled-hostname 2>&1)"
echo "5b) scp with a wrong server (must be refused):"; scp -q 2.25.241.241:/etc/hostname /d1home/x 2>&1 | head -2; ls /d1home/x 2>&1 | head -1
echo "5c) sftp batch, read-only listing:"; printf 'ls /etc/hostname\n' | sftp -q -b - vps2 2>&1 | head -3
