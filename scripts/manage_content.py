"""Run with python -m scripts.manage_content validate|import|export [directory]."""

import argparse
import json
from pathlib import Path

from PIL import Image
from pymongo.errors import PyMongoError

from config import ROOT, Settings
from games.cultural_game.visuals import media_path
from database import connect, prepare
from games.cultural_game.questions import FILES, load, seed
from games.cultural_game.variants import load_variants


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["import", "export", "validate"])
    p.add_argument("directory", type=Path, nargs="?")
    args = p.parse_args()
    path = args.directory or ROOT / "data"
    if args.action != "export":
        data = load(path)
        data["cultural_variants"] = load_variants(data["cultural_questions"], path)
        for q in data["cultural_questions"]:
            if m := q.get("media"):
                with Image.open(media_path(m)) as img:
                    img.verify()
        print(" · ".join(f"{name}: {len(rows)}" for name, rows in data.items()))
        if args.action == "validate":
            return
    if args.action == "export" and not args.directory:
        p.error("Çıxış qovluğunu göstərin")
    db = connect(Settings.read(bot=False))
    try:
        prepare(db)
        if args.action == "import":
            seed(db, path, replace=True)
        else:
            path.mkdir(parents=True, exist_ok=True)
            (path / "variants").mkdir(exist_ok=True)
            for name, filename in (FILES | {"cultural_variants": "variants/questions.json"}).items():
                rows = list(db[name].find().sort("_id"))
                (path / filename).write_text(
                    json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
    finally:
        db.client.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, PyMongoError) as exc:
        raise SystemExit(f"Məlumat xətası: {type(exc).__name__}") from None
