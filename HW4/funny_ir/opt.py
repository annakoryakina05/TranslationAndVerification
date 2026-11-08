from .ir import BINOPS, COMMUTATIVE, PURE, Const, Instr, is_reg
from .liveness import liveness
from .semantics import Trap, arith

PASSES = ["constprop", "algebra", "cse", "dce", "cleanup"]
MAX_ROUNDS = 10
FOLDABLE = set(BINOPS) | {"neg"}
CSE_OPS = set(BINOPS) | {"neg", "len", "load"}


def _copy(dst, src):
    return Instr("copy", [dst], [src])


def constprop_block(b):
    env, changes = {}, 0

    def res(x):
        return env.get(x, x) if is_reg(x) else x

    def kill(d):
        env.pop(d, None)
        for k in [k for k, v in env.items() if v == d]:
            del env[k]

    new = []
    for ins in b.instrs:
        args = [res(a) for a in ins.args]
        if args != ins.args:
            ins.args = args
            changes += 1
        if ins.op in FOLDABLE and all(isinstance(a, Const) for a in args):
            try:
                v = arith(ins.op, *[a.value for a in args])
                ins = _copy(ins.dst, Const(v))
                changes += 1
            except Trap:
                pass                                
        for d in ins.defs():
            kill(d)
        if ins.op == "copy" and ins.args[0] != ins.dst:
            env[ins.dst] = ins.args[0]
        new.append(ins)
    b.instrs = new
    t = b.term
    args = [res(a) for a in t.args]
    if args != t.args:
        t.args = args
        changes += 1
    if t.op == "cbr" and isinstance(t.args[0], Const):
        b.term = Instr("goto", labels=[t.labels[0] if t.args[0].value != 0 else t.labels[1]])
        changes += 1
    return changes


def simplify(ins):
    if ins.op == "copy" and ins.args[0] == ins.dst:
        return []                                    
    if ins.op not in BINOPS:
        return None
    d, (a, b) = ins.dst, ins.args

    def c(x, v):
        return isinstance(x, Const) and x.value == v

    op = ins.op
    if op == "add":
        if c(b, 0):
            return [_copy(d, a)]
        if c(a, 0):
            return [_copy(d, b)]
    elif op == "sub":
        if c(b, 0):
            return [_copy(d, a)]
        if a == b:
            return [_copy(d, Const(0))]
        if c(a, 0):
            return [Instr("neg", [d], [b])]
    elif op == "mul":
        for x, y in ((a, b), (b, a)):
            if c(y, 1):
                return [_copy(d, x)]
            if c(y, 0):
                return [_copy(d, Const(0))]
            if c(y, -1):
                return [Instr("neg", [d], [x])]
            if c(y, 2):
                return [Instr("add", [d], [x, x])]  
    elif op == "div":
        if c(b, 1):
            return [_copy(d, a)]
        if c(b, -1):
            return [Instr("neg", [d], [a])]
    elif a == b and is_reg(a):                      
        return [_copy(d, Const(1 if op in ("eq", "le", "ge") else 0))]
    return None


def algebra_block(b):
    new, changes = [], 0
    for ins in b.instrs:
        r = simplify(ins)
        if r is None:
            new.append(ins)
        else:
            new.extend(r)
            changes += 1
    b.instrs = new
    t = b.term
    if t.op == "cbr" and t.labels[0] == t.labels[1]:
        b.term = Instr("goto", labels=[t.labels[0]])
        changes += 1
    return changes


def cse_block(b):
    table, changes, new = {}, 0, []
    for ins in b.instrs:
        key = None
        if ins.op in CSE_OPS:
            args = tuple(ins.args)
            if ins.op in COMMUTATIVE:
                args = tuple(sorted(args, key=str))
            key = (ins.op, args)
            holder = table.get(key)
            if holder is not None and holder != ins.dst:
                ins = _copy(ins.dst, holder)
                changes += 1
        for d in ins.defs():
            for k in [k for k, v in table.items() if v == d or d in k[1]]:
                del table[k]
        if key is not None and ins.op != "copy" and ins.dst not in key[1]:
            table[key] = ins.dst
        new.append(ins)
    b.instrs = new
    return changes


def dce_function(f):
    changes = 0
    while True:
        _, live_out = liveness(f)
        removed = 0
        for l, b in f.blocks.items():
            live = set(live_out[l])
            live |= set(b.term.uses())
            keep = []
            for ins in reversed(b.instrs):
                defs = ins.defs()
                if ins.op in PURE and defs and not (set(defs) & live):
                    removed += 1
                    continue
                live -= set(defs)
                live |= set(ins.uses())
                keep.append(ins)
            b.instrs = list(reversed(keep))
        removed += coalesce_copies(f)
        changes += removed
        if not removed:
            return changes


def coalesce_copies(f):
    from .ir import Temp
    _, live_out = liveness(f)
    n = 0
    for l, b in f.blocks.items():
        live = set(live_out[l]) | set(b.term.uses())
        after = [None] * len(b.instrs)
        for k in range(len(b.instrs) - 1, -1, -1):
            after[k] = set(live)
            live -= set(b.instrs[k].defs())
            live |= set(b.instrs[k].uses())
        new, k = [], 0
        while k < len(b.instrs):
            ins = b.instrs[k]
            nxt = b.instrs[k + 1] if k + 1 < len(b.instrs) else None
            if (nxt is not None and nxt.op == "copy" and len(ins.dsts) == 1 and ins.op != "call"
                    and isinstance(ins.dst, Temp) and nxt.args[0] == ins.dst
                    and ins.dst not in after[k + 1]):
                merged = ins.copy()
                merged.dsts = [nxt.dst]
                new.append(merged)
                k += 2
                n += 1
                continue
            new.append(ins)
            k += 1
        b.instrs = new
    return n


def cleanup_function(f):
    changes = 0
    while True:
        changed = 0
        for l, b in list(f.blocks.items()):
            if l == f.entry or b.instrs or b.term.op != "goto" or b.term.labels[0] == l:
                continue
            target = b.term.labels[0]
            for other in f.blocks.values():
                t = other.term
                if l in t.labels:
                    t.labels = [target if x == l else x for x in t.labels]
                    changed += 1
        for b in f.blocks.values():
            t = b.term
            if t.op == "cbr" and t.labels[0] == t.labels[1]:
                b.term = Instr("goto", labels=[t.labels[0]])
                changed += 1
        seen, stack = {f.entry}, [f.entry]
        while stack:
            for s in f.blocks[stack.pop()].succs():
                if s not in seen:
                    seen.add(s)
                    stack.append(s)
        for l in [l for l in f.blocks if l not in seen]:
            del f.blocks[l]
            changed += 1
        preds = f.preds()
        for l in list(f.blocks):
            b = f.blocks.get(l)
            if b is None or b.term.op != "goto":
                continue
            s = b.term.labels[0]
            if s != l and s != f.entry and preds.get(s) == [l]:
                nb = f.blocks.pop(s)
                b.instrs += nb.instrs
                b.term = nb.term
                changed += 1
                preds = f.preds()
        changes += changed
        if not changed:
            return changes


def optimize_function(f, passes):
    stats = {p: 0 for p in PASSES}
    for _ in range(MAX_ROUNDS):
        round_changes = 0
        for p in PASSES:
            if p not in passes:
                continue
            if p == "constprop":
                n = sum(constprop_block(b) for b in f.blocks.values())
            elif p == "algebra":
                n = sum(algebra_block(b) for b in f.blocks.values())
            elif p == "cse":
                n = sum(cse_block(b) for b in f.blocks.values())
            elif p == "dce":
                n = dce_function(f)
            else:
                n = cleanup_function(f)
            stats[p] += n
            round_changes += n
        if not round_changes:
            break
    return stats


def optimize(module, passes=None):
    passes = set(PASSES if passes is None else passes)
    m = module.copy()
    stats = {}
    for name, f in m.functions.items():
        stats[name] = optimize_function(f, passes)
    return m, stats
