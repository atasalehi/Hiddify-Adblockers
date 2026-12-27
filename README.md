# Hiddify Adblockers

Automated upstream-to-rule-set pipeline for Hiddify / sing-box.

## HaGeZi

Six active upstream HaGeZi lists are merged into exactly two generated outputs:

- `rules/hagezi.txt` — merged AdGuard-compatible TXT source.
- `rules/hagezi.srs` — binary sing-box rule-set compiled by the official sing-box CLI.

The source URLs and their order are defined in `config/sources/hagezi.yaml`. Generated files must not be edited manually.

GitHub Actions checks upstream sources every two hours. When upstream content changes, it rebuilds and validates both outputs, then commits the new artifacts to `main`. A manual run is also available through **Actions → Sync HaGeZi → Run workflow**.

## GoodbyeAds

The upstream GoodbyeAds hosts list is normalized into sing-box source-format JSON and compiled directly to one binary output:

- `rules/goodbyeads.srs` — binary sing-box rule-set containing the blocking domains.

No generated TXT file is published for GoodbyeAds. The source URL is defined in `config/sources/goodbyeads.yaml`; the parser filters hosts-file blocking mappings, removes local/reserved entries, validates and deduplicates domains, then compiles them with the official sing-box CLI.

GitHub Actions checks the upstream every two hours and rebuilds the SRS when the source or build pipeline changes. A manual run is available through **Actions → Sync GoodbyeAds → Run workflow**.

## OISD Big

The official OISD Big AdGuard list is passed through sing-box's official AdGuard converter to produce one binary output:

- `rules/oisd-big.srs` — binary sing-box rule-set.

No TXT output is published for OISD. The upstream URL is `https://big.oisd.nl`; the official converter handles the AdGuard filter syntax it supports. GitHub Actions checks the upstream every two hours and also supports manual runs through **Actions → Sync OISD Big → Run workflow**.

## EasyList

The official EasyList Adblock Plus subscription is preserved in TXT, while its safe host-wide blocking subset is compiled into one binary output:

- `rules/easylist.txt` — original EasyList filter content, with known mobile push-delivery endpoints excluded.
- `rules/easylist.srs` — binary sing-box Rule Set containing exact host-wide blocking rules.

The TXT retains the source's native filter syntax, including rules that cannot be represented by DNS. Because EasyList is a general browser ABP subscription rather than an AdGuard DNS Filter, SRS conversion is deliberately conservative: only exact host-wide `||domain^` blocking rules are converted. Exceptions, resource-specific options, URL/path patterns, and cosmetic filters remain in TXT. GitHub Actions checks upstream every two hours and supports manual runs through **Actions → Sync EasyList → Run workflow**.

## ShadowWhisperer BlockLists

The upstream [ShadowWhisperer/BlockLists](https://github.com/ShadowWhisperer/BlockLists) RAW domain lists are merged into one binary output:

- `rules/shadowwhisperer.srs` — binary sing-box rule-set.
- `rules/shadowwhisperer.txt` — source-attributed TXT collection containing the upstream entries from both configured categories.

The integration includes exactly two RAW categories: `Ads` and `Tracking`. The TXT keeps upstream source entries (including invalid/non-DNS entries and duplicates) with category/source headers, excluding mobile push endpoints and parent-domain rules that could block those endpoints. The SRS contains the validated, deduplicated DNS-domain subset compiled as `domain_suffix` rules with the official sing-box CLI. GitHub Actions checks the upstream every two hours and supports manual runs through **Actions → Sync ShadowWhisperer → Run workflow**.

## AdGuard

Four configured AdGuard upstream lists are merged into two generated outputs:

- `rules/adguard.txt` — combined AdGuard-compatible source rules.
- `rules/adguard.srs` — binary sing-box Rule Set produced by the official AdGuard converter.

The configured sources are AdGuard DNS Filter, first-party tracking servers, first-party ad servers, and ad servers. The TXT preserves all lines from all four configured upstream sources, including embedded sections and duplicate rule lines; no upstream section is silently removed. The SRS uses sing-box's official AdGuard converter and can therefore represent more than the builder's former exact-domain extraction. It still does not implement every browser filtering feature. GitHub Actions checks upstream sources every two hours and supports manual runs through **Actions → Sync AdGuard → Run workflow**.

## uBlock Origin uAssets

The builder checks out the configured uBlock Origin uAssets repository and recursively includes every `.txt` file under `filters/`:

- `rules/ublockorigin.txt` — merged filter content from all discovered recursive TXT files, preserving source lines and duplicates.
- `rules/ublockorigin.srs` — binary sing-box rule-set containing only supported DNS domain rules.

Cosmetic, procedural, scriptlet, exception, resource-specific, and other non-DNS rules remain in TXT and are not misrepresented as DNS rules in SRS. If a future upstream revision contains no DNS-convertible rules, the build fails closed and does not publish a new TXT beside a stale SRS. GitHub Actions checks upstream every two hours and supports manual runs through **Actions → Sync uBlock Origin uAssets → Run workflow**.

## Validation

The workflows reject failed downloads, HTML/error responses, and missing or empty staged outputs. The YAML source configuration is parsed with pinned PyYAML rather than a line-oriented parser. Build workflows pin the Go toolchain, sing-box CLI version and GitHub Actions to immutable action commit SHAs. They do not impose minimum byte-size or rule-count thresholds: a small source with valid rules is accepted. TXT builders retain upstream source lines, including unsupported/non-DNS entries, blank lines and source whitespace; notification-protection exclusions are applied by Mobile Adblock, EasyList and ShadowWhisperer. No other source sections or rule categories are silently removed. Duplicate active rules are retained in AdGuard and uBlock Origin TXT outputs rather than silently discarded. A source with no DNS-convertible rules can still contribute to TXT; builders that require an SRS-only result fail safely rather than publishing an empty replacement. HaGeZi uses the official `sing-box rule-set convert --type adguard` converter. AdGuard, HaGeZi and OISD Big use the official `sing-box rule-set convert --type adguard` path. EasyList, GoodbyeAds, Mobile Adblock, ShadowWhisperer and uBlock Origin are normalized to sing-box rule-set JSON and compiled with `sing-box rule-set compile`. The official AdGuard converter supports a documented subset of AdGuard DNS Filter syntax; it is not a complete browser filtering engine.

## Upstream attribution

All source lists remain attributed to their respective upstream projects. Their source URLs are documented in [`docs/SOURCE_ATTRIBUTION.md`](docs/SOURCE_ATTRIBUTION.md).

- HaGeZi: https://github.com/hagezi/dns-blocklists
- GoodbyeAds: https://github.com/jerryn70/GoodbyeAds
- ShadowWhisperer BlockLists: https://github.com/ShadowWhisperer/BlockLists

## Mobile Adblock

Twenty-seven mobile-focused upstream blocklist sources are merged into two generated outputs:

- `rules/mobile-adblock.txt` — source-attributed collection retaining native hosts, plain-domain and ABP filter syntax while excluding explicit rules that block known mobile push services.
- `rules/mobile-adblock.srs` — binary sing-box Rule Set containing the DNS-convertible domains.

Sources include AdAway, SanderGit, both iOSAdblockList hosts/domain lists, AdGuard Mobile Ads, the YouTube Pi-hole list, four Spotify-focused lists, Perflyst Android Tracking, EasyList, ABP exceptionrules and ABP anti-circumvention filters, three AdAvoid filters, four Runaque mobile lists, three r-a-y mobile lists, justvanbloom appads, X-O-R-R-O Mobile Ads, and AWAvenue Ads Rule. The Acceptable Ads allowlist is intentionally excluded. The canonical ABP `exceptionrules.txt` subscription is included as the 27th source and retained in native syntax in TXT; its `@@` exception rules are not converted into SRS blocking domains. The same upstream subscription is also published as the standalone `rules/mobile-abp-auxiliary.txt` output. The former CaptainHook Spotify source is intentionally excluded because it is an allowlist of domains that must remain reachable, not a blocklist. The source URLs are maintained in `config/sources/mobile-adblock.yaml`; the current blocklist source count is 27. A durable `rules/manifests/mobile-adblock.json` records source hashes, line counts, per-source DNS-domain counts and overlap metrics. The same manifest approach is used for the other collections.

The TXT preserves native URL/path, regex, wildcard, cosmetic and option-dependent rules, except explicit blocking rules for known mobile push endpoints and parent domains that would cover them. ABP `@@` exceptions are preserved. The SRS parser accepts hosts-file mappings, plain domains and supported exact host-wide ABP rules, while excluding those push-service domains and parent suffixes from blocking. A source with no DNS-convertible rules is still retained in TXT; if the source collection has no DNS rules, the previous SRS is left untouched rather than replaced with an empty file. Mobile Adblock refreshes automatically after a successful EasyList → Mobile ABP Auxiliary sequence. To refresh this collection manually, start **Actions → Sync EasyList → Run workflow**; the dependent workflows reuse the exact archived EasyList and ABP source snapshots rather than independently downloading those shared URLs.


## Mobile ABP Auxiliary

The same upstream EasyList `exceptionrules.txt` subscription is included in `rules/mobile-adblock.txt` as native ABP input and is also kept as a standalone auxiliary output:

- `rules/mobile-abp-auxiliary.txt` — source-attributed native ABP filter subscription.
- The upstream contains network exceptions and can also contain network/cosmetic filter entries; it is **not a pure allowlist**.
- No SRS is generated. The original ABP syntax is preserved and must not be merged into DNS blocklists.

The source is defined in `config/sources/mobile-abp-auxiliary.yaml`. It refreshes automatically after a successful EasyList run, using the exact EasyList snapshot from that run; Mobile Adblock then reuses both shared snapshots. Start **Actions → Sync EasyList → Run workflow** to refresh the complete sequence manually.
## انتشار امن و آزمون سازگاری SRS

برای هم‌ترازی نسخه‌های مشترک، ابتدا Sync EasyList اجرا می‌شود؛ سپس Mobile ABP Auxiliary و Mobile Adblock به‌ترتیب artifact منبع دقیق مرحلهٔ قبل را دریافت و همان بایت‌ها را مصرف می‌کنند. این دو Workflow فقط دسترسی `actions: read` برای دریافت artifact و `contents: write` موجود برای commit خروجی دارند. پس از پایان موفق هر یک از Workflowهای همگام‌سازی منبع، دو اعتبارسنجی به‌صورت خودکار از رویداد `workflow_run` اجرا می‌شوند: آزمون‌های واحد و یکپارچگی Manifestها، و ماتریس سازگاری هر هشت SRS. این رویداد مستقل از محدودیت اجرای مجدد Workflowها توسط commitهای ساخته‌شده با `GITHUB_TOKEN` است. در این مسیر، هر دو Workflow شاخهٔ جاری `main` را پس از پایان Sync بررسی می‌کنند؛ اگر خود Sync ناموفق باشد، اعتبارسنجی پس‌ازانتشار اجرا نمی‌شود.

- انتشار چند خروجی با journal پایدار و نسخه‌های پشتیبان در همان پوشه انجام می‌شود. اگر پردازش وسط جایگزینی قطع شود، اجرای بعدی پیش از انتشار جدید، خروجی‌های نسل قبلی را بازیابی می‌کند. این روش **بازیابی‌پذیری پس از crash** را فراهم می‌کند؛ جایگزینی چند نام فایل مستقل در فایل‌سیستم، از نظر مشاهده هم‌زمان، یک عملیات اتمیک گروهی نیست.
- Workflow جداگانهٔ `Validate SRS compatibility` هر هشت فایل SRS را با بارگذاری واقعی در sing-box نسخه‌های 1.10.0 تا 1.14.11 و دو build دقیق از fork رسمی Hiddify (Core v6.2.1 و commit فعلی Core main) آزمایش می‌کند. این Workflow با تغییر خروجی‌های SRS، اسکریپت‌های سازنده یا تنظیمات منابع نیز اجرا می‌شود.
- فایل‌های ساخته‌شده با مبدل AdGuard با `sing-box check` بارگذاری می‌شوند؛ برای این فایل‌ها decompile اجباری نیست، چون sing-box نمی‌تواند AdGuardDomain را به JSON برگرداند.
- فایل‌های Rule Set معمولی علاوه بر بارگذاری، decompile و از نظر وجود قواعد بررسی می‌شوند.
- قبولی Build یا آزمون decompile، اثبات‌کنندهٔ رفتار مسدودسازی در تمام نسخه‌ها و سیستم‌عامل‌های Hiddify نیست. برای تأیید رفتاری کامل، باید نسخهٔ دقیق Hiddify/Core روی دستگاه واقعی اجرا و درخواست‌های DNS و نتیجهٔ مسدودسازی آزموده شوند.

## Published index and releases

- `rules/index.json` lists every generated TXT/SRS artifact, format, source configuration and source count.
- `rules/manifests/*.json` contains per-build upstream hashes, exact output hashes, converter version, and available quality/overlap metrics.
- Pushing a `v*` tag creates a GitHub Release containing all published TXT/SRS files, the output index and source manifests.

Generated artifacts and manifests are committed to `main`; do not edit them manually.
