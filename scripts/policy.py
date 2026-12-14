"""Load a review policy from the skill, never from untrusted target checkouts."""

import datetime
import fnmatch
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "config/review.toml"
JAVA = [
    "NAME",
    "CONST",
    "FORMAT",
    "OOP",
    "DATE",
    "COLL",
    "CONC",
    "FLOW",
    "DOC",
    "API",
    "MISC",
    "CODE",
    "EXC",
    "LOG",
    "TEST",
    "SEC",
    "ORM",
    "INDEX",
    "SQL",
    "LAYER",
    "SERVER",
    "DESIGN",
]
SQL = ["DDL", "INDEX", "SQL", "ORM", "SEC"]
CONFIG = ["LOG", "SEC", "SERVER", "DEP", "LAYER", "DESIGN"]

# Only these specific syntactic forms are emitted by CheckJava. The agent reviews the rest.
CHECKS = {
    "ALI-NAME-007": ("P3", "抽象类缺少约定前缀，核对公开 API 兼容性后再重命名。"),
    "ALI-CONST-002": ("P3", "小写 l 与数字 1 难区分，改为大写 L。"),
    "ALI-CONST-003": ("P3", "浮点字面量的后缀改为大写 F 或 D。"),
    "ALI-FLOW-003": ("P3", "无花括号的控制体易误读，补全块作用域。"),
    "ALI-OOP-012": ("P1", "浮点字面量可能带入精度偏差，按原始十进制文本构造金额。"),
    "ALI-COLL-003": ("P2", "两参数 toMap 遇重复键会失败，按业务约定定义合并或显式拒绝策略。"),
    "ALI-CONC-003": (
        "P2",
        "直接创建线程可能绕开资源管理，核对是否属于线程工厂，否则改用受管线程池。",
    ),
    "ALI-CONC-004": ("P2", "核对工厂隐含的队列和线程上限，按负载显式设置容量、线程数与拒绝策略。"),
    "ALI-EXC-004": ("P2", "空 catch 可能隐藏失败，确认恢复语义后处理或保留原因向上传递。"),
    "ALI-EXC-007": ("P1", "finally 返回可能覆盖原异常或结果，将返回移出清理逻辑。"),
    "ALI-LOG-008": ("P3", "核对是否为生产路径，若是则使用项目日志门面并检查脱敏。"),
}


def topics(path):
    name = Path(path).name.lower()
    if name.endswith(".java"):
        return JAVA
    if name.endswith(".sql"):
        return SQL
    if name.endswith(".xml") and name != "pom.xml":
        return SQL + CONFIG
    if (
        name.endswith((".properties", ".yaml", ".yml", ".gradle", ".gradle.kts", ".toml"))
        or name == "pom.xml"
    ):
        return CONFIG
    return []


def matches(pattern, path):
    return fnmatch.fnmatchcase(path, pattern) or (
        pattern.startswith("**/") and fnmatch.fnmatchcase(path, pattern[3:])
    )


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strings(seq):
    return isinstance(seq, list) and all(isinstance(s, str) and s.strip() for s in seq)


class Policy:
    def __init__(self, config=DEFAULT):
        with Path(config).open("rb") as f:
            data = tomllib.load(f)
        require(
            not set(data) - {"version", "disabled", "exclude", "severity", "exception", "rule"},
            "配置包含未知字段",
        )
        self.version = data.get("version")
        require(
            isinstance(self.version, str) and re.fullmatch(r"\d+\.\d+\.\d+", self.version),
            "版本号无效",
        )
        self.exclude = data.get("exclude", [])
        self.disabled = data.get("disabled", [])
        require(
            strings(self.exclude) and strings(self.disabled), "exclude / disabled 需要字符串列表"
        )
        self.rules = {}
        for file in sorted((ROOT / "rules/alibaba").glob("*.md")):
            lines = file.read_text(encoding="utf-8").splitlines()
            for line in lines[4:]:
                if not line.strip():
                    continue
                parts = [x.strip() for x in line.split("|")]
                require(len(parts) == 6 and not parts[0] and not parts[-1], f"表格格式错误 {file}")
                rid, grade, page, check = parts[1:5]
                require(
                    re.fullmatch(r"ALI-[A-Z]+-(?:\d{3}|\d+\.\d+)", rid) and rid not in self.rules,
                    f"重复或无效编号 {rid}",
                )
                topic = rid.split("-")[1]
                require(
                    topic in JAVA + SQL + CONFIG
                    and file.stem.endswith("-" + topic.lower())
                    and grade in ("强制", "推荐", "参考")
                    and check
                    and 1 <= int(page) <= 41,
                    rid,
                )
                self.rules[rid] = {
                    "grade": grade,
                    "check": check,
                    "topic": topic,
                    "source": f"黄山版 {lines[0][2:]} 第{rid.split('-')[-1].lstrip('0')}条 p.{page}",
                    "file": str(file.relative_to(ROOT)),
                    "severity": CHECKS.get(rid, (None,))[0],
                }
        require(set(CHECKS) <= self.rules.keys(), "静态检查引用了不存在的规则")
        extra = data.get("rule", [])
        require(isinstance(extra, list), "rule 需要表数组")
        for rule in extra:
            require(
                isinstance(rule, dict)
                and set(rule) == {"id", "source", "grade", "severity", "check", "paths"}
                and strings([v for k, v in rule.items() if k != "paths"])
                and strings(rule["paths"])
                and rule["paths"],
                "扩展规则字段有误",
            )
            rid = rule["id"]
            require(
                re.fullmatch(r"(TEAM|PROJECT|INCIDENT)-[A-Z0-9-]+-\d{3}", rid)
                and rid not in self.rules
                and rule["grade"] in ("强制", "推荐", "参考"),
                rid,
            )
            self.rules[rid] = dict(rule, topic="CUSTOM")
        require(set(self.disabled) <= self.rules.keys(), "停用列表存在未知规则编号")
        overrides = data.get("severity", {})
        require(
            isinstance(overrides, dict) and set(overrides) <= self.rules.keys(), "严重度配置无效"
        )
        self.overrides = overrides
        for rid, rule in self.rules.items():
            severity = overrides.get(rid, rule["severity"])
            require(severity in (None, "P0", "P1", "P2", "P3"), f"严重度无效 {rid}")
            rule["severity"] = severity
        self.exceptions = data.get("exception", [])
        require(isinstance(self.exceptions, list), "exception 需要表数组")
        for e in self.exceptions:
            require(
                isinstance(e, dict)
                and set(e) == {"rule", "reason", "path", "until"}
                and strings([e["rule"], e["reason"], e["path"]])
                and e["rule"] in self.rules
                and type(e["until"]) is datetime.date,
                "例外需填写有效编号、路径、原因和日期",
            )

    def active(self, path):
        return {
            rid: r
            for rid, r in self.rules.items()
            if rid not in self.disabled
            and (r["topic"] in topics(path) or any(matches(p, path) for p in r.get("paths", [])))
            and not any(
                e["rule"] == rid
                and matches(e["path"], path)
                and e["until"] >= datetime.date.today()
                for e in self.exceptions
            )
        }
