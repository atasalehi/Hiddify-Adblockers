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

The official OISD Big AdGuard list is parsed for domain-level blocking rules and compiled directly into one binary output:

- `rules/oisd-big.srs` — binary sing-box rule-set.

No TXT output is published for OISD. The upstream URL is `https://big.oisd.nl`; the parser keeps supported domain rules, validates and deduplicates domains, then compiles them with the official sing-box CLI. GitHub Actions checks the upstream every two hours and also supports manual runs through **Actions → Sync OISD Big → Run workflow**.

## EasyList

The official EasyList Adblock Plus subscription is reduced to plain host-wide network blocking rules and compiled directly into one binary output:

- `rules/easylist.txt` — sorted, deduplicated plain-text domain list used to build the SRS.
- `rules/easylist.srs` — binary sing-box rule-set.

Both TXT and SRS outputs are published. The TXT contains the sorted, deduplicated host-wide domains retained by the parser. Because EasyList uses the full Adblock Plus syntax, only exact host-wide rules of the form `||domain^` are converted to domain-suffix rules. Exceptions, resource-specific options, URL/path patterns, and cosmetic filters are excluded to avoid silently changing their semantics. GitHub Actions checks upstream every two hours and supports manual runs through **Actions → Sync EasyList → Run workflow**.

## ShadowWhisperer BlockLists

The upstream [ShadowWhisperer/BlockLists](https://github.com/ShadowWhisperer/BlockLists) RAW domain lists are merged into one binary output:

- `rules/shadowwhisperer.srs` — binary sing-box rule-set.
- `rules/shadowwhisperer.txt` — sorted, deduplicated plain-text domain list used to build the SRS.

The integration includes exactly two RAW categories: `Ads` and `Tracking`. The upstream RAW format is one domain per line; the builder validates and deduplicates domains, then compiles them as `domain_suffix` rules with the official sing-box CLI. Both the sorted, deduplicated TXT list and the compiled SRS rule-set are published. GitHub Actions checks the upstream every two hours and supports manual runs through **Actions → Sync ShadowWhisperer → Run workflow**.

## AdGuard

Four configured AdGuard upstream lists are merged into two generated outputs:

- `rules/adguard.txt` — combined AdGuard-compatible source rules.
- `rules/adguard.srs` — binary sing-box rule-set compiled from supported domain rules.

The configured sources are AdGuard DNS Filter, first-party tracking servers, first-party ad servers, and ad servers. The standalone AdBlockID source and its embedded section are excluded. The TXT preserves supported upstream filter content; the SRS includes only validated domain rules that can be represented safely as DNS suffix matches. GitHub Actions checks upstream sources every two hours and supports manual runs through **Actions → Sync AdGuard → Run workflow**.

## uBlock Origin uAssets

The builder checks out the configured uBlock Origin uAssets repository and recursively includes every `.txt` file under `filters/`:

- `rules/ublockorigin.txt` — merged filter content from all discovered recursive TXT files, with duplicate active rules removed.
- `rules/ublockorigin.srs` — binary sing-box rule-set containing only supported DNS domain rules.

Cosmetic, procedural, scriptlet, exception, resource-specific, and other non-DNS rules remain in TXT and are not misrepresented as DNS rules in SRS. GitHub Actions checks upstream every two hours and supports manual runs through **Actions → Sync uBlock Origin uAssets → Run workflow**.

## Validation

The workflows reject failed downloads, HTML/error responses, empty or suspiciously small inputs, and missing or suspiciously small SRS outputs. HaGeZi uses the official `sing-box rule-set convert --type adguard` converter. AdGuard, EasyList, GoodbyeAds, OISD Big, Mobile Adblock, ShadowWhisperer, and uBlock Origin are converted into sing-box rule-set source format and compiled with `sing-box rule-set compile`; HaGeZi uses the official sing-box AdGuard conversion path.

## Upstream attribution

All source lists remain attributed to their respective upstream projects and licenses:

- HaGeZi: https://github.com/hagezi/dns-blocklists
- HaGeZi license: https://github.com/hagezi/dns-blocklists/blob/main/LICENSE
- GoodbyeAds: https://github.com/jerryn70/GoodbyeAds
- GoodbyeAds license: https://github.com/jerryn70/GoodbyeAds/blob/master/LICENSE
- ShadowWhisperer BlockLists: https://github.com/ShadowWhisperer/BlockLists

## Mobile Adblock

Twelve mobile-focused upstream sources are merged into two generated outputs:

- `rules/mobile-adblock.txt` — sorted, deduplicated plain-text domain list.
- `rules/mobile-adblock.srs` — binary sing-box rule-set compiled with the official sing-box CLI.

Sources include AdAway, SanderGit, both iOSAdblockList hosts/domain lists, AdGuard Mobile Ads, the YouTube Pi-hole list, five Spotify-focused lists, and Perflyst Android Tracking. The source URLs are maintained in `config/sources/mobile-adblock.yaml`.

The builder accepts hosts-file mappings, plain domain-per-line lists, and exact host-wide Adblock Plus rules. It deliberately skips URL/path, regex, wildcard, cosmetic, and option-dependent rules (including third-party-only rules) because their semantics cannot be represented faithfully by DNS domain rules. Invalid IP/local entries are discarded, duplicates are removed, and known mobile push-delivery endpoints are excluded to reduce notification breakage. GitHub Actions checks upstream sources every two hours and supports manual runs through **Actions → Sync Mobile Adblock → Run workflow**.



## انتشار امن و آزمون سازگاری SRS

- انتشار چند خروجی با journal پایدار و نسخه‌های پشتیبان در همان پوشه انجام می‌شود. اگر پردازش وسط جایگزینی قطع شود، اجرای بعدی پیش از انتشار جدید، خروجی‌های نسل قبلی را بازیابی می‌کند. این روش **بازیابی‌پذیری پس از crash** را فراهم می‌کند؛ جایگزینی چند نام فایل مستقل در فایل‌سیستم، از نظر مشاهده هم‌زمان، یک عملیات اتمیک گروهی نیست.
- Workflow جداگانهٔ `Validate SRS compatibility` فایل‌های SRS دامنه‌ای را با sing-box نسخه‌های 1.10.0 تا 1.14.10 بازخوانی و decompile می‌کند. این آزمون، خوانایی ساختار باینری را در نسخه‌های مشخص‌شده بررسی می‌کند.
- فایل `adguard.srs` از قالب باینری اختصاصی AdGuard استفاده می‌کند و در آزمون decompile دامنه‌ای قرار نمی‌گیرد.
- قبولی Build یا آزمون decompile، اثبات‌کنندهٔ رفتار مسدودسازی در تمام نسخه‌ها و سیستم‌عامل‌های Hiddify نیست. برای تأیید رفتاری کامل، باید نسخهٔ دقیق Hiddify/Core روی دستگاه واقعی اجرا و درخواست‌های DNS و نتیجهٔ مسدودسازی آزموده شوند.
