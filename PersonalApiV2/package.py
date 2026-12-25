"""Create deployable archives from explicit source allowlists, excluding secrets/tools."""
from pathlib import Path
import hashlib
import json
import zipfile

ROOT = Path(__file__).resolve().parent


def main():
    destination = ROOT / "dist"
    destination.mkdir(exist_ok=True)
    plugin_files = sorted((ROOT / "PersonalApiV2").rglob("*.php"))
    node_files = sorted(path for path in (ROOT / "node").rglob("*")
                        if path.is_file() and "__pycache__" not in path.parts
                        and (path.suffix == ".py" or path.name in {"requirements.txt", "config.example.json"}))
    manifest = []
    for name, files in [("PersonalApiV2-plugin.zip", plugin_files), ("PersonalApiV2-node.zip", node_files)]:
        target = destination / name
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                name_in_archive = path.relative_to(ROOT).as_posix()
                if name_in_archive == "node/config.example.json":
                    # Local templates may contain a real Key; never distribute it.
                    template = json.loads(path.read_text(encoding="utf-8-sig"))
                    template["key"] = "YOUR_NEW_API_KEY"
                    archive.writestr(name_in_archive, json.dumps(template, ensure_ascii=False, indent=2) + "\n")
                else:
                    archive.write(path, name_in_archive)
            archive.write(ROOT / "Readme.md", "Readme.md")
            archive.write(ROOT / "docs" / "Development.md", "docs/Development.md")
            archive.write(ROOT / "api_tester.py", "api_tester.py")
            archive.write(ROOT / "gold_api_tester.py", "gold_api_tester.py")
            archive.write(ROOT / "gold_9999_estimator.py", "gold_9999_estimator.py")
        manifest.append(hashlib.sha256(target.read_bytes()).hexdigest() + "  " + name)
        print(name, target.stat().st_size, "bytes")
    (destination / "SHA256SUMS.txt").write_text("\n".join(manifest) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
