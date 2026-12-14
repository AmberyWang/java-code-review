import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.lang.model.element.Modifier;
import javax.tools.*;

/** Parse snapshots without class loading, annotation processing or target build tools. */
class CheckJava extends TreePathScanner<Void, Void> {
    private final CompilationUnitTree unit;
    private final SourcePositions positions;
    private final String source;
    private final String file;
    private final Set<String> imports = new HashSet<>();

    CheckJava(CompilationUnitTree unit, JavacTask task, String source, String file) {
        this.unit = unit;
        this.positions = Trees.instance(task).getSourcePositions();
        this.source = source;
        this.file = file;
        for (ImportTree i : unit.getImports()) {
            imports.add(i.getQualifiedIdentifier().toString());
        }
    }

    private boolean imported(String type) {
        return imports.contains(type) || imports.contains(type.substring(0, type.lastIndexOf('.')) + ".*");
    }

    private boolean matches(String text, String type) {
        return text.equals(type) || (text.equals(type.substring(type.lastIndexOf('.') + 1))
                && (type.startsWith("java.lang.") || imported(type)));
    }

    private void flag(Tree tree, String rule) {
        long pos = positions.getStartPosition(unit, tree);
        long end = positions.getEndPosition(unit, tree);
        if (pos >= 0 && end > pos) {
            System.out.printf("%s\t%s\t%d\t%d%n", file, rule, unit.getLineMap().getLineNumber(pos),
                    unit.getLineMap().getLineNumber(end - 1));
        }
    }

    @Override public Void visitClass(ClassTree t, Void p) {
        String name = t.getSimpleName().toString();
        if (t.getKind() == Tree.Kind.CLASS && t.getModifiers().getFlags().contains(Modifier.ABSTRACT)
                && !name.startsWith("Abstract") && !name.startsWith("Base") && !name.isEmpty()) {
            flag(t, "ALI-NAME-007");
        }
        return super.visitClass(t, p);
    }

    @Override public Void visitLiteral(LiteralTree t, Void p) {
        int end = (int) positions.getEndPosition(unit, t);
        if (end > 0) {
            char suffix = source.charAt(end - 1);
            if (suffix == 'l' && t.getKind() == Tree.Kind.LONG_LITERAL) flag(t, "ALI-CONST-002");
            if ((suffix == 'f' || suffix == 'd') && (t.getKind() == Tree.Kind.FLOAT_LITERAL
                    || t.getKind() == Tree.Kind.DOUBLE_LITERAL)) flag(t, "ALI-CONST-003");
        }
        return super.visitLiteral(t, p);
    }

    @Override public Void visitMethodInvocation(MethodInvocationTree t, Void p) {
        String method = t.getMethodSelect().toString();
        int dot = method.lastIndexOf('.');
        String owner = method.substring(0, Math.max(0, dot));
        String name = method.substring(dot + 1);
        String factory = "java.util.concurrent.Executors";
        if ((matches(owner, factory) || (dot < 0 && imported(factory + "." + name)))
                && Set.of("newFixedThreadPool", "newSingleThreadExecutor", "newCachedThreadPool",
                    "newScheduledThreadPool", "newSingleThreadScheduledExecutor",
                    "newWorkStealingPool").contains(name)) flag(t, "ALI-CONC-004");
        if (name.equals("toMap") && t.getArguments().size() == 2 &&
                (matches(owner, "java.util.stream.Collectors") ||
                (dot < 0 && imported("java.util.stream.Collectors.toMap")))) flag(t, "ALI-COLL-003");
        if (owner.matches("(java\\.lang\\.)?System\\.(out|err)") &&
                Set.of("print","println","printf","write","format").contains(name)) flag(t, "ALI-LOG-008");
        return super.visitMethodInvocation(t, p);
    }

    @Override public Void visitNewClass(NewClassTree t, Void p) {
        String type = t.getIdentifier().toString();
        if (matches(type, "java.lang.Thread")) flag(t, "ALI-CONC-003");
        if (matches(type, "java.math.BigDecimal") && !t.getArguments().isEmpty()) {
            ExpressionTree arg = t.getArguments().get(0);
            if (arg instanceof UnaryTree u && (u.getKind() == Tree.Kind.UNARY_MINUS ||
                    u.getKind() == Tree.Kind.UNARY_PLUS)) arg = u.getExpression();
            if (arg.getKind() == Tree.Kind.DOUBLE_LITERAL || arg.getKind() == Tree.Kind.FLOAT_LITERAL)
                flag(t, "ALI-OOP-012");
        }
        return super.visitNewClass(t, p);
    }

    @Override public Void visitCatch(CatchTree t, Void p) {
        if (t.getBlock().getStatements().isEmpty()) flag(t, "ALI-EXC-004");
        return super.visitCatch(t, p);
    }

    @Override public Void visitReturn(ReturnTree t, Void p) {
        for (TreePath path = getCurrentPath(); path.getParentPath() != null; path = path.getParentPath()) {
            Tree parent = path.getParentPath().getLeaf();
            if (parent instanceof LambdaExpressionTree || parent instanceof MethodTree ||
                    parent instanceof ClassTree) break;
            if (parent instanceof TryTree tr && tr.getFinallyBlock() == path.getLeaf()) {
                flag(t, "ALI-EXC-007");
                break;
            }
        }
        return super.visitReturn(t, p);
    }

    private void block(StatementTree body) {
        if (!(body instanceof BlockTree)) flag(body, "ALI-FLOW-003");
    }
    @Override public Void visitIf(IfTree t, Void p) {
        block(t.getThenStatement());
        if (t.getElseStatement() != null && !(t.getElseStatement() instanceof IfTree))
            block(t.getElseStatement());
        return super.visitIf(t, p);
    }
    @Override public Void visitForLoop(ForLoopTree t, Void p) {
        block(t.getStatement());
        return super.visitForLoop(t, p);
    }
    @Override public Void visitEnhancedForLoop(EnhancedForLoopTree t, Void p) {
        block(t.getStatement());
        return super.visitEnhancedForLoop(t, p);
    }
    @Override public Void visitWhileLoop(WhileLoopTree t, Void p) {
        block(t.getStatement());
        return super.visitWhileLoop(t, p);
    }
    @Override public Void visitDoWhileLoop(DoWhileLoopTree t, Void p) {
        block(t.getStatement());
        return super.visitDoWhileLoop(t, p);
    }

    public static void main(String[] args) throws IOException {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        try (var manager = compiler.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8);
             var files = Files.list(Path.of(args[0]))) {
            for (Path path : files.sorted().toList()) {
                var diagnostics = new DiagnosticCollector<JavaFileObject>();
                var task = (JavacTask) compiler.getTask(null, manager, diagnostics, List.of("-proc:none"),
                        null, manager.getJavaFileObjects(path));
                var unit = task.parse().iterator().next();
                String file = path.getFileName().toString().split("\\.")[0];
                var error = diagnostics.getDiagnostics().stream()
                        .filter(d -> d.getKind() == Diagnostic.Kind.ERROR).findFirst();
                if (error.isPresent()) {
                    System.out.printf("%s\tERROR\t%d\t0%n", file, error.get().getLineNumber());
                } else {
                    new CheckJava(unit, task, Files.readString(path), file).scan(unit, null);
                }
            }
        }
    }
}
