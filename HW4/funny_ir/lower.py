from funny_parser import ast as A

from .ir import Block, Const, Function, Instr, Module, Temp, Var

CMP = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
ARITH = {"+": "add", "-": "sub", "*": "mul", "/": "div"}


class Lowering:
    def __init__(self, fn):
        self.fn = fn
        self.code = []
        self.temp_no = 0
        self.label_no = 0

    def temp(self):
        self.temp_no += 1
        return Temp(self.temp_no)

    def label(self, hint):
        self.label_no += 1
        return f"L{self.label_no}_{hint}"

    def emit(self, op, dsts=(), args=(), labels=(), name=None):
        self.code.append(Instr(op, list(dsts), list(args), list(labels), name))

    def place(self, label):
        self.code.append(Instr("label", labels=[label]))

    def run(self):
        f = self.fn
        self.place("entry")
        self.stmt(f.body)
        self.emit("ret", args=[Var(r.name) for r in f.returns])
        types = {v.name: v.type for v in f.params + f.returns + f.uses}
        return self.code, types

    def expr(self, e, dst=None):
        if isinstance(e, A.IntLit):
            return self._to(dst, Const(e.value))
        if isinstance(e, A.Var):
            return self._to(dst, Var(e.name))
        if isinstance(e, A.Neg):
            if isinstance(e.operand, A.IntLit):            
                return self._to(dst, Const(-e.operand.value))
            a = self.expr(e.operand)
            d = dst or self.temp()
            self.emit("neg", [d], [a])
            return d
        if isinstance(e, A.Binary):
            a = self.expr(e.left)
            b = self.expr(e.right)
            d = dst or self.temp()
            self.emit(ARITH[e.op], [d], [a, b])
            return d
        if isinstance(e, A.Index):
            i = self.expr(e.index)
            d = dst or self.temp()
            self.emit("load", [d], [Var(e.array), i])
            return d
        if isinstance(e, A.Call):
            args = [self.expr(a) for a in e.args]
            d = dst or self.temp()
            if e.name == "length":
                self.emit("len", [d], args)
            else:
                self.emit("call", [d], args, name=e.name)
            return d
        if isinstance(e, (A.Compare, A.Logical, A.Not, A.BoolLit)):
            d = dst or self.temp()
            lt, lf, le = self.label("true"), self.label("false"), self.label("end")
            self.cond(e, lt, lf)
            self.place(lt)
            self.emit("copy", [d], [Const(1)])
            self.emit("goto", labels=[le])
            self.place(lf)
            self.emit("copy", [d], [Const(0)])
            self.place(le)
            return d
        raise NotImplementedError(f"выражение {type(e).__name__} нельзя скомпилировать")

    def _to(self, dst, operand):
        if dst is None:
            return operand
        self.emit("copy", [dst], [operand])
        return dst

    def cond(self, e, lt, lf):
        if isinstance(e, A.BoolLit):
            self.emit("goto", labels=[lt if e.value else lf])
        elif isinstance(e, A.Compare):
            a = self.expr(e.left)
            b = self.expr(e.right)
            t = self.temp()
            self.emit(CMP[e.op], [t], [a, b])
            self.emit("cbr", args=[t], labels=[lt, lf])
        elif isinstance(e, A.Not):
            self.cond(e.operand, lf, lt)
        elif isinstance(e, A.Logical):
            mid = self.label("rhs")
            if e.op == "and":
                self.cond(e.left, mid, lf)
            elif e.op == "or":
                self.cond(e.left, lt, mid)
            else:                                   
                self.cond(e.left, mid, lt)
            self.place(mid)
            self.cond(e.right, lt, lf)
        else:
            raise NotImplementedError(f"условие {type(e).__name__} нельзя скомпилировать")

    def stmt(self, s):
        if isinstance(s, A.Block):
            for st in s.stmts:
                self.stmt(st)
        elif isinstance(s, A.Assign):
            if len(s.targets) > 1:                                
                c = s.value
                args = [self.expr(a) for a in c.args]
                self.emit("call", [Var(t) for t in s.targets], args, name=c.name)
            elif isinstance(s.value, A.ArrayStore):                
                v = s.value
                i = self.expr(v.index)
                x = self.expr(v.value)
                self.emit("astore", [Var(v.array)], [Var(v.array), i, x])
            else:
                self.expr(s.value, Var(s.targets[0]))
        elif isinstance(s, A.If):
            lt, lend = self.label("then"), self.label("endif")
            lf = self.label("else") if s.otherwise is not None else lend
            self.cond(s.cond, lt, lf)
            self.place(lt)
            self.stmt(s.then)
            if s.otherwise is not None:
                self.emit("goto", labels=[lend])
                self.place(lf)
                self.stmt(s.otherwise)
            self.place(lend)
        elif isinstance(s, A.While):
            lh, lb, lx = self.label("while"), self.label("body"), self.label("endwhile")
            self.place(lh)
            self.cond(s.cond, lb, lx)
            self.place(lb)
            self.stmt(s.body)
            self.emit("goto", labels=[lh])
            self.place(lx)
        elif isinstance(s, A.Assert):
            if executable(s.pred):
                ok, fail = self.label("assert_ok"), self.label("assert_fail")
                self.cond(s.pred, ok, fail)
                self.place(fail)
                self.emit("trap", name=f"assert нарушен ({s.line}:{s.col})")
                self.place(ok)
        elif isinstance(s, A.Assume):
            pass                                                  


def executable(e):
    if isinstance(e, (A.Quantifier, A.FormulaRef)):
        return False
    if isinstance(e, (A.Logical, A.Compare, A.Binary)):
        return executable(e.left) and executable(e.right)
    if isinstance(e, (A.Not, A.Neg)):
        return executable(e.operand)
    if isinstance(e, A.Call):
        return all(executable(a) for a in e.args)
    if isinstance(e, A.Index):
        return executable(e.index)
    return True


def build_cfg(name, code, types, params, returns, local_names, next_temp):
    blocks, cur = {}, None
    anon = 0

    def new_block(label):
        b = Block(label)
        blocks[label] = b
        return b

    for ins in code:
        if ins.op == "label":
            lab = ins.labels[0]
            if cur is not None and cur.term is None:
                cur.term = Instr("goto", labels=[lab])         
            cur = new_block(lab)
            continue
        if cur is None or cur.term is not None:                
            anon += 1
            cur = new_block(f"B{anon}_dead")
        if ins.op in ("goto", "cbr", "ret", "trap"):
            cur.term = ins
        else:
            cur.instrs.append(ins)
    if cur is not None and cur.term is None:
        cur.term = Instr("ret", args=[Var(r) for r in returns])
    return Function(name, params, returns, local_names, types, blocks, "entry", next_temp)


def lower_module(module):
    funcs = {}
    for d in module.decls:
        if not isinstance(d, A.Function):
            continue
        lw = Lowering(d)
        code, types = lw.run()
        funcs[d.name] = build_cfg(d.name, code, types, [p.name for p in d.params],
                                  [r.name for r in d.returns], [u.name for u in d.uses],
                                  lw.temp_no + 1)
    return Module(funcs)
