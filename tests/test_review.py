import collections
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from policy import CHECKS, Policy


class Review(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Example",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=self.repo,
            text=True,
        ).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def write(self, path, content):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    def cli(self, *args, status=0, env=None):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/review.py"), *args],
            cwd=self.repo,
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, status, result.stderr + result.stdout[:300])
        return result

    def report(self, *args, **kwargs):
        return json.loads(self.cli("--json", *args, **kwargs).stdout)

    def test_catalog(self):
        rules = Policy().rules
        self.assertEqual(
            collections.Counter(r["grade"] for r in rules.values()),
            {"强制": 192, "推荐": 96, "参考": 36},
        )
        self.assertEqual(len({r["file"] for r in rules.values()}), 24)
        self.assertEqual(rules["ALI-OOP-13.3"]["grade"], "推荐")
        self.assertIn("第4条 p.14", rules["ALI-CONC-004"]["source"])

    def test_positive_syntax_cases(self):
        self.write(
            "src/main/java/Example.java",
            """
import java.util.stream.Collectors;
import static java.util.concurrent.Executors.newFixedThreadPool;
abstract class Example {
    long id = 2l;
    double f = 0.4d;
    void run() {
        new java.math.BigDecimal(
                -0.1);
        new Thread();
        newFixedThreadPool(1);
        Collectors.toMap(i -> i, i -> i);
        if (true) doWork();
        try { doWork(); } catch (Exception e) {} finally { return; }
        System.err.println(42);
    }
}
""",
        )
        r = self.report()
        self.assertCountEqual([i["rule"] for i in r["findings"]], CHECKS.keys())
        self.assertEqual(r["findings"][0]["severity"], "P1")
        self.assertFalse(r["warnings"])

    def test_no_false_hits_in_comments_literals_or_lambdas(self):
        self.write(
            "Good.java",
            """
class Good {
    // System.out.println(1); long id = 1l;
    String value = "new java.math.BigDecimal(0.1)";
    long id = 2L;
    double f = 0.4D;
    int hex = 0xff;
    void run() {
        new java.math.BigDecimal("0.1");
        java.util.stream.Collectors.toMap(i -> i, i -> i, (a,b) -> b);
        if (true) { run(); }
        try { run(); } catch (Exception e) { throw e; }
        finally { Runnable r = () -> { return; }; }
    }
}
""",
        )
        self.assertEqual(self.report()["findings"], [])

    def test_three_snapshots_and_history(self):
        path = "nested space/测试.java"
        before = "class Legacy {\n long legacy = 1l;\n long value = 1L;\n}\n"
        self.write(path, before)
        base = self.commit()
        self.write(path, before.replace("1L", "2l"))
        self.git("add", path)
        self.write(path, before.replace("1L", "3L"))
        self.assertEqual(self.report()["findings"], [])
        self.assertEqual([f["line"] for f in self.report("--staged")["findings"]], [3])
        self.git("commit", "-qm", "second")
        self.write("Another.java", "class Another { long n=4l; }")
        committed = self.report("--base", base, "--head", "HEAD")
        self.assertEqual([f["path"] for f in committed["findings"]], [path])
        self.assertEqual(
            [f["path"] for f in self.report("--base", base)["findings"]], ["Another.java"]
        )

    def test_policy_scope_expiry_severity_and_extra(self):
        config = self.write(
            "team.conf",
            """
version="1.1.0"
disabled=["ALI-CONST-002"]
exclude=["**/generated/**"]
[severity]
ALI-LOG-008="P1"
[[exception]]
rule="ALI-LOG-008"
path="cli/*.java"
reason="terminal"
until=2999-01-01
[[exception]]
rule="ALI-LOG-008"
path="src/*.java"
reason="was temporary"
until=2000-01-01
[[rule]]
id="TEAM-LOG-001"
grade="推荐"
severity="P2"
paths=["src/*.java"]
source="review 1"
check="确认日志上下文"
""",
        )
        for folder in ("cli", "src", "generated"):
            self.write(
                folder + "/App.java",
                "class App { long k=1l; void run() { System.out.println(1); } }",
            )
        r = self.report("--config", config)
        self.assertEqual(
            [(f["path"], f["severity"]) for f in r["findings"]], [("src/App.java", "P1")]
        )
        self.assertEqual({i["state"] for i in r["exceptions"]}, {"生效", "已过期"})
        self.assertEqual(
            [f["path"] for f in r["files"] if "TEAM-LOG-001" in f["rules"]], ["src/App.java"]
        )
        self.assertNotIn("ALI-CONST-002", r["rules"])

    def test_delete_rename_and_sql(self):
        self.write("Old.java", "class Old {long l=1l;}")
        self.write("gone.sql", "SELECT * FROM a;")
        self.commit()
        self.git("mv", "Old.java", "Moved.java")
        (self.repo / "gone.sql").unlink()
        self.write("db.sql", "SELECT * FROM b;")
        r = self.report()
        self.assertEqual(r["findings"], [])
        files = {f["path"]: f for f in r["files"]}
        self.assertEqual(files["Moved.java"]["previous"], "Old.java")
        self.assertEqual(files["gone.sql"]["change"], "D")
        self.assertIn("ALI-ORM-001", files["db.sql"]["rules"])
        self.assertNotIn("ALI-LOG-008", files["db.sql"]["rules"])

    def test_invalid_input_is_not_success(self):
        self.write("Broken.java", "class Broken { void x( }")
        self.write("Binary.java", "x\0y")
        (self.repo / "Link.java").symlink_to(self.repo / "Broken.java")
        r = self.report(status=2)
        self.assertEqual(len(r["warnings"]), 3)
        self.assertEqual(r["findings"], [])

    def test_plan_preserves_file_level_exceptions(self):
        policy = self.write(
            "active.conf",
            """
version="1.0.1"
disabled=["ALI-ORM-003"]
[[exception]]
rule="ALI-ORM-001"
path="one.sql"
reason="approved"
until=2999-01-01
""",
        )
        for path in ("one.sql", "two.sql"):
            self.write(path, "select * from demo")
        plan = json.loads(self.cli("--plan", "--config", policy).stdout)
        files = {f["path"]: f for f in plan["files"]}
        self.assertEqual(set(files["one.sql"]["omit"]), {"ALI-ORM-001", "ALI-ORM-003"})
        self.assertEqual(files["two.sql"]["omit"], ["ALI-ORM-003"])
        self.assertTrue(all((ROOT / table).is_file() for table in plan["tables"].values()))

    def test_unborn_staged_only_and_patch_scope(self):
        self.write("one.sql", "select count(*) from demo")
        self.git("add", "one.sql")
        self.write("other.sql", "select * from demo")
        self.assertEqual([f["path"] for f in self.report("--staged")["files"]], ["one.sql"])
        rules = json.loads(self.cli("--rules-for", "src/mapper/Person.xml").stdout)
        self.assertEqual(rules["ALI-ORM-001"]["grade"], "强制")

    def test_missing_java(self):
        import shutil

        (self.repo / "bin").mkdir()
        (self.repo / "bin/git").symlink_to(shutil.which("git"))
        self.write("Demo.java", "class Demo {}")
        r = self.report(status=2, env=dict(os.environ, PATH=str(self.repo / "bin")))
        self.assertTrue(r["warnings"])

    def test_configuration_and_reference_errors(self):
        for line in (
            'disabled=["ALI-UNKNOWN-010"]',
            'exclude="*"',
            "typo=true",
            '[severity]\nALI-FLOW-003="P8"',
        ):
            config = self.write("bad.conf", 'version="1.0.0"\n' + line)
            self.cli("--config", config, "--validate", status=2)
        self.cli("--head", "HEAD", status=2)
        self.cli("--base", "bad-ref", status=2)

    def test_empty_and_report_only(self):
        self.assertEqual(self.report()["files"], [])
        self.write("A.java", "class A { long l=1l; }")
        before = self.git("status", "--porcelain")
        text = self.cli().stdout
        self.assertIn("ALI-CONST-002", text)
        self.assertIn("A.java:1", text)
        self.assertEqual(before, self.git("status", "--porcelain"))


if __name__ == "__main__":
    unittest.main()
