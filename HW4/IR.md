# Формат IR (HW4) и API для кодогенерации

IR — **трёхадресный код**: каждая инструкция выполняет одно действие над не более чем тремя
операндами. Код каждой функции разбит на **базовые блоки** — последовательности инструкций
без переходов внутрь и наружу, кроме последней. Блоки и переходы между ними образуют **CFG**.

Код: `funny_ir/ir.py` (структуры), `lower.py` (AST → IR → CFG).

## Операнды

| Вид | Пример | Что это |
|---|---|---|
| `Const` | `5`, `-2147483648` | целая константа int32 |
| `Var` | `x`, `r`, `i` | переменная программы: параметр, результат или локальная (`uses`) |
| `Temp` | `t3` | временная — промежуточное значение, создаёт генератор IR |

Логические значения — числа `0` / `1`. Массив — значение типа `int[]`.

## Инструкции

| Инструкция | Запись | Смысл |
|---|---|---|
| copy | `d = a` | копирование |
| арифметика | `d = a + b`, `-`, `*`, `/` | int32 с переполнением по модулю 2³²; `/` округляет к нулю, деление на 0 — ловушка |
| сравнение | `d = a < b`, `<=`, `>`, `>=`, `==`, `!=` | результат `1` или `0` |
| neg | `d = neg a` | унарный минус |
| load | `d = load a, i` | `d = a[i]`; выход за границы — ловушка |
| astore | `d = astore a, i, v` | **новый** массив = `a`, в котором `a[i] = v` (функциональное обновление `a[i] = v` из Funny) |
| len | `d = len a` | длина массива (`length`) |
| call | `d1, d2 = call f(a, b)` | вызов; несколько результатов — кортежное присваивание |

**Терминаторы** — ровно один, последней инструкцией блока:

| Терминатор | Запись | Смысл |
|---|---|---|
| goto | `goto L` | безусловный переход |
| cbr | `if c goto L1 else L2` | переход по `c != 0` |
| ret | `ret r1, r2` | вернуть значения результатов функции |
| trap | `trap "сообщение"` | аварийная остановка (нарушен `assert`) |

**Классы инструкций** (важно для оптимизаций):
- **чистые**: `copy`, арифметика без `/`, сравнения, `neg`, `len` — их можно удалять и переиспользовать;
- **с ловушкой**: `/`, `load`, `astore` — переиспользовать можно (CSE), удалять нельзя: пропала бы ошибка времени выполнения;
- **с побочным эффектом**: `call` — не трогаются.

## Как конструкции Funny переводятся в IR

| Funny | IR |
|---|---|
| `x = a + b * c;` | `t1 = b * c` ; `x = a + t1` (последний результат пишется прямо в `x`) |
| `a[i] = v;` | `a = astore a, i, v` |
| `q, r = f(x);` | `q, r = call f(x)` |
| `if (c) S1 else S2` | условие → `cbr` на блоки `then` / `else`, оба → `endif` |
| `while (c) S` | блок `while` (условие) → `body` → `goto while`; выход → `endwhile` |
| `a and b`, `or`, `not`, `->` | **короткое вычисление** переходами: правая часть считается, только если нужна |
| `assert P;` (без кванторов) | `P` ложно → блок с `trap "assert нарушен (строка:столбец)"` |
| `requires`, `ensures`, `invariant`, `assume`, формулы, `assert` с кванторами | в IR **не попадают** — нужны только верификатору (как формулы, спецификация: «never gets compiled») |
| конец функции | `ret` со всеми результатами |

Неинициализированные переменные: `int` = 0, `int[]` = пустой массив (спецификация говорит
«значение не определено»; для JVM их всё равно нужно инициализировать).

## Пример

Файл `examples/ir/gcd.fn`, вывод `python3 -m funny_ir build examples/ir/gcd.fn --show before`:

```funny
gcd(x: int, y: int) returns r: int uses a, b {
  a = x; b = y;
  while (b != 0) { r = a - a / b * b; a = b; b = r; }
  r = a;
}
```
```
function gcd(x: int, y: int) -> (r: int)
  locals: a: int, b: int
  entry:    ; entry
    a = x
    b = y
    goto L1_while
  L1_while:    ; preds: entry, L2_body
    t1 = b != 0
    if t1 goto L2_body else L3_endwhile
  L2_body:    ; preds: L1_while
    t2 = a / b
    t3 = t2 * b
    r = a - t3
    a = b
    b = r
    goto L1_while
  L3_endwhile:    ; preds: L1_while
    r = a
    ret r
```

## JSON (`python3 -m funny_ir build FILE --json`)

```json
{
  "passes": ["algebra", "cleanup", "constprop", "cse", "dce"],
  "before": {"format": "funny-ir/1", "functions": [ ... ]},
  "after":  {"format": "funny-ir/1", "functions": [
    {"name": "gcd", "params": ["x", "y"], "returns": ["r"], "locals": ["a", "b"],
     "types": {"x": "int", "y": "int", "r": "int", "a": "int", "b": "int"}, "entry": "entry",
     "blocks": [
       {"label": "L2_body", "succs": ["L1_while"], "instrs": [
         {"op": "div", "dst": [{"temp": 2}], "args": [{"var": "a"}, {"var": "b"}]},
         {"op": "goto", "labels": ["L1_while"]}]}
     ]}]},
  "pass_stats": {"gcd": {"constprop": 1, "algebra": 0, "cse": 0, "dce": 1, "cleanup": 0}},
  "metrics":   {"gcd": {"before": {...}, "after": {...}}},
  "registers": {"after": {"gcd": {"num_colors": 1, "colors": {"t1": 0, "t2": 0, "t3": 0}, "edges": []}}}
}
```
Операнд: `{"const": 5}` | `{"var": "x"}` | `{"temp": 3}`. Поле `op` — имя инструкции
(`copy add sub mul div eq ne lt le gt ge neg load astore len call goto cbr ret trap`).

## API

```python
from funny_ir.pipeline import compile_text
sema, before, after, stats = compile_text(source, passes={"constprop", "algebra", "cse", "dce", "cleanup"})
f = after.functions["gcd"]            # Function: params, returns, locals, types, blocks, entry
for label, block in f.blocks.items(): # Block: label, instrs (без терминатора), term, succs()
    for ins in block.all():           # Instr: op, dsts, args, labels, name
        ...
from funny_ir.regalloc import allocate
a = allocate(f)                        # {"colors": {Temp: номер}, "num_colors", "edges", "max_live"}
from funny_ir.interp import run_ir
run_ir(after, "gcd", [12, 18])         # (('ok', [6]), шагов)
```

## Как это ляжет на байт-код JVM (проект)

| IR | JVM |
|---|---|
| `Var` | слот локальной переменной (параметры — первые слоты) |
| `Temp` после раскраски `rK` | слот `число_переменных + K`: раскраска сокращает число слотов |
| `d = a + b` | `iload a; iload b; iadd; istore d` (`isub imul idiv ineg`) |
| `d = a < b` + `if d goto L1 else L2` | `if_icmplt L1; goto L2` (сравнение и переход сливаются) |
| `load` / `len` | `iaload` / `arraylength` (ловушки JVM совпадают: `ArithmeticException`, `ArrayIndexOutOfBoundsException`) |
| `astore` | `a.clone()` + `iastore`; копию можно не делать, если `a` дальше не живо (видно из анализа живости) |
| `call` с 1 результатом | `invokestatic` |
| `call` с несколькими результатами | `invokestatic`, возвращающий `int[]`/объект, затем распаковка |
| `trap` | `new AssertionError` + `athrow` |
| `goto` / `ret` | `goto` / `ireturn` (`areturn` для массива) |
