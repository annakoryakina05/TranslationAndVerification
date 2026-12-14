"""Weakest-precondition verification for scalar Funny contracts, using SMT-LIB bit-vectors."""
from __future__ import annotations

import re

from funny_parser import ast as A


class VerifyError(ValueError):
    pass


def bv(n):
    return f"(_ bv{int(n) % (1 << 32)} 32)"


class Encoder:
    def __init__(self, formulas):
        self.formulas = formulas

    def expr(self, e, env=None):
        env = env or {}
        if isinstance(e, A.IntLit): return bv(e.value)
        if isinstance(e, A.BoolLit): return "true" if e.value else "false"
        if isinstance(e, A.Var):
            name = env.get(e.name, e.name)
            return name
        if isinstance(e, A.Neg): return f"(bvneg {self.expr(e.operand, env)})"
        if isinstance(e, A.Not): return f"(not {self.expr(e.operand, env)})"
        if isinstance(e, (A.Binary, A.Compare, A.Logical)):
            l, r = self.expr(e.left, env), self.expr(e.right, env)
            ops = {"+": "bvadd", "-": "bvsub", "*": "bvmul", "/": "bvsdiv",
                   "==": "=", "!=": "distinct", "<": "bvslt", "<=": "bvsle",
                   ">": "bvsgt", ">=": "bvsge", "and": "and", "or": "or", "->": "=>"}
            if e.op not in ops: raise VerifyError(f"оператор '{e.op}' не поддерживается в SMT")
            return f"({ops[e.op]} {l} {r})"
        if isinstance(e, A.FormulaRef):
            f = self.formulas.get(e.name)
            if f is None: raise VerifyError(f"формула '{e.name}' не найдена")
            return self.expr(f.body, {**env, **{p.name: self.expr(a, env) for p, a in zip(f.params, e.args)}})
        if isinstance(e, A.Quantifier):
            q = "forall" if e.quant == "forall" else "exists"
            name = f"q_{e.var.name}_{e.line}_{e.col}"
            sort = "(_ BitVec 32)" if e.var.type == "int" else "Bool"
            return f"({q} (({name} {sort})) {self.expr(e.body, {**env, e.var.name: name})})"
        if isinstance(e, A.Call):
            raise VerifyError(f"вызов '{e.name}' в условиях пока нельзя представить в SMT")
        if isinstance(e, (A.Index, A.ArrayStore, A.Var)) and getattr(e, "ty", None) == "int[]":
            raise VerifyError("SMT-верификатор текущей версии поддерживает скалярные контракты")
        raise VerifyError(f"выражение {type(e).__name__} не поддерживается в SMT")

    def substitute(self, e, env):
        """Capture avoiding substitution for variable assignments."""
        return self.expr(e, env)


def collect_vars(f):
    vars_ = {}
    for v in f.params + f.returns + f.uses:
        if v.type == "int[]": raise VerifyError("SMT-верификатор текущей версии поддерживает скалярные контракты")
        vars_[v.name] = "(_ BitVec 32)"
    return vars_


def wp_only(s, post, enc):
    """WP used to carry a later obligation backwards through a statement."""
    if isinstance(s, A.Block):
        q = post
        for stmt in reversed(s.stmts): q = wp_only(stmt, q, enc)
        return q
    if isinstance(s, A.Assign):
        if len(s.targets) != 1 or isinstance(s.value, A.ArrayStore):
            raise VerifyError("SMT weakest-precondition поддерживает одиночные скалярные присваивания")
        rhs = enc.expr(s.value)
        return subst_smt(post, s.targets[0], rhs)
    if isinstance(s, A.Assert): return f"(and {enc.expr(s.pred)} {post})"
    if isinstance(s, A.Assume): return f"(=> {enc.expr(s.pred)} {post})"
    if isinstance(s, A.If):
        t = wp_only(s.then, post, enc)
        e = wp_only(s.otherwise, post, enc) if s.otherwise else post
        c = enc.expr(s.cond)
        return f"(and (=> {c} {t}) (=> (not {c}) {e}))"
    if isinstance(s, A.While):
        if s.invariant is None:
            raise VerifyError(f"while без invariant в {s.line}:{s.col}")
        inv, cond = enc.expr(s.invariant), enc.expr(s.cond)
        return f"(and {inv} (=> (not {cond}) {post}))"
    raise VerifyError(f"оператор {type(s).__name__} не поддерживается в SMT")


def wp_stmt(s, post, enc):
    """Return (weakest precondition, extra loop obligations) for one statement."""
    if isinstance(s, A.Block):
        q, obligations = post, []
        for stmt in reversed(s.stmts):
            q, own = wp_stmt(stmt, q, enc)
            # A loop VC created later in the block must be pulled through every
            # earlier statement, just like the function's final postcondition.
            obligations = [(label, wp_only(stmt, goal, enc)) for label, goal in obligations]
            obligations.extend(own)
        return q, obligations
    if isinstance(s, A.If):
        t, tobs = wp_stmt(s.then, post, enc)
        e, eobs = wp_stmt(s.otherwise, post, enc) if s.otherwise else (post, [])
        cond = enc.expr(s.cond)
        obligations = [(label, f"(=> {cond} {goal})") for label, goal in tobs]
        obligations += [(label, f"(=> (not {cond}) {goal})") for label, goal in eobs]
        return f"(and (=> {cond} {t}) (=> (not {cond}) {e}))", obligations
    if isinstance(s, A.While):
        if s.invariant is None:
            raise VerifyError(f"while без invariant в {s.line}:{s.col}")
        inv, cond = enc.expr(s.invariant), enc.expr(s.cond)
        preservation, body_obs = wp_stmt(s.body, inv, enc)
        obligations = [(f"{s.line}:{s.col} invariant-init", inv),
                       (f"{s.line}:{s.col} invariant-preservation",
                        f"(=> (and {inv} {cond}) {preservation})")]
        obligations += [(label, f"(=> (and {inv} {cond}) {goal})") for label, goal in body_obs]
        return f"(and {inv} (=> (not {cond}) {post}))", obligations
    return wp_only(s, post, enc), []


def subst_smt(term, name, replacement):
    # SMT symbols are source identifiers, all matched as complete atoms.
    return re.sub(rf"(?<![A-Za-z0-9_.$-]){re.escape(name)}(?![A-Za-z0-9_.$-])",
                  lambda _: f"({replacement})", term)


def verification_conditions(module):
    formulas = {d.name: d for d in module.decls if isinstance(d, A.Formula)}
    enc = Encoder(formulas)
    result = []
    for f in (d for d in module.decls if isinstance(d, A.Function)):
        try:
            vars_ = collect_vars(f)
            obligations = []
            post = enc.expr(f.ensures) if f.ensures is not None else "true"
            pre = enc.expr(f.requires) if f.requires is not None else "true"
            initial = [f"(= {v.name} {bv(0)})" for v in f.returns + f.uses]
            entry = f"(and {pre} {' '.join(initial)})" if initial else pre
            body_wp, obligations = wp_stmt(f.body, post, enc)
            obligations.append((f"{f.name} postcondition/assertions", f"(=> {entry} {body_wp})"))
            for label, valid in obligations:
                if label.endswith("invariant-init"):
                    valid = f"(=> {entry} {valid})"
                names = dict(vars_)
                # Bound declarations must be before the assertion, including names used only in formulas.
                smt = ["(set-logic BV)", "(set-option :produce-models true)"]
                for name, sort in names.items(): smt.append(f"(declare-const {name} {sort})")
                smt += [f"(assert (not {valid}))", "(check-sat)", "(get-model)"]
                result.append({"function": f.name, "obligation": label, "smt2": "\n".join(smt) + "\n"})
        except VerifyError as e:
            result.append({"function": f.name, "error": str(e)})
    return result
