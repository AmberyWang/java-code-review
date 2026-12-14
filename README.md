# Java Code Review Skill

**给 AI Agent 一份 Java 变更、PR 差异或代码片段，即可按阿里巴巴《Java 开发手册》黄山版审查。** 支持 Java、MyBatis 和 MySQL，涵盖 24 组、324 个分级项。审查结果标明代码证据、影响、规范出处、修改建议和验证方法。

[审查示例](examples/review.md) · [规则目录](rules/README.md) · [单文件版](portable/java-code-review.md) · [团队配置](config/review.toml) · [版本记录](CHANGELOG.md)

## 选择接入方式

| 你的 Agent 能做什么 | 如何使用 |
| --- | --- |
| 支持 [Agent Skills 开放规范](https://agentskills.io/specification) | 安装整个技能目录，入口为 [SKILL.md](SKILL.md)。安装后直接用自然语言提出审查请求。 |
| 能读项目文件，没有技能安装入口 | 下载仓库，让 Agent 读取 SKILL.md，按相对路径读取所需的规则表和模板。 |
| 只能聊天或接收附件 | 附上[独立 Markdown](portable/java-code-review.md) 和待审代码或补丁。也可以把两者粘贴进对话。全部规则和报告模板均已内嵌。 |
| 能运行本地命令 | 可额外启用 Java 语法树扫描，为 11 条规则提供初筛线索。 |

### 安装目录版

如果使用 [Skills CLI](https://github.com/vercel-labs/skills)，在项目目录运行以下命令，按提示选择目标 Agent。

```sh
npx skills add AmberyWang/java-code-review --skill java-code-review
```

也可下载仓库并将包含 SKILL.md 的目录命名为 java-code-review，放在客户端指定的技能目录下。保留 rules、templates、config 和 scripts 等子目录。各客户端的安装位置与触发方式由客户端决定。

### 发起审查

> 请用 java-code-review 审查附带的 PR 差异。按影响排序，说明触发条件和最小修复方式。只输出报告，不改代码。

只提供片段时，可以直接问“请按照附件中的规则审查下面的方法”。没有基线时会说明无法区分存量问题。短上下文环境可只提供 SKILL.md、所需规则表及代码。缺少规则表时不推测条款编号。分享代码前请核实所用平台的权限和数据范围。

## 可选的本地初筛

文本审查无需安装工具。单独运行脚本仅产生语法候选，不调用任何模型。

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

## 自动检查范围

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


## 维护单文件版

修改审查流程、模板或默认条款后，在仓库根目录重新生成并验证。单文件版只打包公开规则和通用流程，不读取本地配置、审查记录或被审项目。团队如需差异化规则，可单独提供已批准的条款与例外。

```sh
python3 scripts/export_skill.py
python3 scripts/export_skill.py --check
python3 -m unittest discover -s tests -v
```
