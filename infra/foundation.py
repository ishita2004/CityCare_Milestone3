"""Deploys infra/bicep/foundation.bicep. The database password goes through a temporary file, never the command line.

    python infra/foundation.py [--with-models]     (--with-models only on the first run)
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).parent
AZ = shutil.which("az")


def az(*a: str) -> str:
    r = subprocess.run([AZ, *a], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-3000:])
    return r.stdout


def main() -> None:
    rg = os.environ.get("RESOURCE_GROUP", "Azure")
    values = {"suffix": (HERE / ".suffix").read_text().strip(), "pgPassword": (HERE / ".secrets-pg").read_text().strip(),
              "deployerObjectId": az("ad", "signed-in-user", "show", "--query", "id", "-o", "tsv").strip(),
              "location": "eastus2", "computeLocation": "centralus", "embedSku": "Standard",
              "existingSearchName": os.environ.get("EXISTING_SEARCH", ""), "deployModels": "--with-models" in sys.argv}
    fd, name = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
                       "contentVersion": "1.0.0.0", "parameters": {k: {"value": v} for k, v in values.items()}}, f)
        out = az("deployment", "group", "create", "-g", rg, "-n", "shp-foundation", "-f", str(HERE / "bicep/foundation.bicep"),
                 "-p", "@" + name, "--query", "properties.outputs", "-o", "json")
    finally:
        os.unlink(name)
    (HERE / "outputs.json").write_text(out)
    print("foundation deployed:", ", ".join(json.loads(out)))


if __name__ == "__main__":
    main()
