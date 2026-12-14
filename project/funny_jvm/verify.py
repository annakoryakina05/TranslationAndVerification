"""Weakest-precondition verification for Funny contracts, using SMT-LIB bit-vectors and arrays."""
from __future__ import annotations

import re

from funny_parser import ast as A


class VerifyError(ValueError):
    pass


def bv(n):
    return f"(_ bv{int(n) % (1 << 32)} 32)"


class Encoder:
    def __init__(self, formulas, function):
        self.formulas = formulas
        self.var_types = {v.name: v.type for v in function.params + function.returns + function.uses}
        self._lambda_id = 0

    @staticmethod
    def scalar(name): return "v_" + name

    @staticmethod
    def array(name): return "arr_" + name, "len_" + name

    def array_pair(self, name, env):
        value = env.get(name)
        if isinstance(value, tuple): return value
        if self.var_types.get(name) == "int[]": return self.array(name)
        raise VerifyError(f"'{name}' не является массивом в SMT")

    def arg_array_pair(self, arg, env):
        if not isinstance(arg, A.Var):
            raise VerifyError("SMT-передача массива поддерживается только для переменной")
        return self.array_pair(arg.name, env)

    def expr(self, e, env=None):
        env = env or {}
        if isinstance(e, A.IntLit): return bv(e.value)
        if isinstance(e, A.BoolLit): return "true" if e.value else "false"
        if isinstance(e, A.Var):
            value = env.get(e.name)
            if isinstance(value, tuple): raise VerifyError("массив нельзя использовать как скаляр")
            if value is not None: return value
            if self.var_types.get(e.name) == "int[]": raise VerifyError("массив допустим только в length, индексе или присваивании")
            return self.scalar(e.name)
        if isinstance(e, A.Index):
            arr, _ = self.array_pair(e.array, env)
            return f"(select {arr} {self.expr(e.index, env)})"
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
            local = dict(env)
            for p, arg in zip(f.params, e.args):
                local[p.name] = self.arg_array_pair(arg, env) if p.type == "int[]" else self.expr(arg, env)
            return self.expr(f.body, local)
        if isinstance(e, A.Quantifier):
            q = "forall" if e.quant == "forall" else "exists"
            name = f"q_{e.var.name}_{e.line}_{e.col}"
            sort = "(_ BitVec 32)" if e.var.type == "int" else "Bool"
            return f"({q} (({name} {sort})) {self.expr(e.body, {**env, e.var.name: name})})"
        if isinstance(e, A.Call):
            if e.name == "length" and len(e.args) == 1:
                _, length = self.arg_array_pair(e.args[0], env)
                return length
            raise VerifyError(f"вызов '{e.name}' в условиях пока нельзя представить в SMT")
        if isinstance(e, A.ArrayStore):
            raise VerifyError("обновление массива допустимо только как присваивание")
        raise VerifyError(f"выражение {type(e).__name__} не поддерживается в SMT")

    def safe(self, e, env=None):
        """Condition for normal evaluation (array bounds and nonzero divisors)."""
        env = env or {}
        t = "true"
        if isinstance(e, (A.IntLit, A.BoolLit, A.Var)): return t
        if isinstance(e, A.Index):
            arr, length = self.array_pair(e.array, env)
            i = self.expr(e.index, env)
            return f"(and {self.safe(e.index, env)} (bvsge {i} {bv(0)}) (bvslt {i} {length}))"
        if isinstance(e, A.ArrayStore):
            i = self.expr(e.index, env)
            return f"(and {self.safe(e.index, env)} (bvsge {i} {bv(0)}) {self.safe(e.value, env)})"
        if isinstance(e, A.Call):
            if e.name == "length": return t
            raise VerifyError(f"вызов '{e.name}' в условиях пока нельзя представить в SMT")
        if isinstance(e, A.Neg): return self.safe(e.operand, env)
        if isinstance(e, A.Not): return self.safe(e.operand, env)
        if isinstance(e, (A.Binary, A.Compare, A.Logical)):
            l, r = self.safe(e.left, env), self.safe(e.right, env)
            if e.op == "and": return f"(and {l} (=> {self.expr(e.left, env)} {r}))"
            if e.op == "or": return f"(and {l} (=> (not {self.expr(e.left, env)}) {r}))"
            if e.op == "->": return f"(and {l} (=> {self.expr(e.left, env)} {r}))"
            extra = f"(distinct {self.expr(e.right, env)} {bv(0)})" if e.op == "/" else t
            return f"(and {l} {r} {extra})"
        if isinstance(e, A.FormulaRef):
            f = self.formulas.get(e.name)
            if f is None: raise VerifyError(f"формула '{e.name}' не найдена")
            local = dict(env)
            for p, arg in zip(f.params, e.args):
                local[p.name] = self.arg_array_pair(arg, env) if p.type == "int[]" else self.expr(arg, env)
            return self.safe(f.body, local)
        if isinstance(e, A.Quantifier):
            qname = f"q_{e.var.name}_{e.line}_{e.col}"
            return f"(forall (({qname} (_ BitVec 32))) {self.safe(e.body, {**env, e.var.name: qname})})"
        raise VerifyError(f"выражение {type(e).__name__} не поддерживается в SMT")

    def array_store(self, e):
        arr, length = self.array_pair(e.array, {})
        idx, value = self.expr(e.index), self.expr(e.value)
        self._lambda_id += 1
        k = f"idx_{e.line}_{e.col}_{self._lambda_id}"
        zero = bv(0)
        gap = f"(and (bvsge {idx} {length}) (bvsge {k} {length}) (bvslt {k} {idx}))"
        contents = (f"(lambda (({k} (_ BitVec 32))) (ite (= {k} {idx}) {value} "
                    f"(ite {gap} {zero} (select {arr} {k}))))")
        new_len = f"(ite (bvsge {idx} {length}) (bvadd {idx} {bv(1)}) {length})"
        safe = self.safe(e)
        return contents, new_len, safe


def collect_vars(f):
    vars_ = {}
    for v in f.params + f.returns + f.uses:
        if v.type == "int[]":
            arr, length = Encoder.array(v.name)
            vars_[arr] = "(Array (_ BitVec 32) (_ BitVec 32))"
            vars_[length] = "(_ BitVec 32)"
        else:
            vars_[Encoder.scalar(v.name)] = "(_ BitVec 32)"
    return vars_


def wp_only(s, post, enc):
    """WP used to carry a later obligation backwards through a statement."""
    if isinstance(s, A.Block):
        q = post
        for stmt in reversed(s.stmts): q = wp_only(stmt, q, enc)
        return q
    if isinstance(s, A.Assign):
        if len(s.targets) != 1:
            raise VerifyError("SMT weakest-precondition пока не поддерживает кортежное присваивание")
        target, value = s.targets[0], s.value
        if isinstance(value, A.ArrayStore):
            arr, length, safe = enc.array_store(value)
            return f"(and {safe} {subst_array(post, target, arr, length)})"
        if enc.var_types.get(target) == "int[]":
            arr, length = enc.arg_array_pair(value, {})
            return subst_array(post, target, arr, length)
        rhs = enc.expr(value)
        return f"(and {enc.safe(value)} {subst_smt(post, enc.scalar(target), rhs)})"
    if isinstance(s, A.Assert): return f"(and {enc.safe(s.pred)} {enc.expr(s.pred)} {post})"
    if isinstance(s, A.Assume): return f"(and {enc.safe(s.pred)} (=> {enc.expr(s.pred)} {post}))"
    if isinstance(s, A.If):
        t = wp_only(s.then, post, enc)
        e = wp_only(s.otherwise, post, enc) if s.otherwise else post
        c = enc.expr(s.cond)
        return f"(and {enc.safe(s.cond)} (=> {c} {t}) (=> (not {c}) {e}))"
    if isinstance(s, A.While):
        if s.invariant is None:
            raise VerifyError(f"while без invariant в {s.line}:{s.col}")
        inv, cond = enc.expr(s.invariant), enc.expr(s.cond)
        return f"(and {enc.safe(s.invariant)} {enc.safe(s.cond)} {inv} (=> (not {cond}) {post}))"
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
        obligations = [(label, f"(=> (and {enc.safe(s.cond)} {cond}) {goal})") for label, goal in tobs]
        obligations += [(label, f"(=> (and {enc.safe(s.cond)} (not {cond})) {goal})") for label, goal in eobs]
        return f"(and {enc.safe(s.cond)} (=> {cond} {t}) (=> (not {cond}) {e}))", obligations
    if isinstance(s, A.While):
        if s.invariant is None:
            raise VerifyError(f"while без invariant в {s.line}:{s.col}")
        inv, cond = enc.expr(s.invariant), enc.expr(s.cond)
        preservation, body_obs = wp_stmt(s.body, inv, enc)
        inv_safe, cond_safe = enc.safe(s.invariant), enc.safe(s.cond)
        obligations = [(f"{s.line}:{s.col} invariant-init", f"(and {inv_safe} {cond_safe} {inv})"),
                       (f"{s.line}:{s.col} invariant-preservation",
                        f"(=> (and {inv_safe} {cond_safe} {inv} {cond}) {preservation})")]
        obligations += [(label, f"(=> (and {inv_safe} {cond_safe} {inv} {cond}) {goal})") for label, goal in body_obs]
        return f"(and {inv_safe} {cond_safe} {inv} (=> (not {cond}) {post}))", obligations
    return wp_only(s, post, enc), []


def subst_smt(term, name, replacement):
    # SMT symbols are source identifiers, all matched as complete atoms.
    return re.sub(rf"(?<![A-Za-z0-9_.$-]){re.escape(name)}(?![A-Za-z0-9_.$-])",
                  lambda _: replacement, term)


def subst_array(term, name, contents, length):
    arr, size = Encoder.array(name)
    term = subst_smt(term, arr, contents)
    return subst_smt(term, size, length)


def verification_conditions(module):
    formulas = {d.name: d for d in module.decls if isinstance(d, A.Formula)}
    result = []
    for f in (d for d in module.decls if isinstance(d, A.Function)):
        try:
            enc = Encoder(formulas, f)
            vars_ = collect_vars(f)
            post = (f"(and {enc.safe(f.ensures)} {enc.expr(f.ensures)})"
                    if f.ensures is not None else "true")
            pre = enc.expr(f.requires) if f.requires is not None else "true"
            wellformed = [f"(bvsge len_{v.name} {bv(0)})" for v in f.params if v.type == "int[]"]
            initial = []
            for v in f.returns + f.uses:
                if v.type == "int[]":
                    initial.append(f"(= len_{v.name} {bv(0)})")
                else:
                    initial.append(f"(= {enc.scalar(v.name)} {bv(0)})")
            entry_parts = wellformed + [pre] + initial
            entry = f"(and {' '.join(entry_parts)})"
            body_wp, obligations = wp_stmt(f.body, post, enc)
            if f.requires is not None:
                obligations.insert(0, (f"{f.name} requires-definedness",
                                       f"(=> (and {' '.join(wellformed) or 'true'}) {enc.safe(f.requires)})"))
            obligations.append((f"{f.name} postcondition/assertions", f"(=> {entry} {body_wp})"))
            for label, valid in obligations:
                if label.endswith("invariant-init"):
                    valid = f"(=> {entry} {valid})"
                elif not label.endswith("requires-definedness"):
                    # Requires constrain every reachable point in the body;
                    # they mention parameters only, which Funny makes immutable.
                    assumptions = wellformed + [pre]
                    valid = f"(=> (and {' '.join(assumptions)}) {valid})"
                names = dict(vars_)
                # Bound declarations must be before the assertion, including names used only in formulas.
                smt = ["(set-logic ALL)", "(set-option :produce-models true)"]
                for name, sort in names.items(): smt.append(f"(declare-const {name} {sort})")
                smt += [f"(assert (not {valid}))", "(check-sat)", "(get-model)"]
                result.append({"function": f.name, "obligation": label, "smt2": "\n".join(smt) + "\n"})
        except VerifyError as e:
            result.append({"function": f.name, "error": str(e)})
    return result
