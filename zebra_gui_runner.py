
import sys

from zebra_engine import read_zebra
from zebra_save_result import save_warranty
from brand_control import get_brand_status, pause_brand


def main():

    if len(sys.argv) != 2:
        raise RuntimeError("Seri numarasi belirtilmedi.")

    serial = sys.argv[1].strip()

    info = get_brand_status("Zebra")

    if info["status"] != "ACTIVE":
        raise RuntimeError("Zebra markasi durdurulmus.")

    try:

        result = read_zebra(serial)

    except PermissionError as error:

        pause_brand(
            "Zebra",
            str(error),
            None
        )

        print(
            "ZEBRA ERISIM ENGELI. MARKA DURDURULDU.",
            flush=True
        )

        raise

    save_warranty(result)


if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print("HATA:", error, flush=True)

        sys.exit(1)
