"""Membaca git diff sebuah PR: file test mana dan baris mana yang berubah."""
import os
import re
import subprocess

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(repo, *args):
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)
    return out.stdout


def is_test_file(path):
    name = os.path.basename(path)
    return path.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test.py")
        or "/tests/" in f"/{path}" or "/test/" in f"/{path}")


def changed_lines(repo, base, head):
    """{path_file_test: set(nomor_baris_di_versi_head)} untuk baris yang ditambah/diubah."""
    diff = git(repo, "diff", "--unified=0", "--no-color", "--no-renames", f"{base}...{head}", "--", "*.py")
    result, current = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[4:]
            current = path[2:] if path.startswith("b/") else None   # "/dev/null" = file dihapus
            if current and not is_test_file(current):
                current = None
        elif current and line.startswith("@@"):
            m = HUNK.match(line)
            start, count = int(m.group(1)), int(m.group(2) or 1)
            lines = result.setdefault(current, set())
            if count == 0:
                lines.add(max(start, 1))   # hanya penghapusan: tandai posisinya
            else:
                lines.update(range(start, start + count))
    return result


def read_at(repo, ref, path):
    """Isi file pada commit tertentu, tanpa perlu checkout."""
    return git(repo, "show", f"{ref}:{path}")