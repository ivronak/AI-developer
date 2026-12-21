#!/bin/bash
# PROTOTYPE setup: throw-away user + folders (all names start with zz-d1 / d1-test). Nothing real is touched.
set -e
id d1-test >/dev/null 2>&1 || useradd -M -d /var/lib/d1/d1-test -s /sbin/nologin d1-test
mkdir -p /var/lib/d1/d1-test && chown d1-test:d1-test /var/lib/d1/d1-test && chmod 700 /var/lib/d1 /var/lib/d1/d1-test
W=/srv/ai-dashboard/workspaces
for n in zz-d1test zz-d1other; do mkdir -p $W/$n; chown aided5498:aided-ws $W/$n; chmod 2770 $W/$n; done
echo "workspace of the test project" > $W/zz-d1test/README.md
echo "OTHER PROJECT SECRET" > $W/zz-d1other/SECRET.txt; chown aided5498:aided-ws $W/zz-d1test/README.md $W/zz-d1other/SECRET.txt
# fake "live" folders, root-owned like IV CRM; the "other" one has a world-readable .env like the real sites
for n in zz-d1live zz-d1otherlive; do mkdir -p /var/tmp/$n; chown root:root /var/tmp/$n; chmod 755 /var/tmp/$n; done
echo "<?php echo 'live of test project';" > /var/tmp/zz-d1live/index.php
echo "DB_PASSWORD=OTHER-LIVE-SECRET" > /var/tmp/zz-d1otherlive/.env; chmod 644 /var/tmp/zz-d1otherlive/.env
# the ONLY rights the test user gets: ACL on its own workspace + its own live folder
setfacl -R -m u:d1-test:rwX $W/zz-d1test /var/tmp/zz-d1live
setfacl -R -d -m u:d1-test:rwX $W/zz-d1test /var/tmp/zz-d1live
echo setup done; id d1-test; getfacl -p /var/tmp/zz-d1live | head -8
