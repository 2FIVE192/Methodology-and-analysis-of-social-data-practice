"""Генерация исходных данных социальной сети.

Создаёт два файла в каталоге data/:
  * people.csv       — пользователи (id, name, interests);
  * friendships.csv  — пары дружбы (person1_id, person2_id).

Генерация детерминирована (фиксированный seed), поэтому повторный запуск
даёт те же самые файлы. В список дружб намеренно добавлены «грязные» записи:
встречные дубликаты (Б-А для уже существующей А-Б), точные повторы и дружба
с самим собой.

Запуск:
    python generate_data.py [--people 300] [--seed 42]
"""

import argparse
import csv
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

MALE_FIRST_NAMES = [
    "Александр", "Дмитрий", "Максим", "Сергей", "Андрей", "Алексей",
    "Иван", "Михаил", "Никита", "Егор", "Павел", "Артём",
    "Кирилл", "Роман", "Владимир", "Денис", "Илья", "Тимофей",
]
FEMALE_FIRST_NAMES = [
    "Анна", "Мария", "Елена", "Ольга", "Наталья", "Екатерина",
    "Татьяна", "Ирина", "Дарья", "Полина", "Ксения", "Алина",
    "Виктория", "Софья", "Юлия", "Вероника", "Марина", "Светлана",
]
# Мужская форма фамилии; женская получается добавлением «а».
SURNAMES = [
    "Иванов", "Смирнов", "Кузнецов", "Попов", "Васильев", "Петров",
    "Соколов", "Михайлов", "Новиков", "Фёдоров", "Морозов", "Волков",
    "Лебедев", "Козлов", "Егоров", "Павлов", "Семёнов", "Голубев",
    "Виноградов", "Богданов", "Воробьёв", "Орлов", "Никитин", "Захаров",
]
INTERESTS = [
    "музыка", "кино", "спорт", "путешествия", "программирование",
    "фотография", "книги", "кулинария", "настольные игры", "шахматы",
    "живопись", "театр", "йога", "велоспорт", "аниме", "история",
]


def generate_people(rng, count):
    people = []
    used_names = set()
    for person_id in range(1, count + 1):
        # Подбираем уникальное полное имя, чтобы вывод было легче читать.
        while True:
            surname = rng.choice(SURNAMES)
            if rng.random() < 0.5:
                name = f"{rng.choice(MALE_FIRST_NAMES)} {surname}"
            else:
                name = f"{rng.choice(FEMALE_FIRST_NAMES)} {surname}а"
            if name not in used_names:
                used_names.add(name)
                break
        interests = sorted(rng.sample(INTERESTS, rng.randint(2, 4)))
        people.append({"id": person_id, "name": name, "interests": interests})
    return people


def generate_friendships(rng, people, avg_degree):
    ids = [person["id"] for person in people]
    target = len(ids) * avg_degree // 2
    pairs = set()
    while len(pairs) < target:
        a, b = rng.sample(ids, 2)
        pairs.add(tuple(sorted((a, b))))

    rows = [list(pair) for pair in sorted(pairs)]
    rng.shuffle(rows)

    # Намеренно «грязные» записи для проверки загрузчика.
    reversed_dups = [[b, a] for a, b in rng.sample(sorted(pairs), 5)]
    exact_dups = [list(pair) for pair in rng.sample(sorted(pairs), 3)]
    self_loops = [[i, i] for i in rng.sample(ids, 2)]
    rows.extend(reversed_dups + exact_dups + self_loops)
    rng.shuffle(rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--people", type=int, default=300, help="число пользователей")
    parser.add_argument("--avg-degree", type=int, default=8, help="среднее число друзей")
    parser.add_argument("--seed", type=int, default=42, help="seed генератора")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    people = generate_people(rng, args.people)
    friendships = generate_friendships(rng, people, args.avg_degree)

    DATA_DIR.mkdir(exist_ok=True)
    with open(DATA_DIR / "people.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "name", "interests"])
        for person in people:
            writer.writerow([person["id"], person["name"], ";".join(person["interests"])])

    with open(DATA_DIR / "friendships.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["person1_id", "person2_id"])
        writer.writerows(friendships)

    print(f"Пользователей: {len(people)} -> {DATA_DIR / 'people.csv'}")
    print(f"Строк дружбы (включая дубликаты и петли): {len(friendships)} "
          f"-> {DATA_DIR / 'friendships.csv'}")


if __name__ == "__main__":
    main()
