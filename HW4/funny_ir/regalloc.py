from .ir import Temp
from .liveness import liveness


def interference(f):
    _, live_out = liveness(f)
    nodes = sorted(f.temps(), key=lambda t: t.id)
    edges = {t: set() for t in nodes}

    def add(a, b):
        if a != b and isinstance(a, Temp) and isinstance(b, Temp):
            edges[a].add(b)
            edges[b].add(a)

    max_live = 0
    for l, b in f.blocks.items():
        live = set(live_out[l])
        for ins in reversed(b.all()):
            max_live = max(max_live, sum(isinstance(v, Temp) for v in live))
            defs = ins.defs()
            for d in defs:
                for v in live:
                    if ins.op == "copy" and v == ins.args[0]:
                        continue
                    add(d, v)
                for d2 in defs:
                    add(d, d2)
            live -= set(defs)
            live |= set(ins.uses())
    return edges, max_live


def greedy_color(edges):
    order = sorted(edges, key=lambda t: (-len(edges[t]), t.id))
    color = {}
    for t in order:
        used = {color[n] for n in edges[t] if n in color}
        c = 0
        while c in used:
            c += 1
        color[t] = c
    return color


def allocate(f):
    edges, max_live = interference(f)
    colors = greedy_color(edges)
    return {"edges": edges, "colors": colors, "max_live": max_live,
            "num_colors": (max(colors.values()) + 1) if colors else 0}


def check_coloring(edges, colors):
    return all(colors[a] != colors[b] for a in edges for b in edges[a])
