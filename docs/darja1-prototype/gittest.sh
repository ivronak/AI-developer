cd /srv/ai-dashboard/workspaces/zz-d1test
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=url.http://127.0.0.1:19001/.insteadOf GIT_CONFIG_VALUE_0=https://github.com/ GIT_CONFIG_KEY_1=safe.directory GIT_CONFIG_VALUE_1='*'
R=ivronak/AI-developer
echo "1) ls-remote of its OWN repo (allowed):";  git ls-remote https://github.com/$R.git HEAD 2>&1 | cut -c1-60 | head -2
echo "2) ls-remote of ANOTHER repo (must be refused):"; git ls-remote https://github.com/ivronak/iv-vision-crm.git HEAD 2>&1 | head -2
echo "3) plain curl to the broker, a non-git path (must be refused):"; curl -s -m 5 -o /dev/null -w "   http=%{http_code}\n" http://127.0.0.1:19001/api/v3/user
echo "4) shallow clone of its own repo (allowed):"; rm -rf /d1home/c1 2>/dev/null; git clone -q --depth 1 https://github.com/$R.git /d1home/c1 2>&1 | head -2; ls /d1home/c1 | head -4 | tr '\n' ' '; echo
echo "5) push that DELETES a branch (must be refused by the broker):"; cd /d1home/c1 && git push origin :refs/heads/zz-d1-not-real 2>&1 | head -3
echo "6) no token anywhere in the room:"; grep -rl "ghp_" /d1home /srv /etc 2>/dev/null | head -2; echo "   (none listed = good)"
