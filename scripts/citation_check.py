"""Check citation metadata and the README citation section."""
from pathlib import Path
import re
import sys
import tomllib

import yaml

CONCEPT_DOI = "10.5281/zenodo.25849002"
VERSION_DOI = "10.5281/zenodo.25849003"
ORCID = "https://orcid.org/0009-0006-7068-3718"
REPO = "https://github.com/BenFrohman/chief-of-staff-oncall"


def main() -> int:
    errors = []

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(message)

    text = Path("CITATION.cff").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        print("CITATION.cff must contain a mapping.", file=sys.stderr)
        return 1
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    license_text = Path("LICENSE").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")

    require(data.get("cff-version") == "1.2.0", "Expected CFF version 1.2.0.")
    authors = data.get("authors")
    valid_author = isinstance(authors, list) and len(authors) == 1 and isinstance(authors[0], dict)
    require(valid_author, "Expected one author, Benjamin Frohman.")
    if valid_author:
        author = authors[0]
        require(author.get("given-names") == "Benjamin" and author.get("family-names") == "Frohman",
                "Author must be Benjamin Frohman.")
        require(author.get("orcid") == ORCID, "Author ORCID does not match.")
    require(data.get("license") == "MIT", "CITATION.cff license must be MIT.")
    require(license_text.startswith("MIT License") and "Copyright (c) 2026 Benjamin Frohman" in license_text,
            "LICENSE must contain the MIT license and original copyright notice.")
    require(project.get("license", {}).get("text") == "MIT", "Package license must be MIT.")
    require(str(data.get("version")) == str(project.get("version")), "Citation and package versions differ.")
    require(data.get("repository-code") == REPO, "Citation repository URL does not match.")
    require(data.get("title") == project.get("name"), "Citation title and package name differ.")

    match = re.search(r"^## Citing[ \t]*\n(.*?)(?=^## |\Z)", readme, re.M | re.S)
    require(match is not None, "README must contain a '## Citing' section.")
    section = match.group(1) if match else ""
    require("CITATION.cff" in section, "README Citing section must link to CITATION.cff.")
    require("Benjamin Frohman" in section or "Frohman, Benjamin" in section,
            "README Citing section must name Benjamin Frohman.")
    require("@software" in section and "license = {MIT}" in section,
            "README Citing section must include the MIT BibTeX entry.")

    doi_pattern = r"10\.\d{4,9}/[-._;/:A-Z0-9]+"
    all_dois = {d.lower() for d in re.findall(doi_pattern, text + "\n" + section, re.I)}
    require(data.get("doi") == CONCEPT_DOI, "CITATION.cff doi must be the Zenodo concept DOI.")
    identifiers = data.get("identifiers")
    require(isinstance(identifiers, list) and len(identifiers) == 2,
            "CITATION.cff must list the concept and version DOI identifiers.")
    found = set()
    if isinstance(identifiers, list):
        for item in identifiers:
            if isinstance(item, dict):
                require(item.get("type") == "doi", "Citation identifier must have type doi.")
                description = item.get("description")
                require(isinstance(description, str) and bool(description.strip()),
                        "Each citation identifier must have a description.")
                found.add(str(item.get("value")))
    require(found == {CONCEPT_DOI, VERSION_DOI}, "Citation identifiers must contain both published Zenodo DOIs.")

    require(f"https://doi.org/{CONCEPT_DOI}" in section, "README Citing section must link to the concept DOI.")
    require(f"https://doi.org/{VERSION_DOI}" in section, "README Citing section must link to the v0.1.0 archive DOI.")
    require(bool(re.search(r"\bdoi\s*=\s*\{" + re.escape(CONCEPT_DOI) + r"\}", section)),
            "README BibTeX entry must include the concept DOI.")
    badge = (
        f"[![DOI](https://zenodo.org/badge/DOI/{CONCEPT_DOI}.svg)]"
        f"(https://doi.org/{CONCEPT_DOI})"
    )
    require(badge in readme, "README must include the Zenodo concept DOI badge.")
    require("DOI: to be added" not in text and "DOI: to be added" not in section,
            "Citation text still contains a DOI placeholder.")
    require(all_dois == {CONCEPT_DOI, VERSION_DOI}, "Citation text must contain exactly the two published Zenodo DOIs.")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("Citation metadata and README citation section are valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
