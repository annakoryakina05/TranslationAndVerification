from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from funny_sema import check_program

from .java_backend import BackendError, generate_java
from .verify import verification_conditions


def load_source(path):
    if path == "-": return sys.stdin.read()
    try: return Path(path).read_text(encoding="utf-8")
    except OSError as e: raise ValueError(f"не удалось прочитать {path}: {e}") from e


def check(source, filename):
    sema = check_program(source, allow_array_locals=True)
    if sema.diags:
        for d in sema.diags: print(f"{filename}:{d.line}:{d.col}: {d.message}", file=sys.stderr)
        return None
    return sema


def build(a):
    try: source = load_source(a.file)
    except ValueError as e:
        print(e, file=sys.stderr); return 2
    sema = check(source, a.file)
    if sema is None: return 1
    out = Path(a.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cname = a.class_name or Path(a.file).stem
    try: java = generate_java(sema.module, cname, a.runtime_asserts)
    except (BackendError, KeyError) as e:
        print(f"ошибка генерации JVM: {e}", file=sys.stderr); return 1
    java_file = out / f"{cname}.java"
    java_file.write_text(java, encoding="utf-8")
    runtime = Path(__file__).parent / "runtime" / "ImmutableIntArray.java"
    cmd = [a.javac, "-source", "8", "-target", "8", "-d", str(out), str(runtime), str(java_file)]
    p = subprocess.run(cmd, text=True, capture_output=True)
    if p.returncode:
        print(p.stderr or p.stdout, file=sys.stderr); return p.returncode
    jar = shutil.which("jar")
    if jar:
        subprocess.run([jar, "cf", str(out / "funny-runtime.jar"), "-C", str(out), "ImmutableIntArray.class"],
                       check=True, capture_output=True, text=True)
    print(f"Сгенерировано: {out / (cname + '.class')}")
    print(f"Java-исходник: {java_file}")
    if (out / "funny-runtime.jar").exists(): print(f"Рантайм: {out / 'funny-runtime.jar'}")
    return 0


def verify(a):
    try: source = load_source(a.file)
    except ValueError as e:
        print(e, file=sys.stderr); return 2
    sema = check(source, a.file)
    if sema is None: return 1
    conditions = verification_conditions(sema.module)
    out = Path(a.output).resolve(); out.mkdir(parents=True, exist_ok=True)
    reports = []
    z3 = shutil.which(a.z3) if a.z3 else None
    for i, item in enumerate(conditions, 1):
        if "error" in item:
            print(f"[НЕ ПОДДЕРЖИВАЕТСЯ] {item['function']}: {item['error']}")
            reports.append({**item, "status": "unsupported"})
            continue
        path = out / f"vc_{i:02}_{item['function']}.smt2"
        path.write_text(item["smt2"], encoding="utf-8")
        item = {k: v for k, v in item.items() if k != "smt2"}
        item["file"] = str(path)
        if z3:
            p = subprocess.run([z3, str(path)], text=True, capture_output=True)
            output = (p.stdout + p.stderr).strip()
            item["solver_output"] = output
            first = output.splitlines()[0] if output else "error"
            item["status"] = {"unsat": "proved", "sat": "counterexample", "unknown": "unknown"}.get(first, "solver-error")
            print(f"[{item['status'].upper()}] {item['function']}: {item['obligation']}")
            if item["status"] == "counterexample": print(output)
        else:
            item["status"] = "generated"
            print(f"[SMT-LIB] {item['function']}: {item['obligation']} -> {path}")
        reports.append(item)
    report = out / "verification.json"
    report.write_text(json.dumps(reports, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not z3: print("Z3 не найден: VCs сохранены; установите z3 и повторите команду для решения.")
    print(f"Отчёт: {report}")
    return 1 if any(x.get("status") in ("counterexample", "solver-error") for x in reports) else 0


def runner_source(module, class_name):
    lines = ["import java.util.Arrays;", "public final class FunnyRunner {",
             "  private static int[] array(String s) {", "    s=s.trim();",
             "    if (s.startsWith(\"[\") && s.endsWith(\"]\")) s=s.substring(1,s.length()-1);",
             "    if (s.trim().isEmpty()) return new int[0];",
             "    String[] xs=s.split(\",\"); int[] a=new int[xs.length];",
             "    for (int i=0;i<xs.length;i++) a[i]=Integer.parseInt(xs[i].trim()); return a;", "  }",
             "  public static void main(String[] args) throws Exception {",
             "    if (args.length == 0) throw new IllegalArgumentException(\"expected function name\");",
             "    String f=args[0];"]
    from funny_parser import ast as A
    functions = [d for d in module.decls if isinstance(d, A.Function)]
    for f in functions:
        parts = []
        for i, p in enumerate(f.params):
            parts.append(f"ImmutableIntArray.of(array(args[{i+1}]))" if p.type == "int[]" else f"Integer.parseInt(args[{i+1}])")
        lines += [f"    if (f.equals(\"{f.name}\")) {{",
                  f"      if (args.length != {len(f.params)+1}) throw new IllegalArgumentException(\"wrong argument count\");"]
        call = f"{class_name}.{f.name}({', '.join(parts)})"
        if not f.returns:
            lines += [f"      {call};", "      System.out.println(\"ok\");"]
        elif len(f.returns) == 1 and f.returns[0].type == "int[]":
            lines += [f"      System.out.println({call});"]
        elif len(f.returns) == 1:
            lines += [f"      System.out.println({call});"]
        else:
            lines += [f"      System.out.println(Arrays.toString({call}));"]
        lines += ["      return;", "    }"]
    lines += ["    throw new IllegalArgumentException(\"unknown function: \" + f);", "  }", "}"]
    return "\n".join(lines) + "\n"


def run(a):
    try: source = load_source(a.file)
    except ValueError as e:
        print(e, file=sys.stderr); return 2
    sema = check(source, a.file)
    if sema is None: return 1
    from types import SimpleNamespace
    status = build(SimpleNamespace(file=a.file, output=a.output, class_name=a.class_name,
                                   javac=a.javac, runtime_asserts=a.runtime_asserts))
    if status: return status
    cname = a.class_name or Path(a.file).stem
    out = Path(a.output).resolve()
    runner = out / "FunnyRunner.java"
    runner.write_text(runner_source(sema.module, cname), encoding="utf-8")
    p = subprocess.run([a.javac, "-source", "8", "-target", "8", "-cp", str(out), "-d", str(out), str(runner)],
                       text=True, capture_output=True)
    if p.returncode:
        print(p.stderr or p.stdout, file=sys.stderr); return p.returncode
    cp = str(out)
    completed = subprocess.run([a.java, "-cp", cp, "FunnyRunner", a.function, *a.args], text=True)
    return completed.returncode


def main(argv=None):
    p = argparse.ArgumentParser(prog="funny-jvm", description="Компилятор Funny → JVM и верификатор контрактов")
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="сгенерировать JVM .class")
    b.add_argument("file"); b.add_argument("-o", "--output", default="build")
    b.add_argument("--class-name"); b.add_argument("--javac", default="javac")
    b.add_argument("--runtime-asserts", action="store_true", help="проверять контракты/assert/assume при выполнении")
    v = sub.add_parser("verify", help="сгенерировать VC в SMT-LIB и вызвать Z3, если он установлен")
    v.add_argument("file"); v.add_argument("-o", "--output", default="build/vc")
    v.add_argument("--z3", default="z3", help="имя/путь к исполняемому файлу Z3")
    r = sub.add_parser("run", help="скомпилировать и запустить функцию для проверки")
    r.add_argument("file"); r.add_argument("function"); r.add_argument("args", nargs="*", help="int: 5; массив: [1,2]")
    r.add_argument("-o", "--output", default="build"); r.add_argument("--class-name")
    r.add_argument("--javac", default="javac"); r.add_argument("--java", default="java")
    r.add_argument("--runtime-asserts", action="store_true")
    a = p.parse_args(argv)
    return {"build": build, "verify": verify, "run": run}[a.command](a)


if __name__ == "__main__":
    raise SystemExit(main())
