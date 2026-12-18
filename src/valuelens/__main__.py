from contextlib import closing
from sys import argv

from .ledger import connect, seed

if __name__ == "__main__":
    with closing(connect(argv[1] if len(argv) > 1 else "valuelens.sqlite3")) as db:
        v = seed(db)
        print(f"Alphabet V{v['version']} {v['estimate_num']}/{v['estimate_den']} "
              f"({v['evidence_count']} evidence records)")
