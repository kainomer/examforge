"""Sample item bank used by the seed script.

Code-output questions are built from templates and their answers are found
by actually running the snippet, so every answer key is correct. Concept
questions are written by hand. All content is original sample data.
"""
import contextlib
import io
import random

TOPIC_TREE = [
    ("Unit 1: Python Basics", ["Variables and Data Types", "Arithmetic Operators", "Input and Output"]),
    ("Unit 2: Strings and Control Flow", ["Strings and String Methods", "Selection Statements", "Loops"]),
    ("Unit 3: Data Structures", ["Lists", "Tuples", "Dictionaries", "Sets"]),
    ("Unit 4: Functions and Modules", ["Functions", "Modules and Packages", "Recursion"]),
    ("Unit 5: Errors and Files", ["Exceptions", "File Input and Output"]),
    ("Unit 6: Object-Oriented Programming", ["Classes and Objects", "Inheritance", "Polymorphism",
                                             "Access Modifiers"]),
    ("Unit 7: Tools and Practice", ["Git and GitHub", "Unit Testing", "REST APIs and Flask"]),
    ("Computer Science Trivia", []),
]
SUBJECT = "ELEC4 Python Programming"
STEM_PREFIX = "What is the output of this code?\n\n"


def run(code: str) -> str:
    """Run trusted sample code and return what it prints (lines joined by ' / ')."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        exec(code, {})  # noqa: S102  (our own constant snippets only)
    return " / ".join(line for line in buffer.getvalue().strip().splitlines())


def error_name(code: str) -> str:
    try:
        exec(code, {})  # noqa: S102
    except Exception as exc:  # we want the class name of whatever is raised
        return exc.__class__.__name__
    return "No error"


# ---------------------------------------------------------------------------
# Code-output templates: each returns (code, [distractor codes], fallbacks)
# ---------------------------------------------------------------------------
def t_floor_div(r):
    a, b = r.randint(11, 60), r.randint(2, 9)
    return f"a = {a}\nb = {b}\nprint(a // b)", [f"print({a} / {b})", f"print({a} % {b})", f"print({a} // {b} + 1)"]


def t_modulo(r):
    a, b = r.randint(13, 80), r.randint(3, 9)
    return f"print({a} % {b})", [f"print({a} // {b})", f"print({b} - {a} % {b})", f"print({a} % {b} + 1)"]


def t_power(r):
    a, b = r.randint(2, 5), r.randint(2, 4)
    return f"print({a} ** {b})", [f"print({a} * {b})", f"print({b} ** {a})", f"print({a} + {b})"]


def t_precedence(r):
    a, b, c = r.randint(2, 9), r.randint(2, 9), r.randint(2, 6)
    return f"print({a} + {b} * {c})", [f"print(({a} + {b}) * {c})", f"print({a} + {b} + {c})", f"print({a} * {b} + {c})"]


def t_mixed(r):
    a, b, c = r.randint(20, 50), r.randint(2, 5), r.randint(2, 4)
    return (f"x = {a}\ny = x // {b} % {c}\nprint(y)",
            [f"print({a} // ({b} % {c}))", f"print({a} // {b})", f"print({a} % {c})"])


def t_neg_floor(r):
    a, b = r.randint(7, 30), r.randint(2, 6)
    while a % b == 0:
        a += 1
    return f"print(-{a} // {b})", [f"print(-({a} // {b}))", f"print(int(-{a} / {b}) + 0)", f"print({a} // {b})"]


def t_neg_mod(r):
    a, b = r.randint(7, 30), r.randint(3, 7)
    while a % b == 0:
        a += 1
    return f"print(-{a} % {b})", [f"print({a} % {b})", f"print(-({a} % {b}))", f"print({b} - 1)"]


def t_power_chain(r):
    a, b, c = 2, r.randint(2, 3), r.randint(2, 3)
    return f"print({a} ** {b} ** {c})", [f"print(({a} ** {b}) ** {c})", f"print({a} * {b} * {c})", f"print({a} ** ({b} * {c}) // 2)"]


def t_type_name(r):
    value = r.choice(["3.0", "'5'", "5", "True", "None", "[1, 2]", "(1, 2)", "{'a': 1}", "{1, 2}", "7 / 7", "7 // 7"])
    names = ["int", "float", "str", "bool", "NoneType", "list", "tuple", "dict", "set"]
    answer = run(f"print(type({value}).__name__)")
    wrong = [n for n in names if n != answer]
    r.shuffle(wrong)
    return f"print(type({value}).__name__)", [f"print('{w}')" for w in wrong[:3]]


def t_cast_sum(r):
    a, b = r.randint(2, 40), r.randint(1, 9)
    return (f"print(int('{a}') + float('{b}.5'))",
            [f"print('{a}' + '{b}.5')", f"print({a} + {b})", f"print(int({a} + {b}.5))"])


def t_str_concat(r):
    a, b = r.randint(1, 9), r.randint(1, 9)
    return f"print(str({a}) + str({b}))", [f"print({a} + {b})", f"print({a} * {b})", f"print('{a} {b}')"]


def t_int_trunc(r):
    a = r.randint(2, 20)
    d = r.choice([1, 5, 9])
    return f"print(int({a}.{d}))", [f"print({a + 1})", f"print({a}.{d})", f"print(round({a}.{d} + 0.5))"]


def t_bool_str(r):
    value = r.choice(["'False'", "''", "0", "' '", "[]", "[0]", "0.0", "'0'"])
    return f"print(bool({value}))", ["print(not bool(" + value + "))", "print('Error')", "print(None)"]


def t_upper(r):
    word = r.choice(["python", "flask", "sqlite", "render", "github", "pangasinan"])
    method = r.choice(["upper", "title", "capitalize"])
    others = [m for m in ["upper", "title", "capitalize", "lower", "swapcase"] if m != method]
    return f"s = '{word} code'\nprint(s.{method}())", [f"print('{word} code'.{m}())" for m in others[:3]]


def t_len(r):
    word = r.choice(["data science", "unit test", "item bank", "table of specs", "random"])
    return f"print(len('{word}'))", [f"print(len('{word}'.replace(' ', '')))", f"print(len('{word}') + 1)", f"print(len('{word}'.split()))"]


def t_index(r):
    word = r.choice(["PYTHON", "EXAMS", "BINARY", "SCHOOL", "LAPTOP"])
    i = r.randint(1, len(word) - 2)
    return f"s = '{word}'\nprint(s[{i}])", [f"print('{word}'[{i - 1}])", f"print('{word}'[{i + 1}])", f"print('{word}'[-{i}])"]


def t_slice(r):
    word = r.choice(["programming", "assessment", "university", "dictionary", "generator"])
    a = r.randint(1, 3)
    b = a + r.randint(2, 4)
    return f"s = '{word}'\nprint(s[{a}:{b}])", [f"print('{word}'[{a}:{b + 1}])", f"print('{word}'[{a - 1}:{b}])", f"print('{word}'[{a + 1}:{b + 1}])"]


def t_reverse(r):
    word = r.choice(["stressed", "level", "drawer", "python", "repaid", "items"])
    return f"print('{word}'[::-1])", [f"print('{word}')", f"print('{word}'[::2])", f"print('{word}'[1:])"]


def t_split_join(r):
    words = r.sample(["red", "green", "blue", "gold", "teal", "pink"], 3)
    sep = r.choice(["-", "+", "|"])
    return (f"text = '{' '.join(words)}'\nparts = text.split()\nprint('{sep}'.join(parts))",
            [f"print('{' '.join(words)}')", f"print('{''.join(words)}')", f"print('{sep}'.join({sorted(words)}))"])


def t_find_count(r):
    word = r.choice(["banana", "mississippi", "bookkeeper", "committee", "programming"])
    letter = r.choice(sorted(set(word)))
    method = r.choice(["count", "find"])
    other = "find" if method == "count" else "count"
    return f"s = '{word}'\nprint(s.{method}('{letter}'))", [f"print('{word}'.{other}('{letter}'))", f"print('{word}'.rfind('{letter}'))", f"print(len('{word}'))"]


def t_fstring(r):
    value = round(r.uniform(1, 99), 4)
    places = r.choice([1, 2, 3])
    return f"x = {value}\nprint(f'{{x:.{places}f}}')", [f"print({value})", f"print(f'{{{value}:.{places + 1}f}}')", f"print(int({value}))"]


def t_strip_replace(r):
    word = r.choice(["  exam  ", "--quiz--", "  test ", "__item__"])
    ch = word[0]
    return (f"s = '{word}'\nprint(s.strip('{ch}').replace('e', '3'))",
            [f"print('{word}'.replace('e', '3'))", f"print('{word}'.strip('{ch}'))", f"print('{word}'.strip('{ch}').upper())"])


def t_if_else(r):
    x, limit = r.randint(1, 30), r.randint(5, 25)
    return (f"x = {x}\nif x > {limit}:\n    print('big')\nelse:\n    print('small')",
            ["print('big' if " + str(x) + " <= " + str(limit) + " else 'small')", "print('big small')", "print('None')"])


def t_grade(r):
    score = r.randint(55, 100)
    code = (f"score = {score}\nif score >= 90:\n    print('A')\nelif score >= 80:\n    print('B')\n"
            f"elif score >= 75:\n    print('C')\nelse:\n    print('F')")
    return code, ["print('A')", "print('B')", "print('C')", "print('F')"]


def t_logic(r):
    a, b = r.randint(1, 9), r.randint(1, 9)
    op = r.choice(["and", "or"])
    return (f"a = {a}\nb = {b}\nprint(a > b {op} b > 3)",
            [f"print(not ({a} > {b} {op} {b} > 3))", "print('a > b')", "print(None)"])


def t_short_circuit(r):
    a = r.choice([0, "''", "[]", 5, "'yes'"])
    b = r.choice(["'default'", "10", "'x'"])
    op = r.choice(["or", "and"])
    return f"print({a} {op} {b})", [f"print(not ({a} {op} {b}))", "print(True)", "print(False)"]


def t_for_sum(r):
    n = r.randint(4, 12)
    return (f"total = 0\nfor i in range({n}):\n    total += i\nprint(total)",
            [f"print(sum(range({n + 1})))", f"print({n})", f"print(sum(range(1, {n})) - 1)"])


def t_range_list(r):
    start, stop, step = r.randint(0, 5), r.randint(10, 20), r.randint(2, 4)
    return (f"print(list(range({start}, {stop}, {step})))",
            [f"print(list(range({start}, {stop + 1}, {step})))", f"print(list(range({start + 1}, {stop}, {step})))",
             f"print(list(range({start}, {stop}, {step + 1})))"])


def t_while(r):
    n, d = r.randint(40, 200), r.choice([2, 3])
    return (f"n = {n}\ncount = 0\nwhile n > 1:\n    n = n // {d}\n    count += 1\nprint(count)",
            [f"print({n} // {d})", "print(0)", f"print(len(str({n})))"])


def t_break_continue(r):
    stop, skip = r.randint(8, 15), r.choice([2, 3])
    code = (f"total = 0\nfor i in range(1, 20):\n    if i % {skip} == 0:\n        continue\n"
            f"    if i > {stop}:\n        break\n    total += i\nprint(total)")
    return code, [f"print(sum(range(1, {stop + 1})))", f"print(sum(i for i in range(1, 20) if i % {skip}))",
                  f"print(sum(i for i in range(1, {stop}) if i % {skip}))"]


def t_list_index(r):
    nums = r.sample(range(1, 50), 5)
    i = r.choice([-1, -2, 1, 2, 3])
    return f"nums = {nums}\nprint(nums[{i}])", [f"print({nums}[{i + 1 if i != -1 else 0}])", f"print({nums}[{-i if i > 0 else 1}])", f"print(len({nums}))"]


def t_list_ops(r):
    nums = r.sample(range(1, 9), 3)
    x, y = r.randint(10, 19), r.randint(20, 29)
    return (f"nums = {nums}\nnums.append({x})\nnums.insert(0, {y})\nnums.pop()\nprint(nums)",
            [f"print({[y] + nums + [x]})", f"print({nums + [x]})", f"print({[y] + nums[:-1]})"])


def t_list_slice(r):
    nums = list(range(r.randint(1, 5), r.randint(12, 16)))
    a, b = r.randint(1, 3), r.randint(5, 8)
    return f"nums = {nums}\nprint(nums[{a}:{b}:2])", [f"print({nums}[{a}:{b}])", f"print({nums}[{a}:{b + 1}:2])", f"print({nums}[{a - 1}:{b}:2])"]


def t_alias(r):
    a = r.sample(range(1, 9), 2)
    x = r.randint(10, 20)
    copy = r.choice([True, False])
    second = "a.copy()" if copy else "a"
    return (f"a = {a}\nb = {second}\nb.append({x})\nprint(a)",
            [f"print({a + [x]})" if copy else f"print({a})", f"print({[x] + a})", "print([])"])


def t_comprehension(r):
    n, m = r.randint(6, 12), r.choice([2, 3])
    return (f"result = [x * x for x in range({n}) if x % {m} == 0]\nprint(result)",
            [f"print([x * x for x in range({n})])", f"print([x for x in range({n}) if x % {m} == 0])",
             f"print([x * x for x in range(1, {n}) if x % {m} == 0])"])


def t_tuple_index(r):
    t = tuple(r.sample(["ana", "ben", "cris", "dina", "eli", "fe"], 4))
    i = r.randint(0, 3)
    return f"t = {t}\nprint(t[{i}])", [f"print({t}[{(i + 1) % 4}])", f"print({t}[{i - 1}])", f"print(len({t}))"]


def t_unpack(r):
    t = tuple(r.sample(range(1, 30), 3))
    return f"a, b, c = {t}\nprint(b + c)", [f"print({t[0]} + {t[1]})", f"print({t[0]} + {t[2]})", f"print({sum(t)})"]


def t_tuple_methods(r):
    t = tuple(r.choice([1, 2, 3, 4]) for _ in range(7))
    x = r.choice(t)
    m = r.choice(["count", "index"])
    other = "index" if m == "count" else "count"
    return f"t = {t}\nprint(t.{m}({x}))", [f"print({t}.{other}({x}))", f"print(len({t}))", f"print({t}.{m}({x}) + 1)"]


def t_single_tuple(r):
    value = r.choice(["(5)", "(5,)", "()", "5,", "('a')", "('a',)"])
    return f"x = {value}\nprint(type(x).__name__)", ["print('int')", "print('tuple')", "print('str')", "print('list')"]


def t_tuple_concat(r):
    t = tuple(r.sample(range(1, 9), 2))
    x = r.randint(10, 20)
    return f"t = {t}\nt = t + ({x},)\nprint(len(t), t[-1])", [f"print(len({t}), {t[-1]})", f"print({len(t) + 1}, {t[0]})", f"print({len(t)}, {x})"]


def t_dict_get(r):
    d = {k: r.randint(1, 99) for k in r.sample(["ana", "ben", "cris", "dina"], 3)}
    key = r.choice(list(d) + ["zed"])
    return f"scores = {d}\nprint(scores.get('{key}', 0))", ["print(None)", f"print(len({d}))", "print('zed')"]


def t_dict_update(r):
    d = {k: r.randint(1, 9) for k in r.sample(["x", "y", "z"], 2)}
    k = list(d)[0]
    inc = r.randint(2, 5)
    return (f"d = {d}\nd['{k}'] += {inc}\nd['w'] = 1\nprint(d)",
            [f"print({d})", f"print({ {**d, 'w': 1} })", f"print({ {**d, k: inc, 'w': 1} })"])


def t_dict_count(r):
    word = r.choice(["banana", "level", "letter", "success", "coffee"])
    return (f"counts = {{}}\nfor ch in '{word}':\n    counts[ch] = counts.get(ch, 0) + 1\nprint(max(counts.values()))",
            [f"print(len('{word}'))", f"print(len(set('{word}')))", "print(1)"])


def t_dict_keys(r):
    d = {k: i for i, k in enumerate(r.sample(["a", "b", "c", "d", "e"], 3))}
    return f"d = {d}\nprint(list(d.keys()))", [f"print(list({d}.values()))", f"print(sorted({d}, reverse=True))", f"print(list({d}.items()))"]


def t_dict_comp(r):
    n = r.randint(3, 5)
    return f"d = {{x: x ** 2 for x in range({n})}}\nprint(sum(d.values()))", [f"print(sum(range({n})))", f"print({n} ** 2)", f"print(sum(x ** 2 for x in range({n + 1})))"]


def t_set_len(r):
    nums = [r.randint(1, 6) for _ in range(8)]
    return f"s = set({nums})\nprint(len(s))", [f"print(len({nums}))", f"print(len(set({nums})) - 1)", f"print(max({nums}))"]


def t_set_ops(r):
    a = set(r.sample(range(1, 10), 4))
    b = set(r.sample(range(1, 10), 4))
    op, label = r.choice([("&", "intersection"), ("|", "union"), ("-", "difference"), ("^", "symmetric")])
    others = [o for o in ["&", "|", "-", "^"] if o != op]
    return f"a = {sorted(a)}\nb = {sorted(b)}\nprint(sorted(set(a) {op} set(b)))", [f"print(sorted(set({sorted(a)}) {o} set({sorted(b)})))" for o in others]


def t_set_string(r):
    word = r.choice(["banana", "mississippi", "programming", "assessment", "committee"])
    return f"print(len(set('{word}')))", [f"print(len('{word}'))", f"print(len(set('{word}')) + 1)", f"print('{word}'.count('{word[0]}'))"]


def t_func_basic(r):
    n, k = r.randint(2, 20), r.randint(2, 5)
    return f"def scale(x):\n    return x * {k}\n\nprint(scale({n}))", [f"print({n} + {k})", f"print({n} ** {k})", "print(None)"]


def t_func_default(r):
    a, b, c = r.randint(1, 9), r.randint(1, 9), r.randint(10, 20)
    return (f"def total(a, b={b}):\n    return a * 10 + b\n\nprint(total({a}), total({a}, {c}))",
            [f"print({a * 10 + b}, {a * 10 + b})", f"print({a + b}, {a + c})", f"print({a * 10}, {a * 10 + c})"])


def t_func_multi(r):
    nums = r.sample(range(1, 40), 4)
    return (f"def stats(nums):\n    return min(nums), max(nums)\n\nlo, hi = stats({nums})\nprint(hi - lo)",
            [f"print({max(nums)})", f"print({min(nums)} - {max(nums)})", f"print({sum(nums)})"])


def t_scope(r):
    a, b = r.randint(1, 9), r.randint(10, 20)
    return (f"x = {a}\n\ndef change():\n    x = {b}\n    return x\n\nchange()\nprint(x)",
            [f"print({b})", "print(None)", f"print({a + b})"])


def t_mutable_default(r):
    a, b = r.randint(1, 5), r.randint(6, 9)
    return (f"def add(x, items=[]):\n    items.append(x)\n    return items\n\nadd({a})\nprint(add({b}))",
            [f"print([{b}])", f"print([{a}])", f"print([{b}, {a}])"])


def t_factorial(r):
    n = r.randint(3, 7)
    return (f"def fact(n):\n    if n <= 1:\n        return 1\n    return n * fact(n - 1)\n\nprint(fact({n}))",
            [f"print(fact({n - 1}))" .replace("fact", "__import__('math').factorial"), f"print({n} * {n - 1})", f"print(sum(range(1, {n + 1})))"])


def t_fib(r):
    n = r.randint(5, 10)
    return (f"def fib(n):\n    if n < 2:\n        return n\n    return fib(n - 1) + fib(n - 2)\n\nprint(fib({n}))",
            [f"print({n} * 2)", f"print({n} - 1)", f"print({n} + {n - 1})"])


def t_sum_digits(r):
    n = r.randint(100, 9999)
    return (f"def sum_digits(n):\n    if n < 10:\n        return n\n    return n % 10 + sum_digits(n // 10)\n\nprint(sum_digits({n}))",
            [f"print(len(str({n})))", f"print({n} % 10)", f"print({n} // 10)"])


def t_power_rec(r):
    b, e = r.randint(2, 4), r.randint(2, 5)
    return (f"def power(b, e):\n    if e == 0:\n        return 1\n    return b * power(b, e - 1)\n\nprint(power({b}, {e}))",
            [f"print({b} * {e})", f"print({b} ** ({e} - 1))", f"print({e} ** {b})"])


def t_count_down(r):
    n = r.randint(3, 6)
    return (f"def countdown(n):\n    if n == 0:\n        return 'go'\n    return str(n) + countdown(n - 1)\n\nprint(countdown({n}))",
            [f"print('{''.join(str(i) for i in range(1, n + 1))}go')", f"print('{''.join(str(i) for i in range(n, -1, -1))}')", f"print('go{''.join(str(i) for i in range(n, 0, -1))}')"])


ERROR_SNIPPETS = ["int('abc')", "[1, 2, 3][5]", "{'a': 1}['b']", "10 / 0", "'age: ' + 20", "print(undefined_total)",
                  "len(5)", "import not_a_real_module", "open('missing_file_123.txt')", "x = (1, 2)\nx[0] = 5",
                  "'abc'.upper(1)", "float('1,5')"]
ERROR_NAMES = ["ValueError", "IndexError", "KeyError", "ZeroDivisionError", "TypeError", "NameError",
               "ModuleNotFoundError", "FileNotFoundError", "AttributeError"]


def t_error_name(r):
    snippet = r.choice(ERROR_SNIPPETS)
    answer = error_name(snippet)
    wrong = [n for n in ERROR_NAMES if n != answer]
    r.shuffle(wrong)
    return ("ERR::" + snippet, [f"print('{w}')" for w in wrong[:3]])


def t_try_flow(r):
    bad = r.choice([True, False])
    value = "'x'" if bad else str(r.randint(1, 9))
    code = (f"try:\n    n = int({value})\nexcept ValueError:\n    print('bad')\nelse:\n    print('ok')\n"
            f"finally:\n    print('done')")
    return code, ["print('bad')", "print('ok')", "print('ok')\nprint('bad')\nprint('done')", "print('done')"]


def t_class_output(r):
    name, n = r.choice(["Rex", "Mingming", "Bantay", "Kiki"]), r.randint(2, 6)
    return (f"class Pet:\n    def __init__(self, name):\n        self.name = name\n\n    def speak(self, times):\n"
            f"        return self.name + '!' * times\n\np = Pet('{name}')\nprint(p.speak({n}))",
            [f"print('{name}' * {n})", f"print('{name}!')", f"print('{name}' + '!' * {n - 1})"])


def t_class_counter(r):
    n = r.randint(2, 5)
    return (f"class Counter:\n    total = 0\n\n    def __init__(self):\n        Counter.total += 1\n\n"
            f"for _ in range({n}):\n    Counter()\nprint(Counter.total)",
            [f"print({n - 1})", "print(1)", "print(0)"])


def t_inherit_super(r):
    base, extra = r.randint(100, 500), r.randint(10, 90)
    return (f"class Employee:\n    def __init__(self, pay):\n        self.pay = pay\n\n    def salary(self):\n"
            f"        return self.pay\n\nclass Manager(Employee):\n    def salary(self):\n"
            f"        return super().salary() + {extra}\n\nprint(Manager({base}).salary())",
            [f"print({base})", f"print({extra})", f"print({base} - {extra})"])


def t_isinstance(r):
    cls = r.choice(["Dog", "Animal"])
    check = r.choice(["Animal", "Dog"])
    return (f"class Animal:\n    pass\n\nclass Dog(Animal):\n    pass\n\nx = {cls}()\nprint(isinstance(x, {check}))",
            ["print(not isinstance(" + cls + "(), " + check + ")) if False else print('Error')", "print('Animal')", "print(None)"])


def t_polymorph(r):
    w, h, s = r.randint(2, 6), r.randint(2, 6), r.randint(2, 5)
    return (f"class Shape:\n    def area(self):\n        return 0\n\nclass Rect(Shape):\n    def __init__(self, w, h):\n"
            f"        self.w, self.h = w, h\n\n    def area(self):\n        return self.w * self.h\n\n"
            f"class Square(Rect):\n    def __init__(self, s):\n        super().__init__(s, s)\n\n"
            f"shapes = [Rect({w}, {h}), Square({s}), Shape()]\nprint(sum(x.area() for x in shapes))",
            [f"print({w * h})", f"print({w * h + s})", f"print({w + h + s})"])


def t_private(r):
    n = r.randint(100, 999)
    return (f"class Account:\n    def __init__(self, pin):\n        self.__pin = pin\n\n    def check(self, pin):\n"
            f"        return self.__pin == pin\n\na = Account({n})\nprint(a.check({n}), hasattr(a, '__pin'))",
            [f"print(True, True)", f"print(False, False)", f"print({n}, True)"])


TEMPLATES = {
    "Arithmetic Operators": [(t_floor_div, "easy", "apply", 4), (t_modulo, "easy", "apply", 4), (t_power, "easy", "apply", 3),
                             (t_precedence, "average", "apply", 4), (t_mixed, "average", "analyze", 3),
                             (t_neg_floor, "difficult", "analyze", 3), (t_neg_mod, "difficult", "analyze", 3),
                             (t_power_chain, "difficult", "analyze", 2)],
    "Variables and Data Types": [(t_type_name, "easy", "remember", 6), (t_str_concat, "easy", "apply", 3),
                                 (t_cast_sum, "average", "apply", 4), (t_int_trunc, "average", "apply", 3),
                                 (t_bool_str, "difficult", "analyze", 5)],
    "Strings and String Methods": [(t_upper, "easy", "apply", 4), (t_len, "easy", "apply", 3), (t_index, "easy", "apply", 3),
                                   (t_slice, "average", "apply", 3), (t_reverse, "average", "apply", 2),
                                   (t_split_join, "average", "apply", 2), (t_find_count, "difficult", "analyze", 3),
                                   (t_fstring, "difficult", "apply", 2), (t_strip_replace, "difficult", "analyze", 2)],
    "Selection Statements": [(t_if_else, "easy", "apply", 6), (t_grade, "average", "apply", 6),
                             (t_logic, "average", "analyze", 3), (t_short_circuit, "difficult", "analyze", 5)],
    "Loops": [(t_for_sum, "easy", "apply", 5), (t_range_list, "average", "apply", 4), (t_while, "average", "analyze", 3),
              (t_break_continue, "difficult", "analyze", 5)],
    "Lists": [(t_list_index, "easy", "apply", 6), (t_list_ops, "average", "apply", 4), (t_list_slice, "average", "apply", 3),
              (t_alias, "difficult", "analyze", 3), (t_comprehension, "difficult", "analyze", 3)],
    "Tuples": [(t_tuple_index, "easy", "apply", 6), (t_unpack, "average", "apply", 4), (t_tuple_methods, "average", "apply", 3),
               (t_single_tuple, "difficult", "analyze", 4), (t_tuple_concat, "difficult", "apply", 2)],
    "Dictionaries": [(t_dict_get, "easy", "apply", 6), (t_dict_update, "average", "apply", 4), (t_dict_keys, "average", "apply", 3),
                     (t_dict_count, "difficult", "analyze", 3), (t_dict_comp, "difficult", "apply", 2)],
    "Sets": [(t_set_len, "easy", "apply", 6), (t_set_ops, "average", "apply", 7), (t_set_string, "difficult", "analyze", 5)],
    "Functions": [(t_func_basic, "easy", "apply", 6), (t_func_default, "average", "apply", 4), (t_func_multi, "average", "apply", 3),
                  (t_scope, "difficult", "analyze", 3), (t_mutable_default, "difficult", "analyze", 2)],
    "Recursion": [(t_factorial, "easy", "apply", 4), (t_power_rec, "easy", "apply", 3), (t_fib, "average", "apply", 4),
                  (t_sum_digits, "average", "analyze", 3), (t_count_down, "difficult", "analyze", 4)],
    "Exceptions": [(t_error_name, "easy", "remember", 9), (t_try_flow, "average", "analyze", 2)],
    "Classes and Objects": [(t_class_output, "average", "apply", 4), (t_class_counter, "difficult", "analyze", 3)],
    "Inheritance": [(t_inherit_super, "average", "apply", 4), (t_isinstance, "difficult", "analyze", 3)],
    "Polymorphism": [(t_polymorph, "difficult", "analyze", 4)],
    "Access Modifiers": [(t_private, "difficult", "analyze", 2)],
}

# ---------------------------------------------------------------------------
# Hand-written concept items: (type, difficulty, bloom, stem, choices, answer)
# ---------------------------------------------------------------------------
M, T, I = "mcq", "tf", "identification"
CONCEPTS = {
    "Variables and Data Types": [
        (M, "easy", "remember", "Which symbol starts a single-line comment in Python?", ["#", "//", "--", "/*"], "#"),
        (T, "easy", "remember", "A Python variable name may start with a digit, as in 2total.", [], "False"),
        (I, "easy", "remember", "What built-in function returns the data type of a value?", [], "type|type()"),
        (M, "average", "understand", "Which of these is an immutable data type?", ["str", "list", "dict", "set"], "str"),
        (T, "average", "understand", "In Python, a variable can hold an int first and a str later in the same program.", [], "True"),
        (M, "difficult", "analyze", "Why does 0.1 + 0.2 == 0.3 evaluate to False in Python?",
         ["Floats are stored in binary and cannot represent 0.1 exactly", "The + operator rounds the result down",
          "Python compares floats by their string form", "0.3 is stored as an integer"],
         "Floats are stored in binary and cannot represent 0.1 exactly"),
    ],
    "Arithmetic Operators": [
        (I, "easy", "remember", "Which operator gives the remainder of a division?", [], "%|modulo|modulus"),
        (M, "average", "understand", "Which operator has the highest precedence?", ["**", "*", "+", "//"], "**"),
    ],
    "Input and Output": [
        (M, "easy", "remember", "What data type does input() always return?", ["str", "int", "float", "It depends on what the user types"], "str"),
        (T, "easy", "remember", "print('A', 'B') prints A and B separated by a space by default.", [], "True"),
        (I, "easy", "remember", "Which keyword argument of print() changes what is printed at the end of the line?", [], "end"),
        (M, "easy", "understand", "Which call reads a whole number typed by the user?",
         ["int(input('Age: '))", "input(int('Age: '))", "input('Age: ', int)", "read_int('Age: ')"], "int(input('Age: '))"),
        (I, "easy", "remember", "Which keyword argument of print() changes the text placed between values?", [], "sep"),
        (M, "average", "apply", "What does print('a', 'b', sep='-', end='!') display?", ["a-b!", "a b!", "a-b", "a b-!"], "a-b!"),
        (T, "average", "understand", "int(input()) raises ValueError when the user types 3.5.", [], "True"),
        (M, "average", "apply", "Which f-string prints the price 7.5 as 7.50?",
         ["f'{price:.2f}'", "f'{price:2}'", "f'{price.2f}'", "f'{price:%2}'"], "f'{price:.2f}'"),
        (I, "average", "apply", "What string method removes the spaces around text the user typed?", [], "strip|strip()"),
        (M, "average", "understand", "What is the safest way to read a number that might be typed wrongly?",
         ["Wrap int(input()) in try/except ValueError", "Use eval(input())", "Use input() and hope it is a number",
          "Use float() only"], "Wrap int(input()) in try/except ValueError"),
        (M, "difficult", "analyze", "Why should eval(input()) never be used to read numbers?",
         ["It runs any Python code the user types", "It is slower than int()", "It always returns a string",
          "It cannot read negative numbers"], "It runs any Python code the user types"),
        (T, "difficult", "analyze", "input() includes the newline character from the Enter key in the string it returns.", [], "False"),
        (I, "difficult", "apply", "Which string method splits '10 20 30' typed on one line into separate parts?", [], "split|split()"),
        (M, "difficult", "apply", "Which line reads two integers typed on one line, like '4 9'?",
         ["a, b = map(int, input().split())", "a, b = int(input())", "a, b = input().int()", "a, b = int(input().split())"],
         "a, b = map(int, input().split())"),
    ],
    "Strings and String Methods": [
        (T, "easy", "remember", "Strings in Python are immutable.", [], "True"),
        (I, "average", "remember", "Which string method checks whether every character is a digit?", [], "isdigit|isdigit()"),
    ],
    "Selection Statements": [
        (M, "easy", "remember", "Which keyword checks another condition after an if?", ["elif", "else if", "elseif", "then"], "elif"),
        (T, "average", "understand", "In an if-elif-else chain, more than one block can run when several conditions are true.", [], "False"),
    ],
    "Loops": [
        (M, "easy", "remember", "Which statement skips the rest of the current loop pass and moves to the next one?",
         ["continue", "break", "pass", "skip"], "continue"),
        (I, "easy", "remember", "Which statement ends a loop immediately?", [], "break"),
        (T, "average", "understand", "range(5) produces the numbers 1 to 5.", [], "False"),
    ],
    "Lists": [
        (M, "easy", "remember", "Which method adds one element to the end of a list?", ["append()", "add()", "insert()", "extend()"], "append()"),
        (T, "average", "understand", "list.sort() returns a new sorted list and leaves the original unchanged.", [], "False"),
    ],
    "Tuples": [
        (T, "easy", "remember", "A tuple can be changed after it is created.", [], "False"),
        (M, "average", "understand", "Why might you store GPS coordinates in a tuple instead of a list?",
         ["They should not change and can be dictionary keys", "Tuples hold more items", "Tuples sort faster", "Lists cannot hold floats"],
         "They should not change and can be dictionary keys"),
    ],
    "Dictionaries": [
        (M, "easy", "remember", "What does a dictionary store?", ["Key-value pairs", "Only sorted values", "Duplicate keys", "Only strings"], "Key-value pairs"),
        (T, "average", "understand", "Reading a missing key with d['k'] raises KeyError, but d.get('k') returns None.", [], "True"),
        (I, "difficult", "remember", "Which data types can be used as dictionary keys: mutable or immutable (hashable)?", [], "immutable|hashable|immutable (hashable)"),
    ],
    "Sets": [
        (T, "easy", "remember", "A set keeps only unique values.", [], "True"),
        (M, "average", "understand", "Why is `x in my_set` usually faster than `x in my_list` for large collections?",
         ["Sets use hashing for direct lookup", "Sets are always sorted", "Lists are stored on disk", "Sets hold fewer items"],
         "Sets use hashing for direct lookup"),
        (I, "average", "apply", "What expression creates an empty set? ({} creates an empty dict.)", [], "set()"),
    ],
    "Functions": [
        (I, "easy", "remember", "Which keyword defines a function?", [], "def"),
        (T, "easy", "remember", "A function without a return statement returns None.", [], "True"),
        (M, "average", "understand", "What is a parameter?", ["A name in the function definition that receives a value",
         "The value passed when calling", "A global variable", "The function's return value"],
         "A name in the function definition that receives a value"),
    ],
    "Modules and Packages": [
        (I, "easy", "remember", "Which keyword brings a module into your program?", [], "import"),
        (M, "easy", "remember", "Which module provides randint() and shuffle()?", ["random", "math", "os", "sys"], "random"),
        (T, "easy", "remember", "Any .py file can be imported as a module.", [], "True"),
        (M, "easy", "understand", "What does `from math import sqrt` allow you to do?",
         ["Call sqrt() without the math. prefix", "Import every function in math", "Rename math to sqrt", "Install the math package"],
         "Call sqrt() without the math. prefix"),
        (I, "easy", "remember", "What file name marks a folder as a regular Python package?", [], "__init__.py"),
        (M, "average", "understand", "What is the value of __name__ when a file is run directly?", ["'__main__'", "The file name", "None", "'main'"], "'__main__'"),
        (T, "average", "understand", "pip installs third-party packages into the active environment.", [], "True"),
        (M, "average", "apply", "Which command saves the installed packages and versions to a file?",
         ["pip freeze > requirements.txt", "pip list > requirements.txt --exact", "pip save requirements.txt", "python -m venv requirements.txt"],
         "pip freeze > requirements.txt"),
        (I, "average", "apply", "Which command creates a virtual environment folder named .venv?", [], "python -m venv .venv"),
        (M, "average", "understand", "Why use a virtual environment for each project?",
         ["Each project keeps its own package versions", "It makes Python run faster", "It is required to use import", "It hides your code"],
         "Each project keeps its own package versions"),
        (M, "difficult", "analyze", "What is the difference between pip list and pip freeze?",
         ["pip freeze prints name==version lines for requirements.txt; pip list prints a readable table",
          "pip list installs packages; pip freeze removes them", "They are identical", "pip freeze shows only standard-library modules"],
         "pip freeze prints name==version lines for requirements.txt; pip list prints a readable table"),
        (T, "difficult", "analyze", "Code under `if __name__ == '__main__':` runs when the module is imported by another file.", [], "False"),
        (M, "difficult", "analyze", "A file named random.py in your project folder breaks `import random` elsewhere. Why?",
         ["Python finds your file first on the import path", "random is a reserved word", "Two modules cannot share a folder", "pip removed the real module"],
         "Python finds your file first on the import path"),
        (I, "difficult", "apply", "In `python -m pipeline.run`, what does the -m option tell Python to run?", [], "a module|module|the module"),
    ],
    "Recursion": [
        (I, "easy", "remember", "What do you call the condition that stops a recursive function?", [], "base case"),
        (T, "average", "understand", "A recursive function without a base case can raise RecursionError.", [], "True"),
        (M, "difficult", "analyze", "Which problem is the most natural fit for recursion?",
         ["Walking a folder tree with subfolders of unknown depth", "Adding two numbers", "Reading one line of input", "Printing a fixed message"],
         "Walking a folder tree with subfolders of unknown depth"),
    ],
    "Exceptions": [
        (M, "easy", "remember", "Which block always runs, whether or not an exception happened?", ["finally", "else", "except", "raise"], "finally"),
        (T, "average", "understand", "The else block of a try statement runs only when no exception was raised.", [], "True"),
        (I, "average", "remember", "Which keyword creates an exception on purpose?", [], "raise"),
        (M, "average", "apply", "How do you define a custom exception?", ["class GradeError(Exception): pass",
         "def GradeError(): raise", "exception GradeError", "GradeError = Exception()"], "class GradeError(Exception): pass"),
        (M, "difficult", "analyze", "Why is a bare `except:` considered bad practice?",
         ["It hides every error, including bugs you did not expect", "It is a syntax error", "It runs slower", "It only catches ValueError"],
         "It hides every error, including bugs you did not expect"),
        (T, "difficult", "understand", "`raise NewError(...) from exc` keeps the original exception as the cause.", [], "True"),
    ],
    "File Input and Output": [
        (M, "easy", "remember", "Which mode opens a file for reading text?", ["'r'", "'w'", "'a'", "'x'"], "'r'"),
        (T, "easy", "understand", "Opening an existing file with mode 'w' erases its contents.", [], "True"),
        (I, "easy", "remember", "Which keyword opens a file so it closes automatically, as in `___ open(...) as f:`?", [], "with"),
        (M, "easy", "remember", "Which mode adds text to the end of a file without erasing it?", ["'a'", "'w'", "'r'", "'rb'"], "'a'"),
        (I, "easy", "remember", "Which standard-library module reads and writes comma-separated files?", [], "csv"),
        (M, "average", "apply", "Which code reads each line of notes.txt without the newline characters?",
         ["[line.rstrip('\\n') for line in open('notes.txt')]", "open('notes.txt').read()", "open('notes.txt', 'w').readlines()", "notes.txt.lines()"],
         "[line.rstrip('\\n') for line in open('notes.txt')]"),
        (T, "average", "understand", "csv.DictReader returns each row as a dictionary keyed by the header row.", [], "True"),
        (M, "average", "apply", "Which function writes a Python dict to a file as JSON?", ["json.dump(data, f)", "json.loads(data)", "json.read(f)", "f.write(data)"], "json.dump(data, f)"),
        (I, "average", "apply", "Which exception is raised when you open a file that does not exist for reading?", [], "FileNotFoundError"),
        (M, "average", "understand", "Why pass encoding='utf-8' to open()?",
         ["So names with letters like n-tilde are read the same on every computer", "It makes the file smaller", "It is needed for binary files", "It locks the file"],
         "So names with letters like n-tilde are read the same on every computer"),
        (M, "difficult", "analyze", "What is the difference between json.load and json.loads?",
         ["load reads from a file object; loads reads from a string", "load is faster", "loads writes JSON", "There is no difference"],
         "load reads from a file object; loads reads from a string"),
        (T, "difficult", "analyze", "When writing CSV on Windows you should open the file with newline='' to avoid blank rows.", [], "True"),
        (I, "difficult", "apply", "Which file mode creates a file but fails if the file already exists?", [], "x|'x'"),
    ],
    "Classes and Objects": [
        (I, "easy", "remember", "What is the name of the constructor method in a Python class?", [], "__init__"),
        (M, "easy", "remember", "What does `self` refer to inside a method?", ["The current object", "The class name", "The parent class", "The module"], "The current object"),
        (T, "easy", "remember", "A class is a blueprint, and an object is an instance of that class.", [], "True"),
        (M, "easy", "remember", "What do you call a variable stored on each object, like self.name?", ["Instance variable", "Global variable", "Local constant", "Class method"], "Instance variable"),
        (I, "easy", "apply", "Write the code that creates an object of class Student named s (no arguments).", [], "s = Student()|s=Student()"),
        (T, "average", "understand", "A class variable is shared by every object of that class.", [], "True"),
        (M, "average", "understand", "Which method controls what print(obj) shows?", ["__str__", "__init__", "__print__", "__show__"], "__str__"),
        (M, "difficult", "analyze", "What decorator makes a method readable like an attribute, as in item.total?", ["@property", "@staticmethod", "@classmethod", "@attribute"], "@property"),
        (I, "difficult", "understand", "Which decorator defines a method that receives the class (cls) instead of the object?", [], "@classmethod|classmethod"),
    ],
    "Inheritance": [
        (M, "easy", "remember", "In `class Manager(Employee):`, which is the parent class?", ["Employee", "Manager", "object only", "Both"], "Employee"),
        (T, "easy", "remember", "A child class inherits the methods of its parent class.", [], "True"),
        (I, "easy", "remember", "Which built-in function calls the parent class's method from a child class?", [], "super|super()"),
        (M, "easy", "understand", "Which relationship best describes inheritance?", ["is-a", "has-a", "uses-a", "part-of"], "is-a"),
        (I, "easy", "remember", "What is the class that every Python class inherits from by default?", [], "object"),
        (T, "average", "understand", "A child class can add new methods that the parent class does not have.", [], "True"),
        (M, "average", "apply", "What happens if a child class defines __init__ but does not call super().__init__()?",
         ["The parent's setup code does not run", "Python raises SyntaxError", "The parent __init__ runs twice", "The class cannot be created"],
         "The parent's setup code does not run"),
        (M, "average", "understand", "Which function checks whether one class is a subclass of another?", ["issubclass()", "isinstance()", "type()", "super()"], "issubclass()"),
        (T, "difficult", "analyze", "Python supports multiple inheritance, such as class C(A, B).", [], "True"),
        (I, "difficult", "understand", "What is the name of the order Python uses to search classes for a method (shortened as MRO)?", [], "method resolution order"),
    ],
    "Polymorphism": [
        (M, "easy", "remember", "What is polymorphism?", ["One interface, different behaviour in each class", "Hiding data with __",
         "Copying a class", "Running code in parallel"], "One interface, different behaviour in each class"),
        (T, "easy", "understand", "Method overriding means a subclass defines a method with the same name as its parent.", [], "True"),
        (I, "easy", "remember", "What term describes a subclass replacing a parent method with its own version?", [], "overriding|method overriding"),
        (M, "easy", "apply", "len('abc') and len([1, 2]) both work. This is an example of:", ["Polymorphism", "Encapsulation", "Recursion", "Slicing"], "Polymorphism"),
        (T, "easy", "understand", "The + operator joins strings but adds numbers; this is a form of polymorphism.", [], "True"),
        (M, "average", "understand", "A loop calls item.check_answer() on MCQ, True/False and Identification items. What makes this work?",
         ["Each subclass overrides check_answer()", "All items are the same class", "Python converts them to strings", "check_answer is a global function"],
         "Each subclass overrides check_answer()"),
        (I, "average", "apply", "Which exception should a base-class method raise to force subclasses to override it?", [], "NotImplementedError"),
        (M, "average", "understand", "What is duck typing?", ["Using an object by what methods it has, not its class",
         "Converting types automatically", "Copying objects", "Typing code quickly"], "Using an object by what methods it has, not its class"),
        (T, "average", "understand", "Polymorphism lets new item types be added without changing the code that prints a test.", [], "True"),
        (M, "difficult", "analyze", "Which module helps you declare a base class whose methods must be overridden?", ["abc", "typing", "functools", "inspect"], "abc"),
        (T, "difficult", "analyze", "Defining __eq__ in a class changes what the == operator does for its objects.", [], "True"),
    ],
    "Access Modifiers": [
        (M, "easy", "remember", "By convention, what does a single underscore prefix like self._email mean?",
         ["Protected: meant for internal use", "Private and fully hidden", "A constant", "A class variable"], "Protected: meant for internal use"),
        (T, "easy", "remember", "Python attributes are public unless named with underscores.", [], "True"),
        (I, "easy", "remember", "How many leading underscores mark a private attribute such as self.__pin?", [], "2|two"),
        (M, "easy", "understand", "Why hide a password hash in a private attribute?", ["So other code cannot read or overwrite it by accident",
         "To make the program faster", "So it prints nicely", "Python requires it"], "So other code cannot read or overwrite it by accident"),
        (T, "easy", "understand", "Encapsulation means keeping data and the methods that use it together in a class.", [], "True"),
        (I, "average", "understand", "What does Python rename self.__pin to inside class Account (name mangling)?", [], "_Account__pin"),
        (M, "average", "apply", "What is the best way to let other code read a protected value safely?", ["Add a @property getter", "Make it global",
         "Print it", "Rename it without underscores everywhere"], "Add a @property getter"),
        (T, "average", "understand", "A single underscore attribute can still be read from outside the class.", [], "True"),
        (M, "average", "understand", "What does a property setter allow you to add?", ["Validation before a value is stored", "A second constructor",
         "Faster attribute access", "Automatic saving to disk"], "Validation before a value is stored"),
        (M, "difficult", "analyze", "Is Python's double-underscore privacy a security feature?", ["No, it only prevents accidental access",
         "Yes, the value is encrypted", "Yes, it cannot be read in any way", "No, it deletes the value"], "No, it only prevents accidental access"),
        (T, "difficult", "analyze", "Name mangling helps a subclass avoid clashing with a parent's private attribute of the same name.", [], "True"),
    ],
    "Git and GitHub": [
        (I, "easy", "remember", "Which Git command records staged changes in the repository history?", [], "git commit|commit"),
        (M, "easy", "remember", "Which command copies a remote repository to your computer?", ["git clone", "git pull", "git init", "git copy"], "git clone"),
        (T, "easy", "remember", "git add puts changes in the staging area.", [], "True"),
        (M, "easy", "remember", "Which file tells Git which files to ignore?", [".gitignore", ".env", "README.md", "requirements.txt"], ".gitignore"),
        (I, "easy", "remember", "Which command uploads your local commits to GitHub?", [], "git push|push"),
        (M, "average", "understand", "Why should .env never be committed?", ["It holds secrets like API keys", "Git cannot store it",
         "It is too large", "GitHub deletes it"], "It holds secrets like API keys"),
        (T, "average", "understand", "GitHub counts a commit for a contributor only if the commit email matches their GitHub account.", [], "True"),
        (M, "average", "apply", "Which command creates and switches to a new branch named feature/tos?",
         ["git checkout -b feature/tos", "git branch feature/tos --go", "git switch feature/tos --new-only", "git commit -b feature/tos"],
         "git checkout -b feature/tos"),
        (I, "average", "understand", "What GitHub feature lets a teammate review a branch before it is merged?", [], "pull request|pr"),
        (M, "average", "understand", "Which is the best commit message?", ["feat: validate TOS weights add up to 100", "update", "fixed stuff", "asdf"],
         "feat: validate TOS weights add up to 100"),
        (M, "difficult", "analyze", "A secret key was committed and pushed. What must you do first?", ["Revoke or rotate the key",
         "Delete the file in a new commit only", "Make the repo private only", "Rename the variable"], "Revoke or rotate the key"),
        (T, "difficult", "analyze", "git pull is a git fetch followed by a merge (or rebase).", [], "True"),
        (I, "difficult", "apply", "Which command shows who changed each line of a file?", [], "git blame|blame"),
    ],
    "Unit Testing": [
        (I, "easy", "remember", "What is the name of Python's built-in testing module?", [], "unittest"),
        (M, "easy", "remember", "Test methods in a unittest.TestCase must start with:", ["test", "check", "it_", "should"], "test"),
        (T, "easy", "remember", "setUp() runs before every test method in a TestCase.", [], "True"),
        (M, "easy", "remember", "Which assertion checks that two values are equal?", ["assertEqual", "assertTrue", "assertIs", "assertIn"], "assertEqual"),
        (I, "easy", "apply", "Complete the command that discovers and runs all tests: python -m unittest ___ -s tests -v", [], "discover"),
        (M, "average", "apply", "Which assertion checks that a function raises InvalidItemError?", ["assertRaises", "assertError", "assertFalse", "assertWarns"], "assertRaises"),
        (T, "average", "understand", "Unit tests should call the real external API so they test real data.", [], "False"),
        (M, "average", "understand", "What does unittest.mock.patch do in a test?", ["Temporarily replaces an object with a fake",
         "Fixes bugs automatically", "Installs packages", "Skips the test"], "Temporarily replaces an object with a fake"),
        (I, "average", "understand", "Name the three kinds of cases each pipeline stage should be tested with: positive, negative and ____.", [], "boundary"),
        (M, "average", "apply", "Which Flask helper sends fake requests to your routes inside a test?", ["app.test_client()", "app.run()", "requests.get()", "flask.fake()"], "app.test_client()"),
        (M, "difficult", "analyze", "Why test the boundary value 100 when weights must add up to 100?", ["Off-by-one mistakes happen at the edges",
         "100 is a lucky number", "Python treats 100 specially", "Boundary tests run faster"], "Off-by-one mistakes happen at the edges"),
        (T, "difficult", "analyze", "A test that passes only when run after another test is a sign of shared state between tests.", [], "True"),
    ],
    "REST APIs and Flask": [
        (M, "easy", "remember", "Which HTTP method is normally used to create a new resource?", ["POST", "GET", "DELETE", "HEAD"], "POST"),
        (I, "easy", "remember", "Which HTTP status code means 'Not Found'?", [], "404"),
        (T, "easy", "remember", "REST APIs commonly send and receive data as JSON.", [], "True"),
        (M, "easy", "remember", "Which status code means a resource was created?", ["201", "200", "204", "301"], "201"),
        (I, "easy", "remember", "Which Flask decorator links a URL to a function?", [], "@app.route|route|app.route"),
        (M, "average", "understand", "What does Flask do that python -m http.server cannot?", ["Run Python code for each request, like an API",
         "Serve HTML files", "Open a port", "Show folders"], "Run Python code for each request, like an API"),
        (T, "average", "understand", "PUT /api/items/5 should update item 5, and DELETE /api/items/5 should remove it.", [], "True"),
        (M, "average", "apply", "Which status code fits a POST with a missing required field?", ["400", "200", "404", "500"], "400"),
        (I, "average", "apply", "Which Flask function turns a dict into a JSON response?", [], "jsonify|jsonify()"),
        (M, "average", "understand", "Why use ? placeholders in SQL instead of joining strings?", ["They stop SQL injection",
         "They make queries shorter", "SQLite requires them", "They sort results"], "They stop SQL injection"),
        (M, "difficult", "analyze", "Which status code fits a request from a signed-in user who lacks permission?", ["403", "401", "404", "409"], "403"),
        (T, "difficult", "analyze", "An API key that the browser needs to call a service should be placed in the page JavaScript.", [], "False"),
        (I, "difficult", "apply", "Which status code means a request conflicts with existing data, like a duplicate question?", [], "409"),
    ],
}


def _choices_from(answer, distractor_codes, rng):
    seen = {answer}
    choices = [answer]
    for code in distractor_codes:
        try:
            value = run(code)
        except Exception:  # a distractor that errors is simply skipped
            continue
        if value and value not in seen and len(value) <= 80:
            seen.add(value)
            choices.append(value)
        if len(choices) == 4:
            break
    for filler in ("Error", "None", "Nothing is printed"):
        if len(choices) >= 4:
            break
        if filler not in seen:
            choices.append(filler)
            seen.add(filler)
    rng.shuffle(choices)
    return choices


def build_bank(seed: int = 2026) -> list:
    """Return a list of raw item rows (same columns as the CSV import)."""
    rng = random.Random(seed)
    rows, seen_stems = [], set()
    for topic, templates in TEMPLATES.items():
        for maker, difficulty, bloom, count in templates:
            made, attempts = 0, 0
            while made < count and attempts < count * 25:
                attempts += 1
                code, distractors = maker(rng)
                if code.startswith("ERR::"):
                    snippet = code[5:]
                    answer = error_name(snippet)
                    stem = f"Which exception does this code raise?\n\n{snippet}"
                else:
                    answer = run(code)
                    stem = STEM_PREFIX + code
                if stem in seen_stems or not answer:
                    continue
                seen_stems.add(stem)
                kind = ("mcq", "mcq", "identification", "mcq", "tf")[made % 5]
                if " / " in answer and kind == "identification":
                    kind = "mcq"  # multi-line outputs are clearer as multiple choice
                choices = _choices_from(answer, distractors, rng)
                if kind == "tf":
                    shown = answer if rng.random() < 0.5 else next(c for c in choices if c != answer)
                    body = stem.split("\n\n", 1)[1]
                    label = "raises" if code.startswith("ERR::") else "prints"
                    rows.append(_row("tf", topic, f"This code {label} {shown}.\n\n{body}", [],
                                     "True" if shown == answer else "False", difficulty, bloom))
                elif kind == "identification":
                    rows.append(_row("identification", topic, stem, [], answer, difficulty, bloom))
                else:
                    rows.append(_row("mcq", topic, stem, choices, answer, difficulty, bloom))
                made += 1
    for topic, items in CONCEPTS.items():
        for kind, difficulty, bloom, stem, choices, answer in items:
            rows.append(_row(kind, topic, stem, choices, answer, difficulty, bloom))
    return rows


def _row(kind, topic, stem, choices, answer, difficulty, bloom):
    return {"item_type": kind, "topic": topic, "stem": stem, "choices": "|".join(choices),
            "answer": answer, "difficulty": difficulty, "bloom": bloom,
            "points": "2" if difficulty == "difficult" else "1", "source": "seed"}


if __name__ == "__main__":
    bank = build_bank()
    from collections import Counter
    print(len(bank), "items")
    print(Counter((r["topic"], r["difficulty"]) for r in bank).most_common(80))
