"""Restore the pinned Spider 1.0 databases from a user-supplied ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, BadZipFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads(Path(__file__).with_name("spider_files.json").read_text())
    pending = {}
    with ZipFile(args.archive) as archive:
        for name, spec in manifest.items():
            suffix = ("database", name, name + ".sqlite")
            matches = [f for f in archive.infolist()
                       if Path(f.filename).parts[-3:] == suffix
                       and "__MACOSX" not in Path(f.filename).parts]
            if len(matches) != 1 or matches[0].file_size != spec["size"]:
                raise ValueError(f"{name}: expected one matching Spider 1.0 database")
            data = archive.read(matches[0])
            if hashlib.sha256(data).hexdigest() != spec["sha256"]:
                raise ValueError(f"{name}: unexpected database hash")
            for rel in spec["paths"]:
                dest = root / rel
                if not dest.resolve().is_relative_to(root) or dest.name != name + ".db":
                    raise ValueError(f"Invalid destination for {name}")
                if dest.exists():
                    if dest.read_bytes() != data:
                        raise ValueError(f"Refusing to overwrite changed file: {rel}")
                else:
                    pending[dest] = data
    for dest, data in pending.items():
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as f:
            f.write(data)
    print(f"Verified {len(manifest)} Spider databases. Created {len(pending)} files.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, BadZipFile) as error:
        raise SystemExit(f"Spider restore failed: {error}")
