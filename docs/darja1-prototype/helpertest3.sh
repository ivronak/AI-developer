echo "1) before project-add:"; crm show 2>&1 | tail -1 | cut -c1-90
echo "2) project-add (copy db):"; crm project-add --name "ZZ Room Project Two" --start-date 2026-12-21 --estimate-hr 5 --tech Laravel | cut -c1-110
echo "3) now, in the SAME session, the project is linked: crm show works:"; crm show | python3 -c "import sys,json; d=json.load(sys.stdin); print('  ', d['project']['name'], d['project']['code'], 'entries:', len(d['backups']))"
echo "4) and the project can get a backup entry right away (no entry of its own server yet? clones one from another project):"; crm backup-add --id bk_zz_two --label "Two" --what FILES --server 200.97.162.57 --source-path /home/zz2/public_html | cut -c1-90
echo "5) project-add again for the now linked project (must be refused):"; crm project-add --name "Another" --start-date 2026-12-21 | cut -c1-100
