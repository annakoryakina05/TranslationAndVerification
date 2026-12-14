"""Java 8 source backend; javac emits the requested JVM class files."""
from __future__ import annotations

import re

from funny_parser import ast as A


class BackendError(ValueError):
    pass


def java_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name) or name in {
        "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class",
        "const", "continue", "default", "do", "double", "else", "enum", "extends", "final",
        "finally", "float", "for", "goto", "if", "implements", "import", "instanceof", "int",
        "interface", "long", "native", "new", "package", "private", "protected", "public",
        "return", "short", "static", "strictfp", "super", "switch", "synchronized", "this",
        "throw", "throws", "transient", "try", "void", "volatile", "while", "true", "false",
        "null",
    }:
        raise BackendError(f"имя '{name}' нельзя представить как имя метода/переменной Java")
    return name


class Generator:
    def __init__(self, module, class_name, runtime_asserts=False):
        self.module = module
        self.class_name = java_name(class_name)
        self.runtime_asserts = runtime_asserts
        self.lines = []
        self.indent = 0
        self.variables = {}
        self.formulas = {d.name: d for d in module.decls if isinstance(d, A.Formula)}

    def put(self, s=""):
        self.lines.append("    " * self.indent + s)

    def generate(self):
        self.put(f"public final class {self.class_name} {{")
        self.indent += 1
        for d in self.module.decls:
            if isinstance(d, A.Function):
                self.function(d)
        self.indent -= 1
        self.put("}")
        return "\n".join(self.lines) + "\n"

    @staticmethod
    def ty(v):
        t = getattr(v, "type", None) or getattr(v, "ty", None)
        if t in ("int[]", "array"):
            return "ImmutableIntArray"
        return "int"

    def function(self, f):
        self.variables = {v.name: self.ty(v) for v in f.params + f.returns + f.uses}
        if len(f.returns) > 1 and any(self.ty(v) != "int" for v in f.returns):
            raise BackendError("множественный возврат поддерживает только int-переменные")
        ret = "void" if not f.returns else (
            self.ty(f.returns[0]) if len(f.returns) == 1 else "int[]")
        params = ", ".join(f"{self.ty(p)} {java_name(p.name)}" for p in f.params)
        self.put(f"public static {ret} {java_name(f.name)}({params}) {{")
        self.indent += 1
        for v in f.returns + f.uses:
            t = self.ty(v)
            init = "ImmutableIntArray.of()" if t == "ImmutableIntArray" else "0"
            self.put(f"{t} {java_name(v.name)} = {init};")
        if self.runtime_asserts and f.requires is not None:
            self.guard(f.requires, "requires")
        self.statement(f.body)
        if self.runtime_asserts and f.ensures is not None:
            self.guard(f.ensures, "ensures")
        if len(f.returns) == 1:
            self.put(f"return {java_name(f.returns[0].name)};")
        elif f.returns:
            self.put("return new int[] {" + ", ".join(self.expr(A.Var(v.name)) for v in f.returns) + "};")
        self.indent -= 1
        self.put("}")

    def guard(self, pred, label):
        self.put(f'if (!({self.expr(pred)})) throw new AssertionError("{label} contract failed");')

    def statement(self, s):
        if isinstance(s, A.Block):
            for x in s.stmts: self.statement(x)
        elif isinstance(s, A.Assign):
            value = s.value
            if len(s.targets) == 1:
                self.put(f"{java_name(s.targets[0])} = {self.expr(value)};")
            else:
                temp = f"__tuple_{s.line}_{s.col}"
                self.put(f"int[] {temp} = {self.expr(value)};")
                for i, target in enumerate(s.targets):
                    self.put(f"{java_name(target)} = {temp}[{i}];")
        elif isinstance(s, A.If):
            self.put(f"if ({self.expr(s.cond)}) {{")
            self.indent += 1; self.statement(s.then); self.indent -= 1
            if s.otherwise is None:
                self.put("}")
            else:
                self.put("} else {"); self.indent += 1; self.statement(s.otherwise); self.indent -= 1; self.put("}")
        elif isinstance(s, A.While):
            if self.runtime_asserts and s.invariant is not None:
                self.guard(s.invariant, "loop invariant (entry)")
            self.put(f"while ({self.expr(s.cond)}) {{")
            self.indent += 1
            self.statement(s.body)
            if self.runtime_asserts and s.invariant is not None:
                self.guard(s.invariant, "loop invariant (step)")
            self.indent -= 1; self.put("}")
        elif isinstance(s, A.Assert):
            if self.runtime_asserts: self.guard(s.pred, "assert")
        elif isinstance(s, A.Assume):
            if self.runtime_asserts: self.guard(s.pred, "assume")
        else:
            raise BackendError(f"оператор {type(s).__name__} не поддержан")

    def expr(self, e):
        if isinstance(e, A.IntLit): return str(e.value)
        if isinstance(e, A.BoolLit): return "true" if e.value else "false"
        if isinstance(e, A.Var): return java_name(e.name)
        if isinstance(e, A.Index): return f"{java_name(e.array)}.get({self.expr(e.index)})"
        if isinstance(e, A.ArrayStore):
            return f"{java_name(e.array)}.with({self.expr(e.index)}, {self.expr(e.value)})"
        if isinstance(e, A.Call):
            args = ", ".join(self.expr(x) for x in e.args)
            if e.name == "length": return f"{self.expr(e.args[0])}.length()"
            return f"{self.class_name}.{java_name(e.name)}({args})"
        if isinstance(e, A.FormulaRef):
            formula = self.formulas[e.name]
            env = {p.name: self.expr(a) for p, a in zip(formula.params, e.args)}
            return self.expr_sub(formula.body, env)
        if isinstance(e, A.Neg): return f"(-{self.expr(e.operand)})"
        if isinstance(e, A.Not): return f"(!{self.expr(e.operand)})"
        if isinstance(e, (A.Binary, A.Compare, A.Logical)):
            op = {"and": "&&", "or": "||", "->": "||"}.get(e.op, e.op)
            if e.op == "->": return f"(!({self.expr(e.left)}) || ({self.expr(e.right)}))"
            return f"({self.expr(e.left)} {op} {self.expr(e.right)})"
        if isinstance(e, A.Quantifier):
            raise BackendError("кванторы поддерживаются в SMT-верификаторе, но не в runtime-коде")
        raise BackendError(f"выражение {type(e).__name__} не поддержано")

    def expr_sub(self, e, env):
        if isinstance(e, A.Var):
            return f"({env[e.name]})" if e.name in env else java_name(e.name)
        if isinstance(e, A.Index):
            array = env.get(e.array, java_name(e.array))
            return f"({array}).get({self.expr_sub(e.index, env)})"
        if isinstance(e, A.Call):
            args = ", ".join(self.expr_sub(a, env) for a in e.args)
            if e.name == "length": return f"({args}).length()"
            return f"{self.class_name}.{java_name(e.name)}({args})"
        if isinstance(e, A.FormulaRef):
            f = self.formulas[e.name]
            return self.expr_sub(f.body, {p.name: self.expr_sub(a, env) for p, a in zip(f.params, e.args)})
        if isinstance(e, A.IntLit): return str(e.value)
        if isinstance(e, A.BoolLit): return "true" if e.value else "false"
        if isinstance(e, A.Neg): return f"(-{self.expr_sub(e.operand, env)})"
        if isinstance(e, A.Not): return f"(!{self.expr_sub(e.operand, env)})"
        if isinstance(e, (A.Binary, A.Compare, A.Logical)):
            op = {"and": "&&", "or": "||"}.get(e.op, e.op)
            if e.op == "->": return f"(!({self.expr_sub(e.left, env)}) || ({self.expr_sub(e.right, env)}))"
            return f"({self.expr_sub(e.left, env)} {op} {self.expr_sub(e.right, env)})"
        return self.expr(e)


def generate_java(module, class_name, runtime_asserts=False):
    return Generator(module, class_name, runtime_asserts).generate()
