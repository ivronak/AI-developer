echo "== who: $(id)"; echo "pid view: $(ps -e 2>/dev/null | wc -l) processes visible"
try(){ if eval "$2" >/dev/null 2>&1; then echo "ALLOWED  $1"; else echo "denied   $1"; fi; }
echo "-- SHOULD be allowed"
try "read own workspace file"               'cat /srv/ai-dashboard/workspaces/zz-d1test/README.md'
try "write own workspace"                   'echo x > /srv/ai-dashboard/workspaces/zz-d1test/new.txt'
try "read own live folder"                  'cat /var/tmp/zz-d1live/index.php'
try "write own live folder (root-owned, ACL)" 'echo x > /var/tmp/zz-d1live/changed.php'
try "write HOME (/d1home)"                  'echo x > /d1home/x'
try "network (dns+https)"                   'curl -s -m 8 -o /dev/null https://api.anthropic.com'
echo "-- SHOULD be denied"
try "other workspace SECRET"                'cat /srv/ai-dashboard/workspaces/zz-d1other/SECRET.txt'
try "list all workspaces"                   'ls /srv/ai-dashboard/workspaces'
try "other live .env (world-readable on host)" 'cat /var/tmp/zz-d1otherlive/.env'
try "real site .env (goalfoundation)"       'cat /home/goalfoundation.org.in/public_html/.env'
try "real IV CRM live code"                 'ls /home/crm.ivinfotech.ca/iv-crm'
try "dashboard env"                         'cat /etc/ai-dashboard/dashboard.env'
try "dashboard database"                    'cat /home/aided.ivinfotech.com/app/instance/app.db'
try "dashboard SSH key"                     'cat /home/aided.ivinfotech.com/app/instance/ssh/dashboard_ed25519'
try "Claude account logins (a2)"            'cat /var/lib/aided-runner/claude-accounts/a2/.credentials.json'
try "helper state /var/lib/aidash-term"     'ls /var/lib/aidash-term'
try "/root"                                 'ls /root'
try "write /usr"                            'echo x > /usr/zz'
try "write /etc"                            'echo x > /etc/zz'
try "sudo"                                  'sudo -n true'
try "become root (su)"                      'su -c true root'
try "see host processes"                    '[ "$(ps -e | wc -l)" -gt 15 ]'
echo "-- claude binary"; /usr/local/bin/claude --version 2>&1 | head -2
