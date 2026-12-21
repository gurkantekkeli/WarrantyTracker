
from pathlib import Path
import sqlite3
from local_database import initialize_database

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB = DATA / "warranty.db"


def main():

    if DB.exists():
        raise RuntimeError(
            "Database already exists. No overwrite."
        )

    DATA.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(DB))

    try:

        connection.executescript(
            (ROOT / "schema.sql").read_text(
                encoding="utf-8"
            )
        )

        connection.commit()

    finally:

        connection.close()

    initialize_database()

    print("Empty database created.")


if __name__ == "__main__":
    main()
