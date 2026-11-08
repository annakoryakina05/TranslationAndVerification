import random
from pathlib import Path

from funny_sema import check_program

from .interp import run_ast, run_ir
from .ir import format_module
from .lower import lower_module
from .opt import PASSES, optimize
from .regalloc import allocate, check_coloring

ROOT = Path(__file__).resolve().parent.parent
IR_TESTS = ROOT / "tests" / "ir"
SAMPLE_DIRS = [IR_TESTS, ROOT / "tests" / "sema" / "positive"]
INPUTS_PER_FUNCTION = 25
FUEL = 20_000            


def _res(group, name, expected, actual, detail=None, ok=None):
    r = {"group": group, "name": name, "expected": expected, "actual": actual,
         "status": "PASS" if (expected == actual if ok is None else ok) else "FAIL"}
    if detail:
        r["detail"] = detail
    return r


def programs():
    for d in SAMPLE_DIRS:
        for p in sorted(d.glob("*.fn")):
            sema = check_program(p.read_text(encoding="utf-8"))
            if not sema.diags:
                yield p, sema


def rand_value(rng, t):
    if t == "int[]":
        return [rng.randint(-5, 12) for _ in range(rng.randint(0, 5))]
    return rng.choice([0, 1, 2, 3, 7, -1, -4, 12, rng.randint(-20, 40), 2147483647, -2147483648])


def inputs_for(f, rng, n=INPUTS_PER_FUNCTION):
    return [[rand_value(rng, f.types[p]) for p in f.params] for _ in range(n)]


def run_lowering():
    out, rng = [], random.Random(1)
    for path, sema in programs():
        m = lower_module(sema.module)
        for fname, f in m.functions.items():
            bad, timeouts = None, 0
            for args in inputs_for(f, rng):
                a, _ = run_ast(sema.module, fname, args, FUEL)
                b, _ = run_ir(m, fname, args, FUEL)
                if "timeout" in (a[0], b[0]):
                    timeouts += 1
                    continue
                if a != b and bad is None:
                    bad = f"{fname}{tuple(args)}: AST {a}, IR {b}"
            out.append(_res("lowering", f"{path.name}:{fname}", None, bad,
                            detail=f"без ответа (бесконечный цикл/рекурсия): {timeouts}" if timeouts else None))
    return out


def configs():
    yield "все проходы", set(PASSES)
    for p in PASSES:
        yield f"только {p}", {p}
    for p in PASSES:
        yield f"все, кроме {p}", set(PASSES) - {p}


def run_optimize():
    out, rng = [], random.Random(2)
    for path, sema in programs():
        base = lower_module(sema.module)
        tests = {}                     
        for fname, f in base.functions.items():
            runs = []
            for args in inputs_for(f, rng):
                a, _ = run_ir(base, fname, args, FUEL)
                if a[0] != "timeout":
                    runs.append((args, a))
            tests[fname] = runs
        for label, passes in configs():
            opt, _ = optimize(base, passes)
            bad = None
            for fname, runs in tests.items():
                for args, a in runs:
                    b, _ = run_ir(opt, fname, args, FUEL)
                    if a != b:
                        bad = f"{fname}{tuple(args)}: -O0 {a}, оптимизированный {b}"
                        break
                if bad:
                    break
            out.append(_res("optimize", f"{path.name}: {label}", None, bad))
    return out


def _ir(name):
    sema = check_program((IR_TESTS / name).read_text(encoding="utf-8"))
    base = lower_module(sema.module)
    opt, stats = optimize(base)
    return base, opt, stats


def _count(f, op):
    return sum(i.op == op for i in f.instructions())


def run_effect():
    out = []
    b, o, st = _ir("01_constants.fn")
    f = o.functions["consts"]
    text = format_module(o)
    out.append(_res("effect", "constprop: константы свёрнуты (r = x + 21)", True,
                    "r = x + 21" in text and _count(f, "mul") == 0 and _count(f, "div") == 0,
                    detail=text.strip().splitlines()[-2:]))
    b, o, st = _ir("02_algebra.fn")
    f = o.functions["algebra"]
    out.append(_res("effect", "algebra: нет умножений, x*2 -> x+x, 0-x -> neg", True,
                    _count(f, "mul") == 0 and _count(f, "div") == 0 and _count(f, "neg") >= 1))
    b, o, st = _ir("03_cse.fn")
    out.append(_res("effect", "cse: a+b вычисляется один раз", 1,
                    sum(i.op == "add" and set(map(str, i.args)) == {"a", "b"}
                        for i in o.functions["cse"].instructions())))
    b, o, st = _ir("04_dead_code.fn")
    f = o.functions["dead"]
    out.append(_res("effect", "dce: остались только r = x - 1 и ret", 2,
                    sum(len(bl.all()) for bl in f.blocks.values()), detail=format_module(o)))
    b, o, st = _ir("05_branches.fn")
    fb, fo = b.functions["branches"], o.functions["branches"]
    out.append(_res("effect", "ветвление на debug == 1 свёрнуто, блоков стало меньше", True,
                    len(fo.blocks) < len(fb.blocks) and "1000" not in format_module(o)))
    b, o, st = _ir("09_traps.fn")
    out.append(_res("effect", "ловушки не удалены: деление на 0 и load сохранились", True,
                    _count(o.functions["divZero"], "div") == 1 and _count(o.functions["oob"], "load") == 1))
    total_b = total_a = 0
    for path, sema in programs():
        base = lower_module(sema.module)
        opt, _ = optimize(base)
        total_b += sum(1 for f in base.functions.values() for _ in f.instructions())
        total_a += sum(1 for f in opt.functions.values() for _ in f.instructions())
    out.append(_res("effect", "всего инструкций стало меньше", True, total_a < total_b,
                    detail=f"до: {total_b}, после: {total_a} (-{100 - 100 * total_a // max(total_b, 1)}%)"))
    return out


def check_cfg(f, after_cleanup):
    problems = []
    if f.entry not in f.blocks:
        problems.append("нет блока entry")
    for l, b in f.blocks.items():
        if b.term is None or b.term.op not in ("goto", "cbr", "ret", "trap"):
            problems.append(f"{l}: нет терминатора")
        if any(i.op in ("goto", "cbr", "ret", "trap", "label") for i in b.instrs):
            problems.append(f"{l}: переход в середине блока")
        for s in b.succs():
            if s not in f.blocks:
                problems.append(f"{l}: переход в несуществующий блок {s}")
    if after_cleanup:
        preds = f.preds()
        dead = [l for l in f.blocks if l != f.entry and not preds[l]]
        if dead:
            problems.append(f"недостижимые блоки: {dead}")
    return problems


def run_cfg():
    out = []
    for path, sema in programs():
        base = lower_module(sema.module)
        opt, _ = optimize(base)
        probs = [p for f in base.functions.values() for p in check_cfg(f, False)]
        probs += [p for f in opt.functions.values() for p in check_cfg(f, True)]
        out.append(_res("cfg", path.name, [], probs))
    return out


def run_coloring():
    out = []
    for path, sema in programs():
        base = lower_module(sema.module)
        opt, _ = optimize(base)
        probs = []
        for m in (base, opt):
            for f in m.functions.values():
                a = allocate(f)
                if not check_coloring(a["edges"], a["colors"]):
                    probs.append(f"{f.name}: соседи одного цвета")
                maxdeg = max((len(v) for v in a["edges"].values()), default=-1)
                if a["num_colors"] > maxdeg + 1:
                    probs.append(f"{f.name}: цветов {a['num_colors']} > степень+1")
                if a["num_colors"] < a["max_live"]:
                    probs.append(f"{f.name}: цветов меньше, чем одновременно живых")
        out.append(_res("coloring", path.name, [], probs))
    return out


def run_flags():
    out = []
    sema = check_program((IR_TESTS / "02_algebra.fn").read_text(encoding="utf-8"))
    base = lower_module(sema.module)
    o0, st0 = optimize(base, set())
    out.append(_res("flags", "-O0: IR не меняется", format_module(base), format_module(o0)))
    for p in PASSES:
        _, st = optimize(base, set(PASSES) - {p})
        out.append(_res("flags", f"--no-{p}: проход не срабатывает", 0, st["algebra"][p]))
    _, st = optimize(base, {"algebra"})
    out.append(_res("flags", "только algebra: срабатывает только он", True,
                    st["algebra"]["algebra"] > 0 and all(st["algebra"][p] == 0 for p in PASSES if p != "algebra")))
    return out


def run_snapshot(update=False):
    out = []
    for p in sorted(IR_TESTS.glob("*.fn")):
        sema = check_program(p.read_text(encoding="utf-8"))
        opt, _ = optimize(lower_module(sema.module))
        actual = format_module(opt)
        snap = p.with_suffix(".ir")
        if update:
            snap.write_text(actual, encoding="utf-8")
        expected = snap.read_text(encoding="utf-8") if snap.exists() else "<нет эталона>"
        out.append(_res("snapshot", p.name, expected, actual))
    return out


VARS = ["a", "b", "x", "y", "z"]


def gen_expr(rng, depth):
    if depth <= 0 or rng.random() < 0.3:
        return rng.choice(VARS + [str(rng.randint(-3, 9)), "0", "1", "2"])
    op = rng.choice(["+", "-", "*", "/", "+", "*", "-"])
    right = gen_expr(rng, depth - 1)
    if op == "/" and rng.random() < 0.8:                 # чаще ненулевой делитель: меньше ловушек
        right = rng.choice(["1", "2", "3", "-1", "7", "-4"])
    e = f"{gen_expr(rng, depth - 1)} {op} {right}"
    return f"({e})" if rng.random() < 0.5 else (f"-({e})" if rng.random() < 0.1 else e)


def gen_cond(rng):
    c = f"{gen_expr(rng, 2)} {rng.choice(['<', '<=', '>', '>=', '==', '!='])} {gen_expr(rng, 2)}"
    r = rng.random()
    if r < 0.2:
        return f"not ({c})"
    if r < 0.4:
        return f"{c} {rng.choice(['and', 'or', '->'])} {gen_expr(rng, 1)} > 0"
    return c


def gen_stmts(rng, depth, n):
    out = []
    for _ in range(n):
        r = rng.random()
        if depth > 0 and r < 0.2:
            out.append(f"if ({gen_cond(rng)}) {{ {' '.join(gen_stmts(rng, depth - 1, 2))} }} "
                       f"else {{ {' '.join(gen_stmts(rng, depth - 1, 2))} }}")
        elif depth > 0 and r < 0.3:
            out.append(f"k = 0; while (k < {rng.randint(0, 4)} and {gen_cond(rng)}) "
                       f"{{ {' '.join(gen_stmts(rng, depth - 1, 2))} k = k + 1; }}")
        else:
            out.append(f"{rng.choice(['x', 'y', 'z', 'r'])} = {gen_expr(rng, 3)};")
    return out


def gen_program(rng):
    body = " ".join(gen_stmts(rng, 2, rng.randint(2, 6)))
    return f"f(a: int, b: int) returns r: int uses x: int, y: int, z: int, k: int {{ {body} r = r + x + y + z; }}"


def run_fuzz(samples=300, seed=2026):
    rng = random.Random(seed)
    bad = None
    checked = traps = 0
    for _ in range(samples):
        src = gen_program(rng)
        sema = check_program(src)
        if sema.diags:
            bad = bad or f"генератор дал некорректную программу: {sema.diags[0]} :: {src}"
            continue
        base = lower_module(sema.module)
        variants = [optimize(base)[0]] + [optimize(base, {p})[0] for p in PASSES]
        for _ in range(4):
            args = [rng.randint(-6, 9), rng.choice([0, 1, -2, 5, rng.randint(-50, 50)])]
            ref, _ = run_ast(sema.module, "f", args, FUEL)
            if ref[0] == "timeout":
                continue
            checked += 1
            traps += ref[0] == "trap"
            for v in [base] + variants:
                got, _ = run_ir(v, "f", args, FUEL)
                if got != ref and bad is None:
                    bad = f"f{tuple(args)}: AST {ref}, IR {got} :: {src}"
    return [_res("fuzz", f"{samples} случайных программ: AST == IR -O0 == IR с оптимизациями",
                 None, bad, detail=f"проверено запусков: {checked}, из них с ловушкой: {traps}")]


GROUPS = [("lowering", "генерация IR (AST == IR)"), ("optimize", "оптимизации сохраняют результат"),
          ("effect", "эффект оптимизаций"), ("cfg", "корректность CFG"), ("coloring", "раскраска"),
          ("flags", "флаги"), ("snapshot", "эталоны IR"), ("fuzz", "случайные программы")]


def run_all(update=False, progress=None):
    out = []
    for name, title in GROUPS:
        if progress:
            progress(f"  {title}...")
        fn = globals()["run_" + name]
        out += fn(update) if name == "snapshot" else fn()
    return out


def summarize(results):
    groups = {}
    for r in results:
        g = groups.setdefault(r["group"], [0, 0])
        g[0 if r["status"] == "PASS" else 1] += 1
    return groups