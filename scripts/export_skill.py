"""Assemble the offline review guide from versioned, public Markdown only."""

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "portable/java-code-review.md"


def read(path):
    return (ROOT / path).read_text(encoding="utf-8").strip()


def render():
    # Never embed local file paths, actual review reports or a team's private config.
    content = read("SKILL.md").split("\n---\n", 1)[1]
    common, marker, _ = content.partition("\n## 目录版资源")
    if not marker:
        raise ValueError("缺少目录版资源分隔标题")
    index = read("rules/README.md")
    overview, marker, _ = index.partition("\n| 章节 |")
    if not marker:
        raise ValueError("规则目录格式不完整")
    entries = re.findall(r"\[([A-Z]+)\]\((alibaba/[\w.-]+\.md)\)", index)
    files = {
        p.relative_to(ROOT / "rules").as_posix() for p in (ROOT / "rules/alibaba").glob("*.md")
    }
    if not files or {path for _, path in entries} != files or len(entries) != len(files):
        raise ValueError("规则目录与文件不一致")
    parts = [
        common.strip(),
        (
            "## 单文件使用方式\n\n"
            "本文件包含审查流程、报告格式和默认规则。直接阅读用户提供的代码或补丁，"
            "无需访问外部链接、文件系统或执行命令。按主题在下方查找对应分组，"
            "仅依据当前能读到的内容审查。未提供可信的规则调整时，使用黄山版默认规则，"
            "不预设额外豁免。若输入被截断，标明无法覆盖的部分。"
        ),
        read("templates/report.md")
        .replace("# Java 代码审查", "## 报告格式", 1)
        .replace("\n## ", "\n### "),
        overview.strip().replace("# 黄山版规则索引", "## 黄山版规则索引", 1),
    ]
    for code, path in entries:
        heading, table = read("rules/" + path).split("\n", 1)
        parts.append(f"### {heading.removeprefix('# ')} · {code}\n{table}")
    return "\n\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="检查单文件版是否与源文件一致")
    args = parser.parse_args()
    content = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != content:
            parser.error("请先运行 python3 scripts/export_skill.py 更新单文件版")
    else:
        OUTPUT.parent.mkdir(exist_ok=True)
        OUTPUT.write_text(content, encoding="utf-8")
    print(f"{OUTPUT.name} · {len(content.encode('utf-8'))} bytes")


if __name__ == "__main__":
    main()
