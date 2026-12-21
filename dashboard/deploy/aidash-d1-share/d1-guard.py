#!/usr/bin/env python3
"""Darja 1 guard hook (PROTOTYPE, not installed): a Claude Code PreToolUse hook that runs inside the room.

For a Bash command that can DESTROY data it answers permissionDecision "ask": Claude Code then shows its normal Allow / Deny prompt, which the
project's shared chat shows as a card (the employee or the owner presses Allow, whoever does it, it is allowed; the room cannot press it itself,
because the decide/ folder is read-only there). Normal work (a migration that deletes nothing, a small UPDATE ... WHERE, git, files in the workspace)
is not touched. A harmless text that only MENTIONS such a command (an echo of "drop table") also asks: a wrong card costs one tap, a missed delete costs data. It is a SAFETY NET against mistakes, not a wall: a command can be disguised (base64, a script file), so it complements the real
walls (the sandbox, the firewall, the brokers), it does not replace them.
Owner's rule 2026-12-21: live-DB jobs that can destroy data (delete, drop, truncate, a big update) and a CRM delete need an Allow card; the rest does not.
Environment: D1_LIVE_PATHS = colon-separated live folders (a recursive delete inside them asks)."""
import json
import os
import re
import sys

SQL = [
    (r"\bdrop\s+(table|database|schema|view|index|column|user|trigger)\b", "DROP removes a table, a database or a column"),
    (r"\btruncate\s+(table\s+)?[`\"'\w.]", "TRUNCATE empties a table or a file"),
    (r"\bdelete\s+from\b", "DELETE FROM removes rows"),
    (r"\balter\s+table\b[^;]*\bdrop\b", "ALTER TABLE ... DROP removes a column or a key"),
    (r"\bupdate\s+[`\"'\w.]+\s+set\b(?![^;]*\bwhere\b)", "UPDATE without a WHERE changes every row"),
]
TOOLS = [
    (r"artisan\s+(migrate:(fresh|reset|rollback|refresh)|db:wipe)\b", "this Laravel command erases tables or rolls migrations back"),
    (r"manage\.py\s+(flush|sqlflush|reset_db)\b", "this Django command erases the database"),
    (r"\b(alembic|flask\s+db)\s+downgrade\b", "a migration downgrade can drop tables or columns"),
    (r"\bprisma\s+(migrate\s+reset|db\s+push\s+--force-reset)\b", "this Prisma command resets the database"),
    (r"\b(rake|rails)\s+db:(drop|reset|schema:load)\b", "this Rails command erases the database"),
    (r"\bdropdb\b|\bmysqladmin\s+.*\b(drop|flush-?\w*)\b", "this drops a database"),
    (r"redis-cli\b.*\bflush(all|db)\b", "FLUSHALL / FLUSHDB empties Redis"),
    (r"\bmongo(sh)?\b.*(dropdatabase|\.drop\(|deletemany\(\s*\{\s*\}\s*\))", "this drops or empties a MongoDB collection"),
]
CRM = [
    (r"(^|[\s;&|(\"'])(crm|crm-backup|iv-crm)(\.py|\.sh)?\s+(delete|remove|rm|purge)\b", "this deletes an entry in IV CRM"),
]
RM_RECURSIVE = re.compile(r"(^|[\s;&|(\"'])rm\s+(-[a-z]*r[a-z]*|--recursive)\b")


def classify(command, live_paths=()):
    """'' when the command is fine, else a short reason (shown on the Allow card)."""
    c = " ".join((command or "").lower().split())
    if not c:
        return ""
    for table in (SQL, TOOLS, CRM):
        for pat, why in table:
            if re.search(pat, c):
                return why
    if RM_RECURSIVE.search(c):
        if re.search(r"(^|[\s;&|(])ssh\b|\bscp\b", c):
            return "a recursive delete on another server"
        for p in live_paths:
            if p and p.lower().rstrip("/") in c:
                return "a recursive delete inside the live folder"
    if re.search(r"\bfind\b.*\s-delete\b", c):
        for p in live_paths:
            if p and p.lower().rstrip("/") in c:
                return "find -delete inside the live folder"
    return ""


def main():
    try:
        e = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(e, dict) or e.get("tool_name") != "Bash":
        return
    cmd = (e.get("tool_input") or {}).get("command") or ""
    why = classify(cmd, tuple(p for p in os.environ.get("D1_LIVE_PATHS", "").split(":") if p))
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                                   "permissionDecisionReason": "This can destroy data (" + why + "). It needs an Allow."}}))


if __name__ == "__main__":
    main()
