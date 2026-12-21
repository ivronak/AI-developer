import subprocess, json, sqlite3, hashlib, os, sys, glob
H="/var/lib/aidash-repo/docs/darja1-prototype/crm-helper.py"; PY="/home/crm.ivinfotech.ca/iv-crm/backend/venv/bin/python"; T="/var/tmp/zz-crmcopy"
env=dict(os.environ, SECRET_KEY="test", JWT_SECRET="test")
def run(crm_id, servers, *args):
    r=subprocess.run([PY,H,"--crm-dir",T+"/backend","--backup-dir",T+"/dbb","--actor","Test (Darja 1)","--crm-id",crm_id,"--servers",servers,*args],capture_output=True,text=True,env=env)
    try: return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: return {"ok":False,"error":"NO JSON: "+(r.stdout+r.stderr)[-300:]}
db=lambda: sqlite3.connect(T+"/backend/crm.db")
def h(pid): return hashlib.sha256(repr(db().execute("select * from projects where id=?",(pid,)).fetchone()).encode()).hexdigest()[:12]
res=[]
def chk(c,m): res.append(bool(c)); print(("PASS " if c else "FAIL ")+m)
SRV="200.97.162.57"
others={p:h(p) for (p,) in db().execute("select id from projects where id!='p_314cd2' limit 80")}
n0=db().execute("select count(*) from projects").fetchone()[0]
print("== backup-add")
r=run("p_314cd2",SRV,"backup-add","--id","bk_zz_test","--label","ZZ test code","--what","FILES","--server",SRV,"--source-path","/home/zz/public_html","--frequency","Manual","--retain","2","--exclude","vendor,node_modules","--notes","test entry")
chk(r.get("ok") and r.get("added")=="bk_zz_test", f"entry added {r.get('error','')}")
chk(r.get("local_copy") and os.path.exists(r["local_copy"]), "a local copy of the CRM database was made first")
d=json.loads(db().execute("select detail_json from projects where id='p_314cd2'").fetchone()[0]); e=[x for x in d["backups"] if x["id"]=="bk_zz_test"][0]
chk(e["connHost"]==SRV and e.get("connPassword") and e["host"]=="VPS_SSH" and e["sourcePath"]=="/home/zz/public_html" and e["retainCount"]==2 and e["status"] is None, "connection copied from an existing entry of the same server (password present, never printed)")
chk(d["activity"][0]["action"]=="Updated" and "ZZ test code" in d["activity"][0]["detail"] and d["activity"][0]["actorName"]=="Test (Darja 1)", "an activity-log row was added with the actor")
chk(len(d["backups"])==3, "the 2 existing entries are still there")
chk(all(h(p)==v for p,v in others.items()), f"{len(others)} OTHER projects are byte-identical")
print("== refusals")
chk("not one of" in run("p_314cd2",SRV,"backup-add","--id","bk_zz_b","--label","x","--what","FILES","--server","9.9.9.9","--source-path","/x").get("error",""), "a server that is not the project's own is refused")
chk("already exists" in run("p_314cd2",SRV,"backup-add","--id","bk_zz_test","--label","x","--what","FILES","--server",SRV,"--source-path","/x").get("error",""), "a duplicate id is refused")
chk("absolute" in run("p_314cd2",SRV,"backup-add","--id","bk_zz_c","--label","x","--what","FILES","--server",SRV,"--source-path","x/y").get("error",""), "a relative path is refused")
chk("not linked" in run("",SRV,"show").get("error","") or "not linked" in run("",SRV,"backup-add","--id","bk_zz_d","--label","x","--what","FILES","--server",SRV,"--source-path","/x").get("error",""), "no link = no entry work")
chk("not found" in run("p_nope",SRV,"show").get("error",""), "an unknown CRM id is refused")
chk("database backup needs" in run("p_314cd2",SRV,"backup-add","--id","bk_zz_e","--label","x","--what","DATABASE","--server",SRV).get("error",""), "a database backup without engine/path is refused")
print("== backup-update")
r=run("p_314cd2",SRV,"backup-update","--id","bk_zz_test","--frequency","Daily","--retain","4","--notes","changed")
d=json.loads(db().execute("select detail_json from projects where id='p_314cd2'").fetchone()[0]); e=[x for x in d["backups"] if x["id"]=="bk_zz_test"][0]
chk(r.get("ok") and e["frequency"]=="Daily" and e["retainCount"]==4 and e["notes"]=="changed" and e["connHost"]==SRV, "update changes only the given fields")
chk("frequency must" in run("p_314cd2",SRV,"backup-update","--id","bk_zz_test","--frequency","Hourly").get("error",""), "a bad frequency is refused")
chk("nothing to change" in run("p_314cd2",SRV,"backup-update","--id","bk_zz_test").get("error",""), "an empty update is refused")
chk("no such" in run("p_314cd2",SRV,"backup-update","--id","bk_nope","--retain","3").get("error",""), "an unknown entry is refused")
print("== backup-delete (the Allow card comes before this runs)")
r=run("p_314cd2",SRV,"backup-delete","--id","bk_zz_test"); d=json.loads(db().execute("select detail_json from projects where id='p_314cd2'").fetchone()[0])
chk(r.get("ok") and [x["id"] for x in d["backups"]]==["bk_ivcrm_dbtest","bk_ivcrm_fulltest"] and d["activity"][0]["action"]=="Deleted", "only that entry is gone, the activity row says Deleted")
chk(all(h(p)==v for p,v in others.items()), "still, other projects are byte-identical")
print("== project-add")
r=run("",SRV,"project-add","--name","ZZ Test Project","--description","test only","--start-date","2026-12-21","--estimate-hr","10","--tech","Laravel","--team","Hardik Vaghela")
chk(r.get("ok") and r["crm_id"].startswith("p_") and r["code"].startswith("PRJ-"), f"project added {r.get('crm_id')} {r.get('code')} {r.get('error','')}")
chk(db().execute("select count(*) from projects").fetchone()[0]==n0+1, "exactly one new row")
new=db().execute("select name,start_ms,est_hr,form_json from projects where id=?",(r.get("crm_id"),)).fetchone()
f=json.loads(new[3]); chk(new[0]=="ZZ Test Project" and new[2]==10 and any(t.get("technologyName")=="Laravel" for t in f.get("technologies",[])), "name, estimate and technology are in the row")
chk("already exists" in run("",SRV,"project-add","--name","zz test project","--start-date","2026-12-21").get("error",""), "the same name again is refused (link it instead)")
chk("already linked" in run("p_314cd2",SRV,"project-add","--name","Other","--start-date","2026-12-21").get("error",""), "a linked project cannot add another one")
chk("not in the CRM masters" in run("",SRV,"project-add","--name","ZZ Two","--start-date","2026-12-21","--tech","NoSuchTech").get("error",""), "an unknown technology is refused")
chk("matches 0" in run("",SRV,"project-add","--name","ZZ Three","--start-date","2026-12-21","--team","Nobody Here").get("error",""), "an unknown staff name is refused")
chk("YYYY" in run("",SRV,"project-add","--name","ZZ Four","--start-date","21/12/2026").get("error","") or "dates must" in run("",SRV,"project-add","--name","ZZ Four","--start-date","21/12/2026").get("error",""), "a bad date is refused")
chk(all(h(p)==v for p,v in others.items()), "after project-add the other projects are still byte-identical")
chk(len(glob.glob(T+"/dbb/ivcrm-*-before-darja1-*.gz"))>=4, f"{len(glob.glob(T+'/dbb/ivcrm-*.gz'))} gzip local copies exist, mode "+oct(os.stat(T+'/dbb').st_mode&0o777))
print(f"{sum(res)}/{len(res)} passed")
