import subprocess
import sys
from pathlib import Path

def run_auth(account=None, modify=False):
    cmd = [sys.executable, "main.py", "auth"]
    if account:
        cmd.extend(["--account", account])
    if modify:
        cmd.append("--modify")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_health():
    cmd = [sys.executable, "main.py", "health"]
    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_fetch(account=None, max_threads=None, label="INBOX", days=14, safe=False, command="main"):
    cmd = [sys.executable, "main.py", "fetch", command]
    if account:
        cmd.extend(["--account", account])
    if max_threads:
        cmd.extend(["--max-threads", str(max_threads)])
    if label != "INBOX":
        cmd.extend(["--label", label])
    if days != 14:
        cmd.extend(["--days", str(days)])
    if safe:
        cmd.append("--safe")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_fetch_status(account=None):
    cmd = [sys.executable, "main.py", "fetch", "status"]
    if account:
        cmd.extend(["--account", account])

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_triage(thread_id=None, max_threads=50):
    cmd = [sys.executable, "main.py", "triage"]
    if thread_id:
        cmd.extend(["--thread-id", thread_id])
    if max_threads != 50:
        cmd.extend(["--max-threads", str(max_threads)])

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_review(manual=False, limit=20):
    cmd = [sys.executable, "main.py", "review"]
    if manual:
        cmd.append("--manual")
    if limit != 20:
        cmd.extend(["--limit", str(limit)])

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_approve(thread_id=None, action=None, label=None, override=False, reason=None):
    cmd = [sys.executable, "main.py", "approve"]
    if thread_id:
        cmd.extend(["--thread-id", thread_id])
    if action:
        cmd.extend(["--action", action])
    if label:
        cmd.extend(["--label", label])
    if override:
        cmd.append("--override")
    if reason:
        cmd.extend(["--reason", reason])

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_approve_batch(category=None, confidence=None, limit=25, force=False):
    cmd = [sys.executable, "main.py", "approve-batch"]
    if category:
        cmd.extend(["--category", category])
    if confidence:
        cmd.extend(["--confidence", str(confidence)])
    if limit != 25:
        cmd.extend(["--limit", str(limit)])
    if force:
        cmd.append("--force")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_execute(dry_run=False):
    cmd = [sys.executable, "main.py", "execute"]
    if dry_run:
        cmd.append("--dry-run")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_rollback(operation_id=None, all=False):
    cmd = [sys.executable, "main.py", "rollback"]
    if operation_id:
        cmd.extend(["--operation-id", operation_id])
    if all:
        cmd.append("--all")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_override_protected(thread_id=None, action=None, reason=None, confirm=False):
    cmd = [sys.executable, "main.py", "override-protected"]
    if thread_id:
        cmd.extend(["--thread-id", thread_id])
    if action:
        cmd.extend(["--action", action])
    if reason:
        cmd.extend(["--reason", reason])
    if confirm:
        cmd.append("--confirm")

    subprocess.run(cmd, cwd=Path(__file__).parent)

def run_feedback(thread_id=None, decision=None, note=None):
    cmd = [sys.executable, "main.py", "feedback"]
    if thread_id:
        cmd.extend(["--thread-id", thread_id])
    if decision:
        cmd.extend(["--decision", decision])
    if note:
        cmd.extend(["--note", note])

    subprocess.run(cmd, cwd=Path(__file__).parent)

def authenticate():
    run_auth()

def check_health():
    run_health()

def fetch_inbox():
    run_fetch()

def classify_threads():
    run_triage()

def review_results():
    run_review()

if __name__ == "__main__":
    print("Email Clarity Commands")
    print("=" * 30)
    print("P1 Commands:")
    print("- authenticate()")
    print("- check_health()")
    print("- fetch_inbox()")
    print("- fetch_status()")
    print("- classify_threads()")
    print("- review_results()")
    print()
    print("P2 Commands:")
    print("- run_approve()")
    print("- run_approve_batch()")
    print("- run_execute()")
    print("- run_rollback()")
    print("- run_override_protected()")
    print("- run_feedback()")
    print()
    print("Advanced Usage:")
    print("- run_fetch(account='user@example.com', max_threads=50, safe=True)")
    print("- run_approve('thread123', 'archive', override=True, reason='Testing')")
    print("- run_feedback('thread123', 'classification_wrong', note='Subject was misleading')")
    print()
    print("Use specific functions or import for custom usage:")
    print("from run_commands import *")
    print("run_fetch(max_threads=100, days=7)")
