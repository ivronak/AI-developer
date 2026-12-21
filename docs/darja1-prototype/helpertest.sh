echo "1) runbook-style preview (real helper, own slug):"; python3 /usr/local/sbin/aidash-term preview zz-d1test https://zz-d1test.beta.ivinfotech.com/login "look at the login form"; echo "   exit $?"
echo "2) preview-clear:"; python3 /usr/local/sbin/aidash-term preview-clear zz-d1test; echo "   exit $?"
echo "3) another project's slug / address (must be refused):"
python3 /usr/local/sbin/aidash-term preview iv-vision-crm https://x.beta.ivinfotech.com/ 2>&1 | head -1
python3 /usr/local/sbin/aidash-term site-ensure goalfoundation-abc.beta.ivinfotech.com 2>&1 | head -1
echo "4) other root-helper commands (must be refused):"; python3 /usr/local/sbin/aidash-term chat-send 7681 hi 2>&1 | head -1; python3 /usr/local/sbin/aidash-term allow 1.2.3.4 2>&1 | head -1
echo "5) crm show:"; crm show | python3 -c "import sys,json; d=json.load(sys.stdin); print('  ',d['project']['name'], [e['id'] for e in d['backups']])"
echo "6) crm backup-add (pinned to the project's server):"; crm backup-add --id bk_zz_room --label "Room test" --what FILES --server 200.97.162.57 --source-path /home/zz/public_html --retain 2; echo "   exit $?"
echo "7) crm backup-add for a foreign server (must be refused):"; crm backup-add --id bk_zz_bad --label x --what FILES --server 9.9.9.9 --source-path /x; echo "   exit $?"
echo "8) smuggling another project id (must not take effect):"; crm backup-add --crm-id p_a404ef --id bk_zz_smug --label x --what FILES --server 200.97.162.57 --source-path /x 2>&1 | tail -1 | cut -c1-120
echo "9) crm backup-delete:"; crm backup-delete --id bk_zz_room; echo "   exit $?"
echo "10) crm project-add (copy db):"; crm project-add --name "ZZ Room Project" --start-date 2026-12-21 --estimate-hr 5 --tech Laravel --team "Hardik Vaghela" | cut -c1-170
echo "11) the real helper is NOT usable around the shim: /usr/local/sbin/aidash-term is the shim, helper secrets/state hidden:"; head -c 60 /usr/local/sbin/aidash-term | head -2 | tail -1; ls /var/lib/aidash-term 2>&1 | head -1
