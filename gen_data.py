"""Генератор синтетической клиентской БД с размеченными дубликатами.

Каждая запись содержит поля ID, Фамилия, Имя, Отчество, ДатаРождения, Телефон,
Email, а также служебные поля entity_id (номер клиента, известен только при
оценке качества) и distortions (виды внесённых искажений).

Запуск:  python gen_data.py --clients 1500 --seed 1 --out data/train.csv
"""
import argparse
import csv
import random
from datetime import date, timedelta

SURNAMES = """Иванов Смирнов Кузнецов Попов Васильев Петров Соколов Михайлов Новиков
Фёдоров Морозов Волков Алексеев Лебедев Семёнов Егоров Павлов Козлов Степанов
Николаев Орлов Андреев Макаров Никитин Захаров Зайцев Соловьёв Борисов Яковлев
Григорьев Романов Воробьёв Сергеев Кузьмин Фролов Александров Дмитриев Королёв
Гусев Киселёв Ильин Максимов Поляков Сорокин Виноградов Ковалёв Белов Медведев
Антонов Тарасов Жуков Баранов Филиппов Комаров Давыдов Беляев Герасимов Богданов
Осипов Сидоров Матвеев Титов Марков Миронов Крылов Куликов Карпов Власов Мельников
Денисов Гаврилов Тихонов Казаков Афанасьев Данилов Савельев Тимофеев Фомин Чернов
Абрамов Мартынов Ефимов Галкин Авдеев Ковальский Шевченко Кравец Цой""".split()

MALE = """Александр Алексей Андрей Анатолий Борис Валерий Василий Виктор Владимир
Геннадий Георгий Григорий Дмитрий Евгений Иван Игорь Илья Константин Леонид
Михаил Николай Олег Павел Пётр Сергей Степан Юрий Фёдор Семён Артём Денис Максим
Никита Роман Кирилл Антон""".split()

FEMALE = """Анна Мария Елена Ольга Наталья Татьяна Ирина Светлана Екатерина Юлия
Анастасия Дарья Ксения Галина Людмила Надежда Вера Любовь Алёна Марина Валентина
Нина Евгения Александра Виктория Валерия Полина Софья Алина Кристина Елизавета
Оксана Лариса Тамара Зоя Яна""".split()

# имя отца -> (отчество сына, отчество дочери)
PATRONYMIC = {
    "Александр": ("Александрович", "Александровна"), "Алексей": ("Алексеевич", "Алексеевна"),
    "Андрей": ("Андреевич", "Андреевна"), "Анатолий": ("Анатольевич", "Анатольевна"),
    "Борис": ("Борисович", "Борисовна"), "Валерий": ("Валерьевич", "Валерьевна"),
    "Василий": ("Васильевич", "Васильевна"), "Виктор": ("Викторович", "Викторовна"),
    "Владимир": ("Владимирович", "Владимировна"), "Геннадий": ("Геннадьевич", "Геннадьевна"),
    "Георгий": ("Георгиевич", "Георгиевна"), "Григорий": ("Григорьевич", "Григорьевна"),
    "Дмитрий": ("Дмитриевич", "Дмитриевна"), "Евгений": ("Евгеньевич", "Евгеньевна"),
    "Иван": ("Иванович", "Ивановна"), "Игорь": ("Игоревич", "Игоревна"),
    "Илья": ("Ильич", "Ильинична"), "Константин": ("Константинович", "Константиновна"),
    "Леонид": ("Леонидович", "Леонидовна"), "Михаил": ("Михайлович", "Михайловна"),
    "Николай": ("Николаевич", "Николаевна"), "Олег": ("Олегович", "Олеговна"),
    "Павел": ("Павлович", "Павловна"), "Пётр": ("Петрович", "Петровна"),
    "Сергей": ("Сергеевич", "Сергеевна"), "Степан": ("Степанович", "Степановна"),
    "Юрий": ("Юрьевич", "Юрьевна"), "Фёдор": ("Фёдорович", "Фёдоровна"),
}
FATHERS = list(PATRONYMIC)
PAIRED = {"Александр": "Александра", "Евгений": "Евгения", "Валерий": "Валерия", "Виктор": "Виктория"}

LAT_TWINS = {"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
             "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
             "Р": "P", "С": "C", "Т": "T", "Х": "X"}
KEYBOARD = ["йцукенгшщзхъ", "фывапролджэ", "ячсмитьбю"]
TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o",
                     "p", "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e",
                     "yu", "ya"]))
DOMAINS = ["mail.ru", "yandex.ru", "gmail.com", "bk.ru", "inbox.ru"]

# виды искажений дубликата и их относительные частоты
DISTORTIONS = {"typo": 0.24, "case": 0.08, "latin": 0.10, "yo": 0.05, "spaces": 0.10,
               "swap": 0.09, "initial": 0.11, "dob_typo": 0.09, "surname_change": 0.08}


def female_surname(s):
    if s.endswith(("ов", "ев", "ёв", "ин", "ын")):
        return s + "а"
    if s.endswith("ский"):
        return s[:-2] + "ая"
    return s


def zipf_choice(rng, items, a=0.9):
    w = [1 / (i + 1) ** a for i in range(len(items))]
    return rng.choices(items, weights=w)[0]


def translit(s):
    return "".join(TRANSLIT.get(c, c) for c in s.lower())


class Gen:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.phones = set()

    def phone(self):
        while True:
            p = "9" + "".join(self.rng.choice("0123456789") for _ in range(9))
            if p not in self.phones:
                self.phones.add(p)
                return p

    def dob(self):
        return date(1950, 1, 1) + timedelta(days=self.rng.randrange(365 * 55))

    def email(self, surname):
        return f"{translit(surname)}{self.rng.randint(1, 99)}@{self.rng.choice(DOMAINS)}"

    def person(self, sex=None, surname=None, name=None, father=None, dob=None, phone=None):
        rng = self.rng
        sex = sex or rng.choice("MF")
        base = surname or zipf_choice(rng, SURNAMES)
        father = father or zipf_choice(rng, FATHERS)
        if name is None:
            name = zipf_choice(rng, MALE if sex == "M" else FEMALE)
        p = {"sex": sex, "base": base, "father": father,
             "Фамилия": base if sex == "M" else female_surname(base),
             "Имя": name,
             "Отчество": PATRONYMIC[father][0 if sex == "M" else 1],
             "dob": dob or self.dob(),
             "ph": phone if phone is not None else self.phone()}
        p["em"] = self.email(p["Фамилия"])
        if rng.random() < 0.12:
            p["dob"] = None
        if rng.random() < 0.08 and phone is None:
            p["ph"] = None
        if rng.random() < 0.40:
            p["em"] = None
        return p

    # ---------- искажения ----------
    def typo(self, s):
        rng = self.rng
        if len(s) < 2:
            return s + rng.choice("аеио")
        for _ in range(20):
            i = rng.randrange(1, len(s)) if rng.random() < 0.85 else 0
            kind = rng.choice(["sub", "del", "dup", "trans", "ie", "ao"])
            c = s[i].lower()
            if kind == "sub":
                row = next((r for r in KEYBOARD if c in r), None)
                if not row:
                    continue
                j = row.index(c)
                nb = row[max(0, j - 1)] if rng.random() < 0.5 else row[min(len(row) - 1, j + 1)]
                if nb == c:
                    continue
                t = s[:i] + nb + s[i + 1:]
            elif kind == "del":
                t = s[:i] + s[i + 1:]
            elif kind == "dup":
                t = s[:i] + s[i] + s[i:]
            elif kind == "trans" and i < len(s) - 1:
                t = s[:i] + s[i + 1] + s[i] + s[i + 2:]
            elif kind == "ie" and c in "ие":
                t = s[:i] + ("е" if c == "и" else "и") + s[i + 1:]
            elif kind == "ao" and c in "ао":
                t = s[:i] + ("о" if c == "а" else "а") + s[i + 1:]
            else:
                continue
            if t != s:
                return t
        return s[:-1]

    def distort(self, rec, person, kinds):
        rng = self.rng
        tags = []
        fio = ["Фамилия", "Имя", "Отчество"]
        for k in kinds:
            if k == "typo":
                f = rng.choices(fio, weights=[0.45, 0.35, 0.2])[0]
                if rec[f]:
                    rec[f] = self.typo(rec[f])
            elif k == "case":
                f = rng.choice(fio + ["all"])
                fs = fio if f == "all" else [f]
                op = rng.choice([str.lower, str.upper])
                for x in fs:
                    rec[x] = op(rec[x])
            elif k == "latin":
                f = rng.choice(fio)
                s = list(rec[f])
                pos = [i for i, c in enumerate(s) if c in LAT_TWINS]
                if not pos:
                    continue
                for i in rng.sample(pos, min(len(pos), rng.choice([1, 1, 2]))):
                    s[i] = LAT_TWINS[s[i]]
                rec[f] = "".join(s)
            elif k == "yo":
                fs = [f for f in fio if "ё" in rec[f] or "Ё" in rec[f]]
                if not fs:
                    continue
                for f in fs:
                    rec[f] = rec[f].replace("ё", "е").replace("Ё", "Е")
            elif k == "spaces":
                f = rng.choice(fio)
                s = rec[f]
                if rng.random() < 0.5 or len(s) < 4:
                    rec[f] = " " + s + " "
                else:
                    i = rng.randrange(2, len(s) - 1)
                    rec[f] = s[:i] + " " + s[i:]
            elif k == "swap":
                rec["Фамилия"], rec["Имя"] = rec["Имя"], rec["Фамилия"]
            elif k == "initial":
                if rng.random() < 0.5:
                    rec["Имя"] = rec["Имя"][:1] + "."
                else:
                    rec["Отчество"] = ""
            elif k == "dob_typo":
                if not rec["ДатаРождения"]:
                    continue
                d = rec["ДатаРождения"]
                if rng.random() < 0.3 and int(d[:2]) <= 12:
                    rec["ДатаРождения"] = d[3:5] + "." + d[:2] + d[5:]
                else:
                    idx = rng.choice([0, 1, 3, 4, 8, 9])
                    rec["ДатаРождения"] = d[:idx] + rng.choice(
                        [c for c in "0123456789" if c != d[idx]]) + d[idx + 1:]
            elif k == "surname_change":
                if person["sex"] != "F":
                    continue
                new = female_surname(zipf_choice(rng, [s for s in SURNAMES if s != person["base"]]))
                rec["Фамилия"] = new
            tags.append(k)
        return tags


def fmt_phone(rng, p):
    if not p:
        return ""
    v = rng.randrange(6)
    return [f"+7{p}", f"8{p}", f"7{p}", f"+7 ({p[:3]}) {p[3:6]}-{p[6:8]}-{p[8:]}",
            f"8 {p[:3]} {p[3:6]}-{p[6:8]}-{p[8:]}", f"8-{p[:3]}-{p[3:6]}-{p[6:]}"][v]


def generate(n_clients, seed, dup_share=0.35):
    g = Gen(seed)
    rng = g.rng
    people = []
    while len(people) < n_clients:
        u = rng.random()
        p = g.person()
        people.append(p)
        if u < 0.08:  # брат или сестра: общие фамилия и отчество
            sex = rng.choice("MF")
            name = None
            if p["sex"] == "M" and p["Имя"] in PAIRED and rng.random() < 0.7:
                sex, name = "F", PAIRED[p["Имя"]]
            sib = g.person(sex=sex, surname=p["base"], father=p["father"], name=name,
                           phone=p["ph"] if rng.random() < 0.5 else None)
            people.append(sib)
        elif u < 0.095:  # отец и сын с одинаковыми фамилией и именем
            if p["sex"] == "M" and p["Имя"] in PATRONYMIC:
                son = g.person(sex="M", surname=p["base"], name=p["Имя"], father=p["Имя"],
                               phone=p["ph"] if rng.random() < 0.6 else None)
                people.append(son)
        elif u < 0.11:  # близнецы
            twin = g.person(surname=p["base"], father=p["father"], dob=p["dob"] or g.dob(),
                            phone=p["ph"] if rng.random() < 0.5 else None)
            if twin["Имя"] == p["Имя"]:
                twin["Имя"] = rng.choice(MALE if twin["sex"] == "M" else FEMALE)
            twin["dob"] = p["dob"]
            people.append(twin)
        elif u < 0.14:  # полный тёзка
            t = g.person(sex=p["sex"], surname=p["base"], name=p["Имя"], father=p["father"])
            people.append(t)
    people = people[:n_clients]

    rows = []
    for eid, p in enumerate(people):
        d = p["dob"].strftime("%d.%m.%Y") if p["dob"] else ""
        base = {"Фамилия": p["Фамилия"], "Имя": p["Имя"], "Отчество": p["Отчество"],
                "ДатаРождения": d, "Телефон": fmt_phone(rng, p["ph"]), "Email": p["em"] or "",
                "entity_id": eid, "distortions": "original"}
        rows.append(base)
        if rng.random() >= dup_share:
            continue
        for _ in range(rng.choice([1, 1, 2, 3])):
            rec = dict(base)
            kinds = rng.choices(list(DISTORTIONS), weights=list(DISTORTIONS.values()),
                                k=rng.choice([1, 1, 2, 3]))
            kinds = list(dict.fromkeys(kinds))
            tags = g.distort(rec, p, kinds)
            # независимые изменения уточняющих полей
            if rec["ДатаРождения"] and rng.random() < 0.15:
                rec["ДатаРождения"] = ""
                tags.append("dob_missing")
            r = rng.random()
            if p["ph"] and r < 0.2:
                rec["Телефон"] = fmt_phone(rng, g.phone())
                tags.append("phone_change")
            elif p["ph"] and r < 0.3:
                rec["Телефон"] = ""
            else:
                rec["Телефон"] = fmt_phone(rng, p["ph"])
            if rec["Email"] and rng.random() < 0.3:
                rec["Email"] = ""
            if not tags:
                tags = ["phone_format"] if rec["Телефон"] != base["Телефон"] else ["exact"]
            rec["distortions"] = ",".join(tags)
            rows.append(rec)
    rng.shuffle(rows)
    for i, r in enumerate(rows, 1):
        r["ID"] = i
    return rows


FIELDS = ["ID", "Фамилия", "Имя", "Отчество", "ДатаРождения", "Телефон", "Email",
          "entity_id", "distortions"]


def save(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--clients", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="data/train.csv")
    a = ap.parse_args()
    rows = generate(a.clients, a.seed)
    save(rows, a.out)
    print(f"{len(rows)} записей, {a.clients} клиентов -> {a.out}")
