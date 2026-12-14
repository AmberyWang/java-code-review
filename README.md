# Java Code Review

**按《阿里巴巴 Java 开发手册》黄山版审查本次变更。** 第一版只生成审查意见。默认规则共 324 个分级项，11 项可以通过 JDK 语法树预先定位部分写法，其余需要审查代理或人工结合代码判断。

[规则目录](rules/README.md) · [审查指令](SKILL.md) · [试审报告](examples/review.md) · [配置](config/review.toml) · [版本记录](CHANGELOG.md)

## 用 Codex 做完整审查

在待审项目中发送下面的请求。把路径换成这份仓库的实际位置，无需将脚本复制到业务项目。

> 请读取 /path/to/java-code-review/SKILL.md，按其中流程审查当前仓库的暂存区。请复核静态候选和自动检查未覆盖的条款，列出文件行号、规范来源、影响和修改建议。仅输出报告。

如果已将本仓库作为技能安装，可直接使用 $java-code-review。单独运行脚本只做本地初筛，不调用模型。

## 在终端运行初筛

准备 Git、Python 3.11 及以上和完整的 JDK 17 及以上。无需安装 Python 第三方包、Maven 或 Gradle。在本仓库根目录运行以下命令。

```bash
python3 scripts/review.py --validate
python3 -m unittest discover -s tests -v

# 将路径换成待审仓库
REPO=/path/to/your-java-project
python3 scripts/review.py --repo "$REPO"
python3 scripts/review.py --repo "$REPO" --staged
python3 scripts/review.py --repo "$REPO" --base main --head HEAD
```

| 范围 | 参数 | 读取内容 |
| --- | --- | --- |
| 工作区 | 默认 | HEAD 到工作区的净变化及未忽略的新文件 |
| 暂存区 | --staged | HEAD 到 Git 索引，忽略尚未暂存的修正 |
| 功能分支 | --base main --head HEAD | 共同祖先到 HEAD，只看提交内容 |
| 功能分支与本地修改 | --base main | 共同祖先到工作区，含未跟踪文件 |

默认向标准输出写 Markdown。可追加 --plan 得到简明 JSON 和每个文件适用的规则组，或用 --json 获取完整规则。用 --rules-for src/main/java/Order.java 查看单个路径的有效规则，无需提供目标仓库。用 --config 指定一份完整的可信 TOML 配置，默认读取本技能的 config/review.toml。

退出码 0 表示初筛运行完毕，即使存在候选也返回 0。退出码 2 表示输入有误、缺少工具或扫描不完整。请查看错误和 warnings。若没有变更，脚本不会自动扩大为全仓扫描。

## 第一版自动检查范围

| 分组 | 自动定位的写法 |
| --- | --- |
| 命名、常量 | ALI-NAME-007 抽象类前缀、ALI-CONST-002 与 003 数值小写后缀 |
| 类型、集合 | ALI-OOP-012 浮点字面量构造 BigDecimal、ALI-COLL-003 两参数 Collectors.toMap |
| 并发、控制流 | ALI-CONC-003 直接创建线程、004 常见 Executors 工厂、ALI-FLOW-003 无花括号的分支或循环 |
| 异常、日志 | ALI-EXC-004 空 catch、007 在 finally 返回、ALI-LOG-008 部分控制台输出 |

解析器对临时副本做语法解析，不执行目标源码或构建，不做完整类型解析。重复行、跨行表达式、同名类、仅删除代码、生成代码及新语法均可能影响判断。使用支持项目语法的 JDK。SQL、XML 和配置文件由代理读差异复核。单个快照上限为 2 MiB，链接、非 UTF-8 或解析失败的文件会标出。未匹配规则的路径列入跳过清单。上线前请用本团队的历史提交校验误报和漏报。

## 添加和调整规范

1. 保留黄山版编号、页码与等级。团队约定写入配置中的独立 rule 表，按来源使用 TEAM、PROJECT 或 INCIDENT 前缀。示例见[默认配置](config/review.toml)的注释。扩展项自动进入匹配文件的审查清单，增加语法检测需同时修改 scripts/CheckJava.java 和 scripts/policy.py。
2. 严重度用 severity 调整。全局停用用 disabled。个别豁免用 exception，指定编号、路径、理由、截止日期。截止日当天仍有效，次日起恢复。规则需要替代旧条款时明确设置停用或限期豁免，避免同时生效。
3. 路径以仓库根目录为基准，按 Python fnmatchcase 区分大小写。星号能匹配斜杠，*.java 包含子目录。例外建议写完整文件名。请勿直接加载来自未审核分支的配置。
4. 为新规则准备应当报告和不应报告的例子。先运行配置校验、路径查询和自动测试，再选历史提交复核。记录误报原因、采纳结果和适用边界。
5. 更新版本号和 CHANGELOG，经过团队评审后发布 Git 标签。建议把纠错、增补规则、改变既有规则含义分别对应补丁、次版本和主版本变更。
