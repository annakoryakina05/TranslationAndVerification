import json
from pathlib import Path

from .ir import format_function, module_to_dict
from .regalloc import allocate

PALETTE = ["#8dd3c7", "#ffffb3", "#bebada", "#fb8072", "#80b1d3", "#fdb462",
           "#b3de69", "#fccde5", "#d9d9d9", "#bc80bd", "#ccebc5", "#ffed6f"]


def metrics(f):
    a = allocate(f)
    instrs = sum(len(b.all()) for b in f.blocks.values())
    return {"instructions": instrs, "blocks": len(f.blocks), "temps": len(f.temps()),
            "max_live_temps": a["max_live"], "colors": a["num_colors"]}


def metrics_table(before, after):
    keys = ["instructions", "blocks", "temps", "max_live_temps", "colors"]
    names = {"instructions": "инструкций", "blocks": "блоков", "temps": "временных",
             "max_live_temps": "макс. живых врем.", "colors": "цветов (регистров)"}
    rows = []
    for fname in before.functions:
        mb, ma = metrics(before.functions[fname]), metrics(after.functions[fname])
        rows.append((fname, mb, ma))
    out = [f"{'функция':<16}{'метрика':<22}{'до':>6}{'после':>8}"]
    for fname, mb, ma in rows:
        for i, k in enumerate(keys):
            out.append(f"{fname if i == 0 else '':<16}{names[k]:<22}{mb[k]:>6}{ma[k]:>8}")
    return "\n".join(out), rows


def interference_text(f):
    a = allocate(f)
    if not a["edges"]:
        return f"function {f.name}: временных нет"
    from funny_sema.checker import plural
    lines = [f"function {f.name}: {plural(len(a['edges']), 'временная', 'временные', 'временных')}, "
             f"{plural(a['num_colors'], 'цвет', 'цвета', 'цветов')}, "
             f"макс. одновременно живых: {a['max_live']}"]
    for t in sorted(a["edges"], key=lambda t: t.id):
        ns = ", ".join(str(n) for n in sorted(a["edges"][t], key=lambda n: n.id)) or "—"
        lines.append(f"  {str(t):<5} -> r{a['colors'][t]}   конфликты: {ns}")
    return "\n".join(lines)


def _esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\<").replace(">", "\\>") \
        .replace("{", "\\{").replace("}", "\\}").replace("|", "\\|")


def cfg_dot(f):
    out = [f'digraph "{f.name}" {{', '  node [shape=record, fontname="monospace", fontsize=10];']
    for l, b in f.blocks.items():
        body = "\\l".join(_esc(str(i)) for i in b.all()) + "\\l"
        out.append(f'  "{l}" [label="{{{_esc(l)}:|{body}}}"];')
        t = b.term
        if t.op == "cbr":
            out.append(f'  "{l}" -> "{t.labels[0]}" [label="T"];')
            out.append(f'  "{l}" -> "{t.labels[1]}" [label="F"];')
        else:
            for s in b.succs():
                out.append(f'  "{l}" -> "{s}";')
    out.append("}")
    return "\n".join(out) + "\n"


def interference_dot(f):
    a = allocate(f)
    out = [f'graph "{f.name}_interference" {{', '  node [style=filled, fontname="monospace"];']
    for t, c in sorted(a["colors"].items(), key=lambda x: x[0].id):
        out.append(f'  "{t}" [label="{t}\\nr{c}", fillcolor="{PALETTE[c % len(PALETTE)]}"];')
    done = set()
    for t, ns in a["edges"].items():
        for n in ns:
            key = tuple(sorted((t.id, n.id)))
            if key not in done:
                done.add(key)
                out.append(f'  "t{key[0]}" -- "t{key[1]}";')
    out.append("}")
    return "\n".join(out) + "\n"


def write_dots(module, outdir, suffix):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for f in module.functions.values():
        p1 = out / f"{f.name}.cfg.{suffix}.dot"
        p1.write_text(cfg_dot(f), encoding="utf-8")
        p2 = out / f"{f.name}.interference.{suffix}.dot"
        p2.write_text(interference_dot(f), encoding="utf-8")
        files += [p1, p2]
    return files


def to_json(before, after, stats, passes):
    def alloc_dict(m):
        res = {}
        for f in m.functions.values():
            a = allocate(f)
            res[f.name] = {"num_colors": a["num_colors"], "max_live_temps": a["max_live"],
                           "colors": {str(t): c for t, c in a["colors"].items()},
                           "edges": sorted({tuple(sorted((str(t), str(n)))) for t in a["edges"]
                                            for n in a["edges"][t]})}
        return res
    return json.dumps({
        "passes": sorted(passes),
        "before": module_to_dict(before),
        "after": module_to_dict(after),
        "pass_stats": stats,
        "metrics": {n: {"before": metrics(before.functions[n]), "after": metrics(after.functions[n])}
                    for n in before.functions},
        "registers": {"before": alloc_dict(before), "after": alloc_dict(after)},
    }, ensure_ascii=False, indent=1)


def text_function(f):
    return format_function(f)
