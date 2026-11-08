from funny_parser import ast as A

from .ir import Const, Var
from .lower import CMP, executable
from .semantics import Trap, arith

MAX_DEPTH = 150


class Timeout(Exception):
    pass


def default(t):
    return [] if t == "int[]" else 0


def outcome(fn):
    try:
        return ("ok", fn())
    except Trap as e:
        return ("trap", str(e).split(" (")[0])
    except Timeout:
        return ("timeout", None)
    except RecursionError:
        return ("timeout", None)


class IRInterpreter:
    def __init__(self, module, fuel=200_000):
        self.m = module
        self.fuel = fuel
        self.steps = 0

    def tick(self):
        self.steps += 1
        if self.steps > self.fuel:
            raise Timeout()

    def call(self, name, args, depth=0):
        if depth > MAX_DEPTH:
            raise Timeout()
        f = self.m.functions[name]
        env = {Var(v): default(t) for v, t in f.types.items()}
        env.update(zip([Var(p) for p in f.params], args))
        label = f.entry
        while True:
            b = f.blocks[label]
            for ins in b.instrs:
                self.tick()
                self.exec(ins, env, depth)
            t = b.term
            self.tick()
            if t.op == "goto":
                label = t.labels[0]
            elif t.op == "cbr":
                label = t.labels[0] if self.val(t.args[0], env) != 0 else t.labels[1]
            elif t.op == "ret":
                return [self.val(a, env) for a in t.args]
            elif t.op == "trap":
                raise Trap(t.name)

    def val(self, x, env):
        return x.value if isinstance(x, Const) else env[x]

    def exec(self, ins, env, depth):
        op, a = ins.op, [self.val(x, env) for x in ins.args]
        if op == "copy":
            res = a[0]
        elif op == "neg" or op in CMP.values() or op in ("add", "sub", "mul", "div"):
            res = arith(op, *a)
        elif op == "load":
            arr, i = a
            if not 0 <= i < len(arr):
                raise Trap("выход за границы массива")
            res = arr[i]
        elif op == "astore":
            arr, i, v = a
            if not 0 <= i < len(arr):
                raise Trap("выход за границы массива")
            res = list(arr)
            res[i] = v
        elif op == "len":
            res = len(a[0])
        elif op == "call":
            vals = self.call(ins.name, a, depth + 1)
            for d, v in zip(ins.dsts, vals):
                env[d] = v
            return
        else:
            raise ValueError(op)
        env[ins.dsts[0]] = res


def run_ir(module, fname, args, fuel=200_000):
    it = IRInterpreter(module, fuel)
    return outcome(lambda: it.call(fname, args)), it.steps


class ASTInterpreter:

    def __init__(self, module, fuel=200_000):
        self.funcs = {d.name: d for d in module.decls if isinstance(d, A.Function)}
        self.fuel = fuel
        self.steps = 0

    def tick(self):
        self.steps += 1
        if self.steps > self.fuel:
            raise Timeout()

    def call(self, name, args, depth=0):
        if depth > MAX_DEPTH:
            raise Timeout()
        f = self.funcs[name]
        env = {v.name: default(v.type) for v in f.params + f.returns + f.uses}
        env.update(zip([p.name for p in f.params], args))
        self.stmt(f.body, env, depth)
        return [env[r.name] for r in f.returns]

    def stmt(self, s, env, depth):
        self.tick()
        if isinstance(s, A.Block):
            for st in s.stmts:
                self.stmt(st, env, depth)
        elif isinstance(s, A.Assign):
            v = s.value
            if len(s.targets) > 1:
                vals = self.call(v.name, [self.expr(x, env, depth) for x in v.args], depth + 1)
                for t, x in zip(s.targets, vals):
                    env[t] = x
            elif isinstance(v, A.ArrayStore):
                i = self.expr(v.index, env, depth)
                x = self.expr(v.value, env, depth)
                arr = env[v.array]
                if not 0 <= i < len(arr):
                    raise Trap("выход за границы массива")
                arr = list(arr)
                arr[i] = x
                env[v.array] = arr
            else:
                env[s.targets[0]] = self.expr(v, env, depth)
        elif isinstance(s, A.If):
            if self.expr(s.cond, env, depth):
                self.stmt(s.then, env, depth)
            elif s.otherwise is not None:
                self.stmt(s.otherwise, env, depth)
        elif isinstance(s, A.While):
            while self.expr(s.cond, env, depth):
                self.tick()
                self.stmt(s.body, env, depth)
        elif isinstance(s, A.Assert):
            if executable(s.pred) and not self.expr(s.pred, env, depth):
                raise Trap("assert нарушен")

    def expr(self, e, env, depth):
        self.tick()
        if isinstance(e, A.IntLit):
            return e.value
        if isinstance(e, A.BoolLit):
            return int(e.value)
        if isinstance(e, A.Var):
            return env[e.name]
        if isinstance(e, A.Neg):
            if isinstance(e.operand, A.IntLit):
                return -e.operand.value
            return arith("neg", self.expr(e.operand, env, depth))
        if isinstance(e, A.Binary):
            a = self.expr(e.left, env, depth)
            b = self.expr(e.right, env, depth)
            return arith({"+": "add", "-": "sub", "*": "mul", "/": "div"}[e.op], a, b)
        if isinstance(e, A.Compare):
            a = self.expr(e.left, env, depth)
            b = self.expr(e.right, env, depth)
            return arith(CMP[e.op], a, b)
        if isinstance(e, A.Not):
            return int(not self.expr(e.operand, env, depth))
        if isinstance(e, A.Logical):
            a = self.expr(e.left, env, depth)
            if e.op == "and":
                return int(bool(a) and bool(self.expr(e.right, env, depth)))
            if e.op == "or":
                return int(bool(a) or bool(self.expr(e.right, env, depth)))
            return int((not a) or bool(self.expr(e.right, env, depth)))
        if isinstance(e, A.Index):
            arr = env[e.array]
            i = self.expr(e.index, env, depth)
            if not 0 <= i < len(arr):
                raise Trap("выход за границы массива")
            return arr[i]
        if isinstance(e, A.Call):
            args = [self.expr(a, env, depth) for a in e.args]
            if e.name == "length":
                return len(args[0])
            return self.call(e.name, args, depth + 1)[0]
        raise NotImplementedError(type(e).__name__)


def run_ast(module, fname, args, fuel=200_000):
    it = ASTInterpreter(module, fuel)
    return outcome(lambda: it.call(fname, args)), it.steps
