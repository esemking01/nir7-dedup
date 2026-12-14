"""Разбирает report.txt в JSON-структуру для сборщика docx: нумерует ссылки
на источники в порядке первого упоминания, подставляет фрагменты кода и данных."""
import ast
import csv
import json
import re
import sys

from bib import BIB

sys.path.insert(0, "..")
SRC = open("../dedup.py", encoding="utf-8").read()
TREE = ast.parse(SRC)


def func_src(*names):
    out = []
    for node in TREE.body:
        if isinstance(node, (ast.FunctionDef, ast.Assign)) and (
                getattr(node, "name", None) in names or
                (isinstance(node, ast.Assign) and node.targets[0].id in names)):
            seg = ast.get_source_segment(SRC, node)
            # декоратор
            if isinstance(node, ast.FunctionDef) and node.decorator_list:
                seg = "@" + ast.get_source_segment(SRC, node.decorator_list[0]) + "\n" + seg
            out.append(seg)
    return "\n\n".join(out)


CODE = {
    "norm": func_src("LAT2CYR", "NON_CYR", "norm_name", "gender"),
    "sim": func_src("name_sim", "dob_sim", "sim_vector"),
    "block": func_src("blocking_keys", "candidate_pairs"),
    "model": func_src("agreement", "score", "confirmed", "veto"),
}

order = []


def cite(m):
    keys = [k.strip().lstrip("@") for k in m.group(1).split(",")]
    nums = []
    for k in keys:
        if k not in BIB:
            raise KeyError(k)
        if k not in order:
            order.append(k)
        nums.append(order.index(k) + 1)
    return ", ".join(f"[{n}]" for n in nums) if len(nums) > 1 else f"[{nums[0]}]"


blocks = []
lines = open("report.txt", encoding="utf-8").read().split("\n")
i = 0
while i < len(lines):
    ln = lines[i]
    i += 1
    if not ln.strip():
        continue
    ln = re.sub(r"\[(@[^\]]+)\]", cite, ln)
    if ln.startswith("@TABLE"):
        cap = ln[7:]
        widths = None
        rows = []
        while not lines[i].startswith("@END"):
            t = re.sub(r"\[(@[^\]]+)\]", cite, lines[i])
            if t.startswith("@W "):
                widths = [int(x) for x in t[3:].split(",")]
            else:
                rows.append(t.split("|"))
            i += 1
        i += 1
        blocks.append(dict(t="table", cap=cap, widths=widths, rows=rows))
    elif ln.startswith("@"):
        tag, _, rest = ln.partition(" ")
        tag = tag[1:]
        if tag == "FIG":
            path, cap, w = rest.split("|")
            blocks.append(dict(t="fig", path=path, cap=cap, w=float(w)))
        elif tag == "EQ":
            f, n = rest.rsplit("|", 1)
            blocks.append(dict(t="eq", text=f, n=n))
        elif tag == "ABBR":
            a, b = rest.split("|")
            blocks.append(dict(t="abbr", a=a, b=b))
        elif tag == "APP":
            a, b = rest.split("|")
            blocks.append(dict(t="app", a=a, b=b))
        elif tag == "CODEFILE":
            blocks.append(dict(t="code", text=CODE[rest]))
        elif tag in ("H0", "H1", "H2", "NOIND", "CAPT"):
            blocks.append(dict(t=tag, text=rest))
        else:
            blocks.append(dict(t=tag, text=rest))
    elif ln.startswith("- "):
        blocks.append(dict(t="li", text=ln[2:]))
    else:
        blocks.append(dict(t="p", text=ln))

# приложение Б: фрагмент данных
rows = list(csv.DictReader(open("../data/test.csv", encoding="utf-8"), delimiter=";"))
by = {}
for r in rows:
    by.setdefault(r["entity_id"], []).append(r)
pick = []
for eid, rs in by.items():
    tags = {t for r in rs for t in r["distortions"].split(",")}
    if len(rs) >= 3 and len(tags & {"swap", "latin", "surname_change", "initial", "typo"}) >= 2:
        pick.append(eid)
    if len(pick) == 4:
        break
sample = [["ID", "Клиент", "Фамилия", "Имя", "Отчество", "Дата рожд.", "Телефон", "Искажения"]]
for eid in pick:
    for r in sorted(by[eid], key=lambda r: r["distortions"] != "original"):
        sample.append([r["ID"], r["entity_id"], r["Фамилия"], r["Имя"], r["Отчество"],
                       r["ДатаРождения"], r["Телефон"], r["distortions"].replace(",", ", ")])
for b in blocks:
    if b["t"] == "SAMPLE":
        b.update(t="table", cap="Таблица В.1 – Фрагмент тестовой выборки",
                 widths=[6, 7, 14, 11, 15, 12, 15, 20], rows=sample, small=True)

bib = [BIB[k] for k in order]
unused = set(BIB) - set(order)
foreign = sum(1 for b in bib if re.match(r"[A-Z]", b) and "URL" not in b)
print("источников:", len(bib), "иностранных печатных:", foreign, "не использованы:", unused)
json.dump(dict(blocks=blocks, bib=bib), open("report.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=0)
