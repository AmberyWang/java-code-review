#!/usr/bin/env python3
"""Prepare a read-only, incremental review. A clean scan does not imply approval."""

import argparse
import datetime
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from policy import CHECKS, DEFAULT, ROOT, Policy, matches, require

MAX_BYTES = 2 * 1024 * 1024


class Repo:
    def __init__(self, cwd):
        self.root = Path(cwd).resolve()
        self.root = Path(os.fsdecode(self.git("rev-parse", "--show-toplevel").rstrip(b"\n")))

    def git(self, *args):
        cmd = ["git", "-C", str(self.root), "--literal-pathspecs", *args]
        result = subprocess.run(cmd, check=False, capture_output=True, timeout=60)
        require(
            result.returncode == 0, result.stderr.decode(errors="replace").strip() or "Git 读取失败"
        )
        return result.stdout

    def commit(self, ref):
        return (
            self.git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
            .decode()
            .strip()
        )

    def changes(self, args, report):
        target = self.commit(args.head) if args.head else None
        if not target:
            require(not self.git("ls-files", "-u", "-z"), "存在未解决的合并冲突")
        if target:
            report["mode"] = target
        if not args.base and not self.git("rev-parse", "--revs-only", "HEAD").strip():
            report["base"] = "空仓库"
            for entry in self.git("ls-files", "-s", "-z").split(b"\0")[:-1]:
                meta, path = entry.split(b"\t", 1)
                mode, sha, _ = meta.decode().split()
                if args.staged or (self.root / os.fsdecode(path)).exists():
                    yield os.fsdecode(path), None, sha if args.staged else None, mode, "A", None
        else:
            tip = target or self.commit("HEAD")
            base = (
                self.git("merge-base", self.commit(args.base), tip).decode().strip()
                if args.base
                else tip
            )
            report["base"] = base
            refs = (["--cached"] if args.staged else []) + [base] + ([target] if target else [])
            raw = self.git(
                "diff",
                "--raw",
                "-z",
                "--no-abbrev",
                "--no-ext-diff",
                "--no-textconv",
                "--find-renames",
                *refs,
                "--",
            )
            fields = iter(raw.split(b"\0")[:-1])
            for meta in fields:
                before, mode, old, new, status = meta.decode().split()
                prior = os.fsdecode(next(fields))
                path = os.fsdecode(next(fields)) if status[0] in "RC" else prior
                yield (
                    path,
                    old if before.startswith(":100") else None,
                    new if target or args.staged else None,
                    mode,
                    status[0],
                    prior,
                )
        if not args.staged and not target:
            for path in self.git("ls-files", "-z", "-o", "--exclude-standard").split(b"\0")[:-1]:
                yield os.fsdecode(path), None, None, "100644", "A", None

    def snapshot(self, path, sha):
        if sha:
            if int(self.git("cat-file", "-s", sha)) > MAX_BYTES:
                raise ValueError("Git 文件超过 2 MiB")
            raw = self.git("cat-file", "blob", sha)
        else:
            file = self.root / path
            if file.resolve() != file or not file.is_file():
                raise ValueError("非普通文件或链接")
            if file.stat().st_size > MAX_BYTES:
                raise ValueError("工作区文件超过 2 MiB")
            raw = file.read_bytes()
        if b"\0" in raw:
            raise ValueError("二进制文件")
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def ranges(before, after):
    changes = difflib.SequenceMatcher(None, before.split("\n"), after.split("\n"), autojunk=True)
    return [
        [start + 1, end]
        for op, _, _, start, end in changes.get_opcodes()
        if op != "equal" and end > start
    ]


def scan(folder, files, report):
    if not files:
        return
    require(shutil.which("java"), "找不到 java，请使用 JDK 17 或更高版本")
    result = subprocess.run(
        ["java", "-Dfile.encoding=UTF-8", str(ROOT / "scripts/CheckJava.java"), folder],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    require(result.returncode == 0, "JDK 解析器启动失败，请检查 JDK 17+。 " + result.stderr[:250])
    seen = set()
    for row in result.stdout.splitlines():
        index, rid, first, last = row.split("\t")
        info = files[int(index)]
        path = info["path"]
        if rid == "ERROR":
            report["warnings"].append(f"{path} 第 {first} 行附近解析失败，请核对语法与 JDK 版本")
            info["status"] = "解析失败"
            continue
        if rid not in info["rules"]:
            continue
        start, end = int(first), int(last)
        if rid == "ALI-NAME-007":
            end = start
        line = next((max(start, a) for a, b in info["added"] if start <= b and end >= a), None)
        if not line or (path, rid, line) in seen:
            continue
        seen.add((path, rid, line))
        rule = report["rules"][rid]
        report["findings"].append(
            {
                "path": path,
                "line": line,
                "rule": rid,
                "grade": rule["grade"],
                "severity": rule["severity"],
                "source": rule["source"],
                "advice": CHECKS[rid][1],
                "check": rule["check"],
                "span": [start, end],
            }
        )
    for info in files:
        if info["status"] == "待扫描":
            info["status"] = "语法树已扫描"


def review(args, policy):
    repo = Repo(args.repo)
    report = {
        "version": policy.version,
        "mode": args.head or ("暂存区" if args.staged else "工作区"),
        "files": [],
        "rules": {},
        "findings": [],
        "warnings": [],
        "skipped": [],
        "disabled": policy.disabled,
        "exceptions": [],
    }
    java = []
    for path, old, new, mode, kind, prior in repo.changes(args, report):
        if any(matches(p, path) for p in policy.exclude):
            report["skipped"].append([path, "配置排除"])
            continue
        for e in policy.exceptions:
            if matches(e["path"], path):
                report["exceptions"].append(
                    dict(
                        e,
                        path=path,
                        until=e["until"].isoformat(),
                        state="生效" if e["until"] >= datetime.date.today() else "已过期",
                    )
                )
        active = policy.active(path)
        if not active:
            report["skipped"].append([path, "无适用规则"])
            continue
        info = {
            "path": path,
            "previous": prior,
            "change": kind,
            "added": [],
            "rules": list(active),
            "status": "需上下文审查",
        }
        report["files"].append(info)
        report["rules"].update(active)
        if kind == "D":
            info["status"] = "删除，需复核影响"
            continue
        try:
            require(mode.startswith("100"), "链接、子模块或特殊文件")
            text = repo.snapshot(path, new)
            before = repo.snapshot(prior, old) if old else ""
        except (OSError, ValueError) as error:
            info["status"] = "未扫描"
            report["warnings"].append(f"{path} {error}")
            continue
        info["added"] = ranges(before, text)
        if not info["added"]:
            info["status"] = "无新增行，需复核删除或重命名"
        elif path.endswith(".java") and set(CHECKS).intersection(active):
            info["status"] = "待扫描"
            java.append((info, text))
    if java:
        with tempfile.TemporaryDirectory(prefix="java-review-") as folder:
            for i, (_, text) in enumerate(java):
                Path(folder, f"{i}.java").write_text(text, encoding="utf-8")
            try:
                scan(folder, [info for info, _ in java], report)
            except (ValueError, OSError, subprocess.TimeoutExpired) as err:
                report["warnings"].append(str(err))
                for info, _ in java:
                    info["status"] = "扫描未完成"
    report["findings"].sort(key=lambda x: (x["severity"], x["path"], x["line"], x["rule"]))
    return report


def compact(report, policy):
    """Route large reviews to Markdown tables without dumping the full catalog."""
    rules = report.pop("rules")
    report["tables"] = {rule["topic"]: rule["file"] for rule in rules.values() if "file" in rule}
    report["custom"] = {rid: r for rid, r in rules.items() if r["topic"] == "CUSTOM"}
    report["severity_overrides"] = policy.overrides
    for info in report["files"]:
        ids = info.pop("rules")
        info["topics"] = sorted({rules[r]["topic"] for r in ids if "file" in rules[r]})
        info["custom"] = [rid for rid in ids if rid in report["custom"]]
        info["omit"] = [
            r
            for r, rule in policy.rules.items()
            if rule["topic"] in info["topics"] and r not in ids
        ]


def safe(text):
    return str(text).replace("\n", " ").replace("\r", " ").replace("|", r"\|").replace("<", "&lt;")


def markdown(r):
    items = r["findings"]
    summary = "，".join(
        f"{p} {sum(f['severity'] == p for f in items)}" for p in ("P0", "P1", "P2", "P3")
    )
    print("# Java 增量审查 · 静态初筛\n")
    print(f"**{len(items)} 个候选问题**（{summary}）。需复核代码语义，暂未给出合并结论。")
    print(
        f"\n规则版本 {r['version']} · {safe(r['mode'])} · 基线 {r['base']} · 适用文件 {len(r['files'])} 个"
    )
    print("\n静态检查仅覆盖部分 Java 语法。SQL、配置、删除影响及其余条款需另行审查。")
    if r["warnings"]:
        print("\n## 未完成的检查\n")
        for w in r["warnings"]:
            print("- " + safe(w))
    if items:
        print("\n## 候选问题\n")
        for f in items:
            print(f"### {f['severity']}　{safe(f['path'])}:{f['line']}　{f['check']}\n")
            print(f"{f['rule']} · {f['grade']} · {f['source']}\n\n{f['advice']}\n")
    print("\n## 文件范围\n")
    for f in r["files"]:
        print(f"- {safe(f['path'])} · {f['status']}")
    for path, why in r["skipped"]:
        print(f"- {safe(path)} · 跳过（{why}）")
    if r["disabled"]:
        print("\n已停用 " + "、".join(r["disabled"]))
    for e in r["exceptions"]:
        print(
            f"\n例外（{e['state']}）{e['rule']} · {safe(e['path'])} · 至 {e['until']} · {safe(e['reason'])}"
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=DEFAULT)
    p.add_argument("--repo", default=".")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--base", help="从与指定分支的共同祖先审查到工作区")
    group.add_argument("--staged", action="store_true")
    p.add_argument("--head", help="与 --base 一起指定提交，排除本地改动")
    output = p.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="完整 JSON 及生效条款")
    output.add_argument("--plan", action="store_true", help="简明 JSON、规则文件和各文件豁免项")
    p.add_argument("--rules-for", metavar="PATH", help="查看相对路径适用规则，不读仓库")
    p.add_argument("--validate", action="store_true")
    args = p.parse_args()
    if args.head and not args.base:
        p.error("--head 需要 --base")
    try:
        policy = Policy(args.config)
        if args.validate:
            print(f"v{policy.version} · {len(policy.rules)} 项规则 · {len(CHECKS)} 项含语法检查")
            return 0
        if args.rules_for:
            rules = policy.active(args.rules_for)
            if any(matches(pattern, args.rules_for) for pattern in policy.exclude):
                rules = {}
            print(json.dumps(rules, ensure_ascii=False, indent=2))
            return 0
        result = review(args, policy)
        if args.plan:
            compact(result, policy)
        if args.json or args.plan:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            markdown(result)
        return 2 if result["warnings"] else 0
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print("审查未完成。", error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
