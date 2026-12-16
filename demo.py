"""Пошаговая демонстрация гибридного алгоритма на нескольких записях.

Запуск:  python demo.py
Работает за несколько секунд, PostgreSQL и сеть не нужны.
"""
import csv

from dedup import (HybridDeduper, normalize, candidate_pairs, sim_vector, score,
                   confirmed, veto, closure_pairs, FIELDS)


def load(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter=";"))


def show(r):
    return f'{r["Фамилия"]} {r["Имя"]} {r["Отчество"]}, {r["ДатаРождения"]}, {r["Телефон"]}, {r["Email"]}'


def fmt(v):
    return "  ".join(f"{name}={'—' if x is None else f'{x:.2f}'}" for name, x in zip(FIELDS, v))


print("=" * 80)
print("ШАГ 0. Обучение: оценка весов полей и порогов по обучающей выборке")
print("=" * 80)
train, test = load("data/train.csv"), load("data/test.csv")
model = HybridDeduper().fit(train)
print(f"{'поле':<14}{'m':>8}{'u':>8}{'w+ (бит)':>11}{'w- (бит)':>11}")
for f, w in zip(FIELDS, model.w):
    print(f"{f:<14}{w['m']:>8.3f}{w['u']:>8.3f}{w['wa']:>11.2f}{w['wd']:>11.2f}")
print(f"\nПороги: верхний t_в = {model.t_up:.2f}, нижний t_н = {model.t_low:.2f}")

# возьмём одного клиента тестовой выборки с несколькими записями и одного «тёзку»
by_ent = {}
for r in test:
    by_ent.setdefault(r["entity_id"], []).append(r)
group = next(v for v in by_ent.values() if len(v) >= 3)
rows = group[:3]
print("\n" + "=" * 80)
print("ШАГ 1. Исходные записи одного клиента (поле distortions – какие искажения внёс генератор)")
print("=" * 80)
for r in rows:
    print(f'ID {r["ID"]:>5}: {show(r)}   [{r["distortions"]}]')

print("\n" + "=" * 80)
print("ШАГ 2. Нормализация: регистр, ё→е, латиница→кириллица, цифры телефона и даты, пол")
print("=" * 80)
recs = normalize(rows)
for x in recs:
    print(f'ID {x["id"]:>5}: ф="{x["f"]}" и="{x["n"]}" о="{x["p"]}" дата={x["dob"]} '
          f'тел={x["ph"]} email={x["em"]} пол={x["g"] or "?"}')

print("\n" + "=" * 80)
print("ШАГ 3. Блокировка на всей тестовой выборке: сколько пар реально сравнивается")
print("=" * 80)
all_recs = normalize(test)
n = len(all_recs)
cand = candidate_pairs(all_recs)
print(f"записей: {n}, всех пар: {n * (n - 1) // 2:,}, пар-кандидатов: {len(cand):,}".replace(",", " "))

print("\n" + "=" * 80)
print("ШАГ 4–6. Для каждой пары: вектор сходства → вес S → правила → решение")
print("=" * 80)
for i in range(len(recs)):
    for j in range(i + 1, len(recs)):
        x, y = recs[i], recs[j]
        v = sim_vector(x, y)
        s = score(v, model.w)
        print(f'\nПара ID {x["id"]} – ID {y["id"]}')
        print("  сходство полей:", fmt(v))
        print(f"  вес пары S = {s:.2f} бит")
        if veto(x, y, v):
            print("  → сработало правило-запрет: не дубликат")
        elif s >= model.t_up and confirmed(v):
            print("  → S ≥ t_в и есть подтверждение (дата, телефон или e-mail): ДУБЛИКАТ автоматически")
        elif s >= model.t_low:
            why = "нет подтверждения" if s >= model.t_up else "t_н ≤ S < t_в"
            print(f"  → {why}: СПОРНАЯ пара, на проверку оператору")
        else:
            print("  → S < t_н: не дубликат")

print("\n" + "=" * 80)
print("ИТОГ на всей тестовой выборке")
print("=" * 80)
res = model.predict(test)
truth = set()
for v in by_ent.values():
    ids = sorted(int(r["ID"]) for r in v)
    truth |= {(a, b) for k, a in enumerate(ids) for b in ids[k + 1:]}
tp = len(res["auto"] & truth)
p, r = tp / len(res["auto"]), tp / len(truth)
print(f"автоматических решений: {len(res['auto'])}, спорных пар: {len(res['review'])}")
print(f"точность {p:.3f}, полнота {r:.3f}, F1 {2 * p * r / (p + r):.3f}")
pairs, groups = closure_pairs(res["auto"])
print(f"групп записей одного клиента: {len(groups)}")
