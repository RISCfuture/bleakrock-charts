# Publish a pilot edition

A release tag identifies a reviewed chart edition. The Steam build identifies the compatible game scenery. An edition has one ZIP for pilots, three individual PDF downloads and a checksum file covering all four downloads. The ZIP contains the sectional, low enroute sheet, terminal book, pilot guide and two registers.

Every chart sheet and terminal page prints its edition line, for example `REV 1.0.0  EFF 15 DEC 26  BUILD 27120041`. The revision is the release tag without its `v`. The effective date is the date of the GitHub release: the UTC day on which the release workflow publishes it. Both registers repeat the line below their headings. Charts generated without `--edition` and `--effective` print `PREVIEW  NOT FOR RELEASE` and cannot be released.

## Assemble and review the pack

Choose the tag and the UTC date you will publish on. Generate the charts from a local game installation with both, for example `--edition v1.0.0 --effective 2026-12-15` on the `terminal` and `enroute` commands. Use the same values for both commands. Keep the three PDFs and both generated Markdown registers together in the output directory named `charts`. Update the guide for the game build and procedures in this edition. The guide uses paths relative to the root of the pilot ZIP. [Generator instructions](../README.md#generate-the-charts) · [Pilot guide source](../pilot/README.md)

Run these commands from the repository root in a Python 3.11+ environment. The staging command prints the SHA-256 of the ZIP and the date to publish on. The verification command prints the Steam build number. Both require every PDF page to print the edition line for the tag, with the Steam build named in the pilot guide.

```sh
python -m pip install --require-hashes --only-binary=:all: -r tools/requirements-release.txt
python tools/edition.py stage --charts charts --out _editions/v1.0.0 --edition v1.0.0
python tools/edition.py verify _editions/v1.0.0/Bleakrock-Pilot-Chart-Pack.zip --edition v1.0.0
```

Extract the ZIP into a separate folder and open its README. Review each chart and register there. Check the map legends, airway restrictions, airport index links, diagram pages and approach plates. Record any changed coverage or limitations for the release notes. Staging uses a fixed ZIP order, file mode and timestamp, so the same input bytes produce the same digest. A repeat build of the PDFs can change PDF metadata and the resulting digest.

Refresh the map’s facility and plate index from the same survey, procedure register and reviewed PDFs. The index records the effective date that both generator runs printed. The following check binds the map to this release tag, Steam build and all three PDF digests. Commit the generator, definitions, pilot guide and map index for this edition. [Map maintenance](site.md)

```sh
python tools/build_site.py --check-pack _editions/v1.0.0 --edition v1.0.0 --game-build 27120041
```

## Publish the reviewed edition

The examples use Bash, an authenticated GitHub CLI with write access to the repository, and the edition `v1.0.0`. Start from the reviewed commit after the main branch has been pushed and CI passes. Use the corresponding tag and Steam build for later editions. Dispatch the release workflow on the effective date printed on the charts, in UTC. If the date slips, regenerate the charts with the new `--effective` date, then restage, review and register the map index again, because the PDF digests change.

```sh
tag=v1.0.0
edition="_editions/$tag"
zip=Bleakrock-Pilot-Chart-Pack.zip
git tag -a "$tag" -m "Bleakrock pilot charts $tag"
git push origin "refs/tags/$tag"
```

Write release notes in `_editions/$tag-notes.md`. Include the compatible Steam build, changes a pilot should know about and any changes to the chart or procedure coverage. Create a draft with the reviewed ZIP as its first asset. Supply the lowercase SHA-256 printed by the staging command as the sign-off for publication.

```sh
gh release create "$tag" "$edition/$zip" --verify-tag --draft \
  --title "Bleakrock pilot charts $tag" --notes-file "_editions/$tag-notes.md"
digest=$(awk -v name="$zip" '$2 == name {print $1}' "$edition/SHA256SUMS")
gh workflow run release.yml --ref main -f "edition=$tag" -f "sha256=$digest"
gh run list --workflow release.yml --branch main --limit 1
```

Use `gh run watch RUN_ID --exit-status` to follow the run. The workflow must be dispatched from the main branch. It runs the verification tools and their pinned dependencies from that main commit, and reads only the pilot guide and map feature index from the selected edition tag. It checks the uploaded bytes, attached chart types and simulation notices. It checks that every page of all three PDFs and both registers print one edition line with the selected tag and the Steam build named in the tagged guide, and refuses a preview. The effective date on that line must equal the current UTC date, the date GitHub records when it publishes the draft. Otherwise the run fails with the date to regenerate with (`--effective YYYY-MM-DD`). A published edition is checked against its recorded publication date instead. The SHA-256 digests in the tagged feature index also bind the three PDFs to the map. It also checks the tagged guide. It derives the individual PDFs and checksums from the verified ZIP, checks GitHub’s digest for each asset, confirms the tag still identifies the reviewed commit, and publishes the draft. After publication it checks the assets, tag and publication date again. If anything changed while publishing, or publication crossed midnight UTC, it returns the release to draft and fails. The published URL appears in the workflow summary. [Chart releases](https://github.com/RISCfuture/bleakrock-charts/releases)

A failed run leaves a draft available for inspection. Correct a missing or incorrect draft asset and dispatch the workflow again with the same tag and reviewed digest. Existing matching assets are reused. A published edition can be reverified with the same command. Publish content changes under a new edition tag so prior download links and checksums keep their meaning.

## Reproduce the v1.2.0 enroute revision

Use the v1.1.0 terminal PDF, terminal register and VFR sectional from its pilot pack. Generate the IFR sheet, airspace JSON and airway register with the v1.2.0 generator using `enroute --chart ifr --dpi 200`. The bundled published-approach catalog supplies airport colors. For the atlas index, keep the procedure JSON from the v1.1.0 terminal build. A fresh terminal search against the revised network also finds new procedure candidates. The v1.2.0 edition carries forward the reviewed v1.1.0 plates and their entry and crossing altitudes.

The two editions have identical airway centerlines and station assignments. All published leg minima, effective directional crossings and turn obstacle floors were checked against v1.1.0. All 61 previously available directional transfers remain available.

## Verify a download

Download the four chart assets and `SHA256SUMS` together to verify the entire set with `sha256sum -c SHA256SUMS` on Linux or `shasum -a 256 -c SHA256SUMS` on macOS. For just the pilot pack on Windows, run the following in the download directory and compare the hash with the ZIP line in the published checksum file.

```powershell
Get-FileHash .\Bleakrock-Pilot-Chart-Pack.zip -Algorithm SHA256
```
