
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.json"


def get_mysql_config(role):

    if role not in ("reader", "writer"):

        raise ValueError("Unknown MySQL connection role.")

    if not CONFIG_FILE.is_file():

        raise RuntimeError(
            "Create config.json from config.example.json "
            "before connecting to MySQL."
        )

    config = json.loads(
        CONFIG_FILE.read_text(encoding="utf-8-sig")
    )

    mysql = config["mysql"]

    return {
        "host": mysql["host"],
        "port": int(mysql["port"]),
        "database": mysql["database"],
        "user": mysql[role + "_user"]
    }
