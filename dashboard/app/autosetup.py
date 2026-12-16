"""Connect a project to a server by itself (owner, 2026-12-16): the owner only picks the VPS.

One READ-ONLY look at the server lists the websites on it (CyberPanel `/home/<domain>/public_html`, Hostinger `~/domains/<domain>/public_html`,
`/var/www`, and a folder named like the repo) with each site's git origin, stack and database NAME (never a password: only DB_CONNECTION /
DB_DATABASE of a .env or DB_NAME of a wp-config.php are read). The sites are ranked against the project (git origin == the project's repo is
the strongest sign, then a folder / site name that equals the repo or project name). A single confident match is saved without asking;
anything less becomes a pick list. Saving only writes the dashboard's own database (live + beta rows, address, folder, database, engine,
tech): nothing on any server is changed. A site that another project already uses is never offered for this one."""
import os
import re
import shlex

from app import deploy, gitcheck, remote
from app.clock import now
from app.extensions import db
from app.models import Environment, Project

DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{1,188})[a-z0-9]$")
SKIP_DOMAINS = {"cyberpanel", "docker", "vmail", "html"}
TECH_FROM_STACK = {"Laravel": "Laravel", "WordPress": "WordPress", "Flutter": "Flutter", "Python": "Python", "Node": "Node", "PHP": "PHP", "HTML": "HTML"}

SCRIPT = r"""repo=@REPO@
rus="${repo//-/_}"
seen=" "
emit() {
  domain="$1"; root="$2"
  [ -d "$root" ] || return
  case "$seen" in *" $root "*) return;; esac
  seen="$seen$root "
  stack=""
  [ -f "$root/artisan" ] && stack=Laravel
  [ -z "$stack" ] && [ -f "$root/wp-config.php" ] && stack=WordPress
  [ -z "$stack" ] && [ -f "$root/pubspec.yaml" ] && stack=Flutter
  [ -z "$stack" ] && { [ -f "$root/manage.py" ] || [ -f "$root/requirements.txt" ]; } && stack=Python
  [ -z "$stack" ] && [ -f "$root/package.json" ] && stack=Node
  [ -z "$stack" ] && { [ -f "$root/composer.json" ] || [ -f "$root/index.php" ]; } && stack=PHP
  [ -z "$stack" ] && [ -f "$root/index.html" ] && stack=HTML
  git=""
  if [ -e "$root/.git" ]; then git=$(git -c safe.directory='*' -C "$root" config --get remote.origin.url 2>/dev/null | head -1 | sed -E 's#(://)[^/@]*@#\1#'); fi
  engine=""; name=""
  if [ -f "$root/.env" ]; then
    engine=$(grep -E '^DB_CONNECTION=' "$root/.env" | head -1 | cut -d= -f2- | tr -d "\"' \r")
    name=$(grep -E '^DB_DATABASE=' "$root/.env" | head -1 | cut -d= -f2- | tr -d "\"' \r")
  elif [ -f "$root/wp-config.php" ]; then
    engine=mysql
    name=$(sed -n "s/.*define( *['\"]DB_NAME['\"] *, *['\"]\([^'\"]*\)['\"].*/\1/p" "$root/wp-config.php" | head -1)
  fi
  printf 'SITE\t%s\t%s\t%s\t%s\t%s\t%s\n' "$domain" "$root" "$git" "$stack" "$engine" "$name"
}
for r in /home/*/public_html /home/*/domains/*/public_html "$HOME"/domains/*/public_html /var/www/*/public_html; do
  [ -d "$r" ] || continue
  d=$(basename "$(dirname "$r")")
  case "$d" in domains) continue;; esac
  case "$d" in *.beta.*|*.beta[0-9].*) continue;; esac
  emit "$d" "$r"
done
if [ -n "$repo" ]; then
  for r in /home/*/"$repo" /home/*/"$rus"; do
    [ -d "$r" ] || continue
    emit "$(basename "$(dirname "$r")")" "$r"
  done
fi
exit 0
"""


def script(repo_name):
    """The read-only script; the repo name only goes in when it is a plain name."""
    safe = repo_name if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo_name or "") else ""
    return SCRIPT.replace("@REPO@", shlex.quote(safe))


def parse_sites(out):
    """The script's SITE lines → [{domain, path, git, stack, engine, db}]; every value is checked, anything odd is dropped."""
    sites = []
    for line in (out or "").splitlines():
        parts = line.split("\t")
        if len(parts) != 7 or parts[0] != "SITE":
            continue
        _, domain, path, git, stack, engine, name = [x.strip() for x in parts]
        domain = domain.lower()
        if not DOMAIN_RE.match(domain) or domain in SKIP_DOMAINS:
            continue
        found = deploy.parse_detect(f"PATH={path}\nENGINE={engine}\nDB={name}\n")       # validates the path, the database name and the engine
        if found is None:
            continue
        sites.append({"domain": domain, "path": found["path"], "git": gitcheck.repo_slug(git),
                      "stack": stack if stack in TECH_FROM_STACK else "", "engine": found["engine"], "db": found["db"]})
    return sites


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _used_elsewhere(project, server, site):
    """Name of another project whose live site is this folder or this address on this server, else ''."""
    for e in Environment.query.filter_by(kind="live").all():
        if e.project_id == project.id:
            continue
        same_dir = e.server_id == server.id and e.deploy_path and e.deploy_path.rstrip("/") == site["path"]
        same_url = (e.url or "").split("//")[-1].split("/")[0].lower().removeprefix("www.") == site["domain"].removeprefix("www.")
        if same_dir or same_url:
            return e.project.name
    return ""


def rank(project, server, sites):
    """Sites with `score`, `why` and `taken` added, best first. 100 = its git origin is this project's repo; 90 = the folder is named like
    the repo; 80 = the site name is the repo / project name; 40 = similar. A site with another repo's origin, or one another project uses, scores 0."""
    repo = (project.github_repo or "").lower()
    rname, pname = _norm(repo.split("/")[-1]), _norm(project.name)
    out = []
    for s in sites:
        stem, folder = _norm(s["domain"].split(".")[0]), _norm(os.path.basename(s["path"]))
        score, why = 0, ""
        if s["git"] and s["git"] == repo:
            score, why = 100, "its code already comes from this GitHub repo"
        elif s["git"] and s["git"] != repo:
            why = f"its code comes from another repo ({s['git']})"
        elif folder and folder == rname:
            score, why = 90, "the folder is named like the repo"
        elif stem and stem in (rname, pname):
            score, why = 80, "the site name matches the project"
        elif len(stem) >= 5 and rname and (stem in rname or rname in stem):
            score, why = 40, "the name looks similar"
        taken = _used_elsewhere(project, server, s)
        if taken:
            score, why = 0, f"already used by the project {taken}"
        out.append(dict(s, score=score, why=why, taken=taken))
    out.sort(key=lambda s: (-s["score"], bool(s["taken"]), bool(s["git"]), s["domain"]))      # unknown sites first, those with another repo or another project last
    return out


def find(project, server):
    """Look at `server` and rank its sites for `project`. -> {sites, best, confident}. Raises remote.RemoteError when the server can't be reached."""
    repo_name = (project.github_repo or "").split("/")[-1]
    code, out = remote.run(server, script(repo_name), timeout=90)
    ranked = rank(project, server, parse_sites(out))
    strong = [s for s in ranked if s["score"] >= 80]
    return {"sites": ranked, "best": strong[0] if len(strong) == 1 else None, "confident": len(strong) == 1}


def apply(project, server, site):
    """Save the chosen site into the project (the dashboard's own database only). Live and beta rows are created when missing."""
    from app.betas import names
    live, beta = project.env("live"), project.env("beta")
    beta_host = names(project, server=server)["host"] if beta is None else ""          # before any new row exists: a query would flush a row without its address
    if live is None:
        live = Environment(kind="live", branch=project.default_branch or "main", url="https://" + site["domain"])
        project.environments.append(live)
    if beta is None:
        project.environments.append(Environment(kind="beta", branch="beta", url="https://" + beta_host))
    live.url = "https://" + site["domain"]
    live.server_id, live.server_host = server.id, server.name
    live.deploy_path = site["path"]
    live.db_name = site["db"] or live.db_name
    if site["git"]:
        live.git_origin, live.git_checked_at = site["git"], now()
    project.host_type = "vps"
    if site["engine"]:
        project.db_engine = site["engine"]
    if not project.tech_stack and site["stack"]:
        project.tech_stack = [TECH_FROM_STACK[site["stack"]]]
    project.needs_setup = False
    return live


def summary(site):
    """What the page shows about a site (no internal fields)."""
    return {k: site.get(k) for k in ("domain", "path", "stack", "engine", "db", "git", "score", "why", "taken")}
