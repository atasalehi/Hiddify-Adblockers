# Upstream source attribution and license review

This repository aggregates third-party filtering data. The files below identify each configured upstream source and preserve its URL for attribution and reproducibility.

**License status:** a source-by-source evidence snapshot is maintained in [`license-review.json`](license-review.json). It records the upstream URL, declared SPDX license where confirmed, evidence URL and current review state. The snapshot currently contains 21 sources with a confirmed upstream/repository-level license and 22 sources still requiring review. Public accessibility is not redistribution permission.

## Mobile Adblock blocklist (26 sources)

| Source ID | Upstream |
|---|---|
| `adaway` | [Source](https://raw.githubusercontent.com/AdAway/adaway.github.io/master/hosts.txt) |
| `sandergit` | [Source](https://raw.githubusercontent.com/SanderGit/adblock/331e821d05ff2d119ae9f69fcc2c2ede8fc1c7fc/adblock.txt) |
| `ios-regular-hosts` | [Source](https://raw.githubusercontent.com/BlackJack8/iOSAdblockList/master/Regular%20Hosts.txt) |
| `ios-hosts` | [Source](https://raw.githubusercontent.com/BlackJack8/iOSAdblockList/master/Hosts.txt) |
| `adguard-mobile` | [Source](https://filters.adtidy.org/extension/ublock/filters/11.txt) |
| `youtube-ads-pihole` | [Source](https://raw.githubusercontent.com/kboghdady/youTube_ads_4_pi-hole/refs/heads/master/youtubelist.txt) |
| `spotify-w13d` | [Source](https://raw.githubusercontent.com/w13d/adblockListABP-PiHole/master/Spotify.txt) |
| `spotify-sophos` | [Source](https://raw.githubusercontent.com/austinheap/sophos-xg-block-lists/master/spotifyads.txt) |
| `spotify-opus-x` | [Source](https://gist.githubusercontent.com/opus-x/3e673a9d5db2a214df05929a4eee6a57/raw) |
| `android-tracking` | [Source](https://raw.githubusercontent.com/Perflyst/PiHoleBlocklist/master/android-tracking.txt) |
| `spotify-x0uid` | [Source](https://raw.githubusercontent.com/x0uid/SpotifyAdBlock/master/SpotifyBlocklist.txt) |
| `easylist` | [Source](https://easylist-downloads.adblockplus.org/easylist.txt) |
| `abp-anti-circumvention` | [Source](https://gitlab.com/eyeo/anti-cv/abp-filters-anti-cv/-/raw/master/english.txt) |
| `ultimate-ad-filter` | [Source](https://filters.adavoid.org/ultimate-ad-filter.txt) |
| `ultimate-privacy-filter` | [Source](https://filters.adavoid.org/ultimate-privacy-filter.txt) |
| `ultimate-security-filter` | [Source](https://filters.adavoid.org/ultimate-security-filter.txt) |
| `runaque-google-ads-mobile` | [Source](https://raw.githubusercontent.com/Runaque/PiHole-Blocklists/main/google-ads-mobile-blocklist.txt) |
| `runaque-ios-ads-tracking` | [Source](https://raw.githubusercontent.com/Runaque/PiHole-Blocklists/main/ios-ads-tracking-blocklist.txt) |
| `runaque-android-game-ads` | [Source](https://raw.githubusercontent.com/Runaque/PiHole-Blocklists/main/android-game-ads-blocklist.txt) |
| `runaque-xiaomi` | [Source](https://raw.githubusercontent.com/Runaque/PiHole-Blocklists/main/xiaomi-blocklist.txt) |
| `ray-adguard-mobile-spyware` | [Source](https://raw.githubusercontent.com/r-a-y/mobile-hosts/master/AdguardMobileSpyware.txt) |
| `ray-adguard-tracking` | [Source](https://raw.githubusercontent.com/r-a-y/mobile-hosts/master/AdguardTracking.txt) |
| `ray-adguard-mobile-ads` | [Source](https://raw.githubusercontent.com/r-a-y/mobile-hosts/master/AdguardMobileAds.txt) |
| `xorro-mobile-ads` | [Source](https://raw.githubusercontent.com/x-o-r-r-o/Pi-Hole-Block-Lists/master/mobile-ads.txt) |
| `justvanbloom-appads` | [Source](https://raw.githubusercontent.com/justvanbloom/Pi-Hole-Lists/master/appads.txt) |
| `awavenue-ads-rule` | [Source](https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/AWAvenue-Ads-Rule.txt) |

## Mobile ABP Auxiliary subscription (separate; not a DNS blocklist)

| Source ID | Upstream |
|---|---|
| `abp-exceptionrules` | [EasyList exception rules](https://easylist-downloads.adblockplus.org/exceptionrules.txt) |

These native ABP rules remain in `rules/mobile-abp-auxiliary.txt`. Although the upstream is named `exceptionrules.txt`, the fetched revision also contains network and cosmetic filter entries; it is therefore not labelled as a pure allowlist. It is not converted to SRS and must not be merged into the DNS blocklist.

## Other configured collections

### AdGuard
- `adguard-dns-filter`: https://adguardteam.github.io/AdGuardSDNSFilter/Filters/filter.txt
- `adguard-firstparty-tracking`: https://adguardteam.github.io/AdguardFilters/SpywareFilter/sections/tracking_servers_firstparty.txt
- `adguard-firstparty-adservers`: https://adguardteam.github.io/AdguardFilters/BaseFilter/sections/adservers_firstparty.txt
- `adguard-adservers`: https://adguardteam.github.io/AdguardFilters/BaseFilter/sections/adservers.txt

### EasyList
- `easylist`: https://easylist.to/easylist/easylist.txt

### GoodbyeAds
- `goodbyeads`: https://cdn.jsdelivr.net/gh/jerryn70/GoodbyeAds@master/Hosts/GoodbyeAds.txt

### HaGeZi (6 sources)
- `pro-plus`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/pro.plus.txt
- `popupads`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/popupads.txt
- `fake`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/fake.txt
- `tif-medium`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/tif.medium.txt
- `dns-rebind-protection`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adguard/dns-rebind-protection.txt
- `native-apple`: https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/native.apple.txt

### OISD Big
- `oisd-big`: https://big.oisd.nl

### ShadowWhisperer
- Repository: https://github.com/ShadowWhisperer/BlockLists
- Configured RAW categories: `Ads`, `Tracking`

### uBlock Origin uAssets
- Repository: https://github.com/uBlockOrigin/uAssets
- Configured path: all recursive `filters/**/*.txt` files; exact upstream commit and file hashes are captured in the build manifest.

## License review procedure

1. Identify the source's canonical upstream repository, not merely a CDN or mirror.
2. Inspect the current LICENSE file and any per-directory notices at the source revision used by the build.
3. Record SPDX identifier, license file URL, revision/commit and any attribution/notice requirements.
4. Mark sources without a clear license or without permission for redistribution as unresolved; do not infer a license from the repository's public availability.
5. Review non-GitHub sources (Gists, GitLab, filter CDNs and standalone domains) manually when an API cannot establish repository ownership or licensing.

Source changes are tracked in `config/sources/*.yaml`. The corresponding durable build manifests record source URLs, content hashes and output hashes.


## License evidence and release validation

The machine-readable inventory at [`docs/license-review.json`](license-review.json) records source-level license evidence and review status. Release validation checks that this inventory remains structurally consistent with configured upstream sources and build manifests, but an unresolved `review_required` status no longer blocks the technical release workflow. Unresolved status is not permission to redistribute: verify applicable upstream terms and preserve required notices before distributing third-party content.

Confirmed examples include: AdAway's `hosts.txt` explicitly states CC BY 3.0; the AdGuard DNS and AdGuard Filters repositories declare GPL-3.0; EasyList's official license page states dual licensing under GPLv3-or-later or CC BY-SA 3.0-or-later for covered repository content; GoodbyeAds declares MIT; OISD's maintainer FAQ states GPLv3; ShadowWhisperer declares Unlicense; and uBlock Origin uAssets declares GPL-3.0. These are upstream/repository-level findings, not a blanket legal opinion about every embedded third-party rule. For composite lists (notably AdGuard DNS, HaGeZi and uAssets), each underlying source's notices and attribution conditions must also be checked before the review can be marked complete.

Sources marked `review_required` have not been assigned a guessed license. They include sources with no clearly located license notice, a standalone Gist/CDN or auxiliary subscription whose own terms were not independently confirmed, and composite upstreams whose included third-party material still needs review. The archived Sophos XG repository also requires examination of its license file and confirmation that it covers the specific Spotify list.

A `verified` status means that a clear upstream license notice or file was located for the identified source. It does not replace legal advice and does not grant rights beyond that upstream license.