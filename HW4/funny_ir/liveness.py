def block_use_def(b):
    use, defs = set(), set()
    for ins in b.all():
        for u in ins.uses():
            if u not in defs:
                use.add(u)
        defs |= set(ins.defs())
    return use, defs


def liveness(f):
    ud = {l: block_use_def(b) for l, b in f.blocks.items()}
    live_in = {l: set() for l in f.blocks}
    live_out = {l: set() for l in f.blocks}
    order = list(reversed(list(f.blocks)))
    changed = True
    while changed:
        changed = False
        for l in order:
            b = f.blocks[l]
            out = set()
            for s in b.succs():
                out |= live_in.get(s, set())
            use, defs = ud[l]
            inn = use | (out - defs)
            if out != live_out[l] or inn != live_in[l]:
                live_out[l], live_in[l] = out, inn
                changed = True
    return live_in, live_out


def live_points(f, live_out):
    res = []
    for l, b in f.blocks.items():
        live = set(live_out[l])
        pts = []
        for ins in reversed(b.all()):
            pts.append((l, ins, set(live)))
            live -= set(ins.defs())
            live |= set(ins.uses())
        res.extend(reversed(pts))
    return res
