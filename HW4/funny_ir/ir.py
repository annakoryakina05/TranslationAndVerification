from dataclasses import dataclass, field
from typing import List, Optional

INT_MIN, INT_MAX = -(2 ** 31), 2 ** 31 - 1


@dataclass(frozen=True)
class Const:
    value: int

    def __str__(self):
        return str(self.value)


@dataclass(frozen=True)
class Var:
    name: str

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Temp:
    id: int

    def __str__(self):
        return f"t{self.id}"


def is_reg(x):
    return isinstance(x, (Var, Temp))


BINOPS = {"add": "+", "sub": "-", "mul": "*", "div": "/",
          "eq": "==", "ne": "!=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
COMMUTATIVE = {"add", "mul", "eq", "ne"}
UNOPS = {"neg"}
TERMINATORS = {"goto", "cbr", "ret", "trap"}
PURE = {"copy", "neg", "len"} | (set(BINOPS) - {"div"})
TRAPPING = {"div", "load", "astore"}
SIDE_EFFECTS = {"call"}


@dataclass
class Instr:
    op: str
    dsts: List = field(default_factory=list)
    args: List = field(default_factory=list)
    labels: List[str] = field(default_factory=list)  
    name: Optional[str] = None                       

    @property
    def dst(self):
        return self.dsts[0] if self.dsts else None

    def uses(self):
        return [a for a in self.args if is_reg(a)]

    def defs(self):
        return [d for d in self.dsts if is_reg(d)]

    def copy(self):
        return Instr(self.op, list(self.dsts), list(self.args), list(self.labels), self.name)

    def __str__(self):
        a = self.args
        d = ", ".join(map(str, self.dsts))
        if self.op == "copy":
            return f"{d} = {a[0]}"
        if self.op in BINOPS:
            return f"{d} = {a[0]} {BINOPS[self.op]} {a[1]}"
        if self.op == "neg":
            return f"{d} = neg {a[0]}"
        if self.op in ("load", "astore", "len"):
            return f"{d} = {self.op} " + ", ".join(map(str, a))
        if self.op == "call":
            call = f"call {self.name}(" + ", ".join(map(str, a)) + ")"
            return f"{d} = {call}" if d else call
        if self.op == "goto":
            return f"goto {self.labels[0]}"
        if self.op == "cbr":
            return f"if {a[0]} goto {self.labels[0]} else {self.labels[1]}"
        if self.op == "ret":
            return "ret " + ", ".join(map(str, a))
        if self.op == "trap":
            return f'trap "{self.name}"'
        if self.op == "label":
            return f"{self.labels[0]}:"
        return f"<{self.op}>"

    def to_dict(self):
        def opnd(x):
            if isinstance(x, Const):
                return {"const": x.value}
            if isinstance(x, Var):
                return {"var": x.name}
            return {"temp": x.id}
        d = {"op": self.op}
        if self.dsts:
            d["dst"] = [opnd(x) for x in self.dsts]
        if self.args:
            d["args"] = [opnd(x) for x in self.args]
        if self.labels:
            d["labels"] = list(self.labels)
        if self.name is not None:
            d["name"] = self.name
        return d


@dataclass
class Block:
    label: str
    instrs: List[Instr] = field(default_factory=list)  
    term: Optional[Instr] = None

    def all(self):
        return self.instrs + ([self.term] if self.term else [])

    def succs(self):
        t = self.term
        if t is None or t.op in ("ret", "trap"):
            return []
        return list(dict.fromkeys(t.labels))


@dataclass
class Function:
    name: str
    params: List[str]
    returns: List[str]
    locals: List[str]
    types: dict                       
    blocks: dict                     
    entry: str = "entry"
    next_temp: int = 1

    def copy(self):
        blocks = {l: Block(b.label, [i.copy() for i in b.instrs], b.term.copy() if b.term else None)
                  for l, b in self.blocks.items()}
        return Function(self.name, list(self.params), list(self.returns), list(self.locals),
                        dict(self.types), blocks, self.entry, self.next_temp)

    def preds(self):
        p = {l: [] for l in self.blocks}
        for l, b in self.blocks.items():
            for s in b.succs():
                if s in p:
                    p[s].append(l)
        return p

    def instructions(self):
        for b in self.blocks.values():
            yield from b.all()

    def temps(self):
        out = set()
        for i in self.instructions():
            out |= {x for x in i.dsts + i.args if isinstance(x, Temp)}
        return out


@dataclass
class Module:
    functions: dict                  

    def copy(self):
        return Module({n: f.copy() for n, f in self.functions.items()})


def format_function(f, show_preds=True):
    preds = f.preds()
    sig = f"function {f.name}(" + ", ".join(f"{p}: {f.types[p]}" for p in f.params) + ") -> (" + \
          ", ".join(f"{r}: {f.types[r]}" for r in f.returns) + ")"
    out = [sig]
    if f.locals:
        out.append("  locals: " + ", ".join(f"{v}: {f.types[v]}" for v in f.locals))
    for l, b in f.blocks.items():
        note = ""
        if show_preds:
            ps = preds[l]
            note = f"    ; preds: {', '.join(ps)}" if ps else ("    ; entry" if l == f.entry else "    ; unreachable")
        out.append(f"  {l}:{note}")
        for i in b.all():
            out.append(f"    {i}")
    return "\n".join(out)


def format_module(m):
    return "\n\n".join(format_function(f) for f in m.functions.values()) + "\n"


def module_to_dict(m):
    return {
        "format": "funny-ir/1",
        "functions": [{
            "name": f.name, "params": f.params, "returns": f.returns, "locals": f.locals,
            "types": f.types, "entry": f.entry,
            "blocks": [{"label": b.label, "succs": b.succs(),
                        "instrs": [i.to_dict() for i in b.all()]} for b in f.blocks.values()],
        } for f in m.functions.values()],
    }
