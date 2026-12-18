# Hiddify Adblockers

Automated upstream-to-rule-set pipeline for Hiddify / sing-box.

## HaGeZi

Nine upstream HaGeZi lists are merged into exactly two generated outputs:

- `rules/hagezi.txt` — merged AdGuard-compatible TXT source.
- `rules/hagezi.srs` — binary sing-box rule-set compiled by the official sing-box CLI.

The source URLs and their order are defined in `config/sources/hagezi.yaml`. Generated files must not be edited manually.

GitHub Actions checks upstream sources every two hours. When upstream content changes, it rebuilds and validates both outputs, then commits the new artifacts to `main`. A manual run is also available through **Actions → Sync HaGeZi → Run workflow**.

## Validation

The workflow rejects failed downloads, HTML/error responses, empty sources, and suspiciously small combined input. It uses the official `sing-box rule-set convert --type adguard` command and decompiles the resulting SRS as a structural smoke test.

## Upstream attribution

All source lists remain attributed to HaGeZi. See the upstream project and license:

- https://github.com/hagezi/dns-blocklists
- https://github.com/hagezi/dns-blocklists/blob/main/LICENSE
