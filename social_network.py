"""Модель небольшой социальной сети в Neo4j.

Команды:
    python social_network.py load                     загрузить данные из data/
    python social_network.py friends 1                друзья пользователя 1
    python social_network.py mutual 1 2               общие друзья пользователей 1 и 2
    python social_network.py fof 1                    пользователи на расстоянии 2
    python social_network.py recommend 1 [--limit 5]  рекомендации новых друзей
    python social_network.py demo [--id 24 --other 192] загрузка + все запросы

Параметры подключения берутся из переменных окружения:
    NEO4J_URI       (по умолчанию bolt://localhost:7687)
    NEO4J_USER      (по умолчанию neo4j)
    NEO4J_PASSWORD  (по умолчанию password)
"""

import argparse
import csv
import os
import sys
from pathlib import Path

from neo4j import GraphDatabase

DATA_DIR = Path(__file__).resolve().parent / "data"



# Чтение и нормализация исходных данных
def read_people(path=DATA_DIR / "people.csv"):
    with open(path, encoding="utf-8", newline="") as f:
        return [
            {
                "id": int(row["id"]),
                "name": row["name"].strip(),
                "interests": [i.strip() for i in row["interests"].split(";") if i.strip()],
            }
            for row in csv.DictReader(f)
        ]


def read_friendships(path=DATA_DIR / "friendships.csv"):
    with open(path, encoding="utf-8", newline="") as f:
        return [(int(row["person1_id"]), int(row["person2_id"])) for row in csv.DictReader(f)]


def normalize_friendships(raw_pairs):
    """Убирает петли и приводит пары к виду (меньший id, больший id).

    Пары А-Б и Б-А превращаются в одну и ту же пару, повторы отбрасываются.
    Возвращает (уникальные пары, число петель, число дубликатов).
    """
    unique = set()
    self_loops = duplicates = 0
    for first, second in raw_pairs:
        if first == second:
            self_loops += 1
            continue
        pair = tuple(sorted((first, second)))
        if pair in unique:
            duplicates += 1
        unique.add(pair)
    return sorted(unique), self_loops, duplicates



# Загрузка в Neo4j
def create_constraints(session):
    session.run("""
        CREATE CONSTRAINT person_id_unique IF NOT EXISTS
        FOR (person:Person)
        REQUIRE person.id IS UNIQUE
    """).consume()


def save_people(session, people):
    # MERGE по id: повторный запуск обновляет свойства, но не создаёт дублей.
    session.run(
        """
        UNWIND $people AS row
        MERGE (person:Person {id: row.id})
        SET person.name = row.name,
            person.interests = row.interests
        """,
        people=people,
    ).consume()


def save_friendships(session, pairs):
    # Пары уже упорядочены (left_id < right_id), поэтому MERGE с направлением
    # всегда ищет одну и ту же связь и встречная не появится.
    record = session.run(
        """
        UNWIND $pairs AS pair
        MATCH (left:Person {id: pair[0]})
        MATCH (right:Person {id: pair[1]})
        MERGE (left)-[:Friend]->(right)
        RETURN count(*) AS saved
        """,
        pairs=[list(pair) for pair in pairs],
    ).single()
    return record["saved"]


def get_counts(session):
    people = session.run(
        "MATCH (person:Person) RETURN count(person) AS total"
    ).single()["total"]
    friendships = session.run(
        "MATCH ()-[friendship:Friend]->() RETURN count(friendship) AS total"
    ).single()["total"]
    return people, friendships


def load_data(driver):
    people = read_people()
    pairs, self_loops, duplicates = normalize_friendships(read_friendships())

    known_ids = {person["id"] for person in people}
    missing = [pair for pair in pairs if not set(pair) <= known_ids]
    if missing:
        raise ValueError(f"Дружба ссылается на несуществующих пользователей: {missing}")

    with driver.session() as session:
        create_constraints(session)
        save_people(session, people)
        saved = save_friendships(session, pairs)
        people_count, friendship_count = get_counts(session)

    print(f"Прочитано пользователей: {len(people)}")
    print(f"Уникальных пар дружбы: {len(pairs)} "
          f"(отброшено петель: {self_loops}, дубликатов/встречных пар: {duplicates})")
    print(f"Обработано связей при загрузке: {saved}")
    print(f"В базе пользователей: {people_count}")
    print(f"В базе связей дружбы: {friendship_count}")
    return people_count, friendship_count


# Запросы
def get_person(session, person_id):
    record = session.run(
        "MATCH (p:Person {id: $person_id}) RETURN p.id AS id, p.name AS name",
        person_id=person_id,
    ).single()
    return dict(record) if record else None


def get_friends(session, person_id):
    result = session.run(
        """
        MATCH (:Person {id: $person_id})-[:Friend]-(friend:Person)
        RETURN DISTINCT friend.id AS id,
               friend.name AS name,
               friend.interests AS interests
        ORDER BY name, id
        """,
        person_id=person_id,
    )
    return [dict(record) for record in result]


def get_mutual_friends(session, first_id, second_id):
    result = session.run(
        """
        MATCH (first:Person {id: $first_id})-[:Friend]-(mutual:Person)
              -[:Friend]-(second:Person {id: $second_id})
        WHERE first <> second
        RETURN DISTINCT mutual.id AS id, mutual.name AS name
        ORDER BY name, id
        """,
        first_id=first_id,
        second_id=second_id,
    )
    return [dict(record) for record in result]


def get_friends_of_friends(session, person_id):
    result = session.run(
        """
        MATCH (person:Person {id: $person_id})-[:Friend]-(:Person)
              -[:Friend]-(candidate:Person)
        WHERE candidate <> person
          AND NOT (person)-[:Friend]-(candidate)
        RETURN DISTINCT candidate.id AS id, candidate.name AS name
        ORDER BY name, id
        """,
        person_id=person_id,
    )
    return [dict(record) for record in result]


def get_recommendations(session, person_id, limit=None):
    query = """
        MATCH (person:Person {id: $person_id})-[:Friend]-(mutual:Person)
              -[:Friend]-(candidate:Person)
        WHERE candidate <> person
          AND NOT (person)-[:Friend]-(candidate)
        WITH candidate, mutual
        ORDER BY mutual.name, mutual.id
        // Собираем уникальных людей, а не имена: тёзки не должны склеиваться.
        WITH candidate, collect(DISTINCT mutual) AS mutuals
        RETURN candidate.id AS id,
               candidate.name AS name,
               size(mutuals) AS mutual_count,
               [m IN mutuals | m.name] AS mutual_names
        ORDER BY mutual_count DESC, name, id
    """
    params = {"person_id": person_id}
    if limit is not None:
        query += "\nLIMIT $limit"
        params["limit"] = limit
    return [dict(record) for record in session.run(query, params)]



# Вывод результатов
def describe(person):
    return f"{person['name']} (id={person['id']})"


def require_person(session, person_id):
    person = get_person(session, person_id)
    if person is None:
        raise SystemExit(f"Пользователь с id={person_id} не найден. Сначала выполните load.")
    return person


def print_people(rows, empty_message="  (нет)"):
    if not rows:
        print(empty_message)
    for row in rows:
        print(f"  {row['id']:>3}  {row['name']}")


def show_friends(session, person_id):
    person = require_person(session, person_id)
    friends = get_friends(session, person_id)
    print(f"\nДрузья пользователя {describe(person)}: {len(friends)}")
    if not friends:
        print("  (нет)")
    for friend in friends:
        print(f"  {friend['id']:>3}  {friend['name']:<25} {', '.join(friend['interests'])}")


def show_mutual(session, first_id, second_id):
    first = require_person(session, first_id)
    second = require_person(session, second_id)
    mutual = get_mutual_friends(session, first_id, second_id)
    print(f"\nОбщие друзья {describe(first)} и {describe(second)}: {len(mutual)}")
    print_people(mutual)


def show_fof(session, person_id):
    person = require_person(session, person_id)
    rows = get_friends_of_friends(session, person_id)
    print(f"\nПользователи на расстоянии двух связей от {describe(person)}: {len(rows)}")
    print_people(rows)


def show_recommendations(session, person_id, limit):
    person = require_person(session, person_id)
    rows = get_recommendations(session, person_id, limit)
    suffix = f" (не более {limit})" if limit is not None else ""
    print(f"\nРекомендации друзей для {describe(person)}{suffix}:")
    if not rows:
        print("  (нет)")
    for row in rows:
        print(f"  {row['id']:>3}  {row['name']:<25} общих друзей: {row['mutual_count']}"
              f"  — через: {', '.join(row['mutual_names'])}")


# Точка входа
def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("значение должно быть целым числом не меньше 1")
    return number


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("load", help="загрузить пользователей и дружбу в Neo4j")

    p = sub.add_parser("friends", help="список друзей пользователя")
    p.add_argument("person_id", type=int)

    p = sub.add_parser("mutual", help="общие друзья двух пользователей")
    p.add_argument("first_id", type=int)
    p.add_argument("second_id", type=int)

    p = sub.add_parser("fof", help="пользователи на расстоянии двух связей")
    p.add_argument("person_id", type=int)

    p = sub.add_parser("recommend", help="рекомендации новых друзей")
    p.add_argument("person_id", type=int)
    p.add_argument("--limit", type=positive_int, default=None, help="максимум рекомендаций")

    p = sub.add_parser("demo", help="загрузка (дважды) и все запросы")
    p.add_argument("--id", type=int, default=24, help="исходный пользователь")
    p.add_argument("--other", type=int, default=192, help="второй пользователь для общих друзей")
    p.add_argument("--limit", type=positive_int, default=5, help="максимум рекомендаций")
    return parser


def run_demo(driver, args):
    print("=== Загрузка №1 ===")
    first_counts = load_data(driver)
    print("\n=== Загрузка №2 (проверка идемпотентности) ===")
    second_counts = load_data(driver)
    status = "не изменились" if first_counts == second_counts else "ИЗМЕНИЛИСЬ!"
    print(f"Количества после повторной загрузки {status}: {first_counts} -> {second_counts}")

    with driver.session() as session:
        show_friends(session, args.id)
        show_mutual(session, args.id, args.other)
        show_fof(session, args.id)
        show_recommendations(session, args.id, args.limit)


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("Требуется Python 3.10 или новее")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    args = build_parser().parse_args()

    driver = GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.environ.get("NEO4J_USER", "neo4j"),
              os.environ.get("NEO4J_PASSWORD", "password")),
    )
    try:
        driver.verify_connectivity()
        print("Подключение к Neo4j установлено")

        if args.command == "load":
            load_data(driver)
        elif args.command == "demo":
            run_demo(driver, args)
        else:
            with driver.session() as session:
                if args.command == "friends":
                    show_friends(session, args.person_id)
                elif args.command == "mutual":
                    show_mutual(session, args.first_id, args.second_id)
                elif args.command == "fof":
                    show_fof(session, args.person_id)
                elif args.command == "recommend":
                    show_recommendations(session, args.person_id, args.limit)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
