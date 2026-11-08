import argparse
import ast as pyast
import json
import sys
from pathlib import Path

from .interp import run_ir
from .ir import format_function
from .opt import PASSES
from .pipeline import CompileError, compile_text
from .report import interference_text, metrics_table, to_json, write_dots

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"


def read(path):
    if path == "-":
        return sys.stdin.read()
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"Файл не найден: {path}", file=sys.stderr)
        sys.exit(2)


def passes_from(a):
    if a.O0:
        return set()
    return {p for p in PASSES if not getattr(a, "no_" + p)}


def compile_or_exit(a):
    try:
        return compile_text(read(a.file), passes_from(a))
    except CompileError as e:
        for d in e.diags:
            print(f"{a.file}:{d}", file=sys.stderr)
        print("Программа содержит ошибки — IR не строится.", file=sys.stderr)
        sys.exit(1)


def cmd_build(a):
    sema, before, after, stats = compile_or_exit(a)
    passes = passes_from(a)
    if a.json:
        print(to_json(before, after, stats, passes))
        return 0
    show = a.show
    if show in ("before", "both"):
        print("=" * 20, "IR до оптимизаций", "=" * 20)
        for f in before.functions.values():
            print(format_function(f), end="\n\n")
    if show in ("after", "both"):
        title = "IR после оптимизаций (" + (", ".join(p for p in PASSES if p in passes) or "нет") + ")"
        print("=" * 20, title, "=" * 20)
        for f in after.functions.values():
            print(format_function(f), end="\n\n")
    print("=" * 20, "Срабатывания проходов", "=" * 20)
    for fname, st in stats.items():
        print(f"  {fname:<16}" + "  ".join(f"{p}={st[p]}" for p in PASSES))
    print()
    print("=" * 20, "Метрики", "=" * 20)
    table, _ = metrics_table(before, after)
    print(table)
    print()
    print("=" * 20, "Граф конфликтов и раскраска (после оптимизаций)", "=" * 20)
    for f in after.functions.values():
        print(interference_text(f))
    if a.dot:
        files = write_dots(before, a.dot, "before") + write_dots(after, a.dot, "after")
        print(f"\nDOT-файлы ({len(files)}): {a.dot}  (картинка: dot -Tpng файл.dot -o файл.png)")
    return 0


def parse_arg(s):
    v = pyast.literal_eval(s)
    if isinstance(v, (list, tuple)):
        return [int(x) for x in v]
    return int(v)


def cmd_run(a):
    sema, before, after, _ = compile_or_exit(a)
    if a.function not in before.functions:
        print(f"Нет функции '{a.function}'. Есть: {', '.join(before.functions)}", file=sys.stderr)
        return 2
    args = [parse_arg(x) for x in a.args]
    f = before.functions[a.function]
    if len(args) != len(f.params):
        print(f"Функции {a.function} нужно аргументов: {len(f.params)} ({', '.join(f.params)})",
              file=sys.stderr)
        return 2
    r0, s0 = run_ir(before, a.function, args)
    r1, s1 = run_ir(after, a.function, args)
    fmt = lambda r: (", ".join(f"{n} = {v}" for n, v in zip(f.returns, r[1])) if r[0] == "ok"
                     else f"{r[0]}: {r[1]}")
    print(f"до оптимизаций:    {fmt(r0)}   (шагов: {s0})")
    print(f"после оптимизаций: {fmt(r1)}   (шагов: {s1})")
    print("результаты совпадают" if r0 == r1 else "РЕЗУЛЬТАТЫ РАЗЛИЧАЮТСЯ")
    return 0 if r0 == r1 else 1


def cmd_test(a):
    from .testing import run_all, summarize
    print("Запуск тестов HW4:")
    results = run_all(update=a.update, progress=lambda m: print(m, flush=True))
    OUT.mkdir(exist_ok=True)
    (OUT / "ir_test_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n",
                                              encoding="utf-8")
    for r in results:
        if r["status"] == "FAIL" or a.verbose:
            print(f"[{r['status']}] {r['group']:<12} {r['name']}")
            if r["status"] == "FAIL":
                print(f"   ожидалось: {r['expected']!r}\n   получено:  {r['actual']!r}")
            if "detail" in r and (r["status"] == "FAIL" or a.verbose):
                print(f"   {r['detail']}")
    print()
    tp = tf = 0
    for g, (p, f) in summarize(results).items():
        tp, tf = tp + p, tf + f
        print(f"  {g:<12} PASS {p:>4}   FAIL {f:>3}")
    print(f"  {'ИТОГО':<12} PASS {tp:>4}   FAIL {tf:>3}")
    print(f"Подробно: {OUT / 'ir_test_results.json'}")
    return 1 if tf else 0


def add_opt_flags(p):
    p.add_argument("-O0", action="store_true", help="без оптимизаций")
    for name in PASSES:
        p.add_argument(f"--no-{name}", action="store_true", help=f"выключить проход {name}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m funny_ir",
                                description="IR, CFG, оптимизации и раскраска для Funny (HW4)")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="построить IR до/после оптимизаций, метрики, граф конфликтов")
    b.add_argument("file")
    add_opt_flags(b)
    b.add_argument("--show", choices=["before", "after", "both"], default="both",
                   help="какой IR печатать (по умолчанию оба)")
    b.add_argument("--json", action="store_true", help="всё в JSON (IR до/после, метрики, раскраска)")
    b.add_argument("--dot", metavar="DIR", help="записать CFG и графы конфликтов в DOT")
    r = sub.add_parser("run", help="выполнить функцию до и после оптимизаций и сравнить")
    r.add_argument("file")
    r.add_argument("function")
    r.add_argument("args", nargs="*", help="аргументы: 5, -3, [1,2,3]")
    add_opt_flags(r)
    t = sub.add_parser("test", help="тесты HW4")
    t.add_argument("-v", "--verbose", action="store_true")
    t.add_argument("--update", action="store_true", help="перезаписать эталоны *.ir")
    a = p.parse_args(argv)
    return {"build": cmd_build, "run": cmd_run, "test": cmd_test}[a.cmd](a)