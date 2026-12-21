echo "A) site-ensure with its own address (passes to the helper):"; python3 /usr/local/sbin/aidash-term site-ensure zz-d1test.beta.ivinfotech.com --php 8.3
echo "B) app-change with its own slug (passes through):"; python3 /usr/local/sbin/aidash-term app-change zz-d1test preview/map FlutterAppCode --api zz-d1test.beta.ivinfotech.com --backend preview "what changed"
echo "C) app-change-clear:"; python3 /usr/local/sbin/aidash-term app-change-clear zz-d1test
echo "D) crm show when the project is NOT linked yet (must say so):"; crm show 2>&1 | tail -1
echo "E) crm project-add for a not-yet-linked project (the copy DB):"; crm project-add --name "ZZ Room Project" --start-date 2026-12-21 --estimate-hr 5 --tech Laravel --team "Hardik Vaghela" | cut -c1-200
echo "F) the same name again (must say link it):"; crm project-add --name "zz room project" --start-date 2026-12-21 2>&1 | cut -c1-140
echo "G) crm backup-run when not linked (must be refused):"; crm backup-run bk_ivcrm_dbtest 2>&1 | head -1
