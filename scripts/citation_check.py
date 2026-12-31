"""Check citation metadata and the README citation section."""
from pathlib import Path
import re
import sys
import tomllib

import yaml

PLACEHOLDER = "DOI: to be added after the Zenodo deposit"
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

    doi_pattern = r"10\.\d{4,9}/[-._;()/:A-Z0-9]+"
    all_dois = {d.lower() for d in re.findall(doi_pattern, text + "\n" + section, re.I)}
    doi = data.get("doi")
    if doi:
        require(bool(re.fullmatch(r"10\.5281/zenodo\.\d+", str(doi))), "Citation DOI must be a Zenodo DOI.")
        require(f"https://doi.org/{doi}" in section, "README Citing section must link to the citation DOI.")
        require(PLACEHOLDER not in text and PLACEHOLDER not in section,
                "Remove the DOI placeholder once a DOI is recorded.")
    else:
        require(PLACEHOLDER in text, "CITATION.cff must contain the DOI placeholder.")
        require("Zenodo " + PLACEHOLDER in section, "README Citing section must contain the Zenodo DOI placeholder.")
    allowed = {str(doi).lower()} if doi else set()
    require(all_dois <= allowed, "Citation text contains an unexpected DOI.")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("Citation metadata and README citation section are valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
