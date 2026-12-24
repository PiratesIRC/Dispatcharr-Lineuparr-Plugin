# Changelog

Newest first. Versions are calver Major.YY.DDDHHMM (UTC).

## 1.26.3581154 (2026-12-24)

This version needs Dispatcharr 0.34.0 or newer, as before.

### Added

- United States lineup `US_Xfinity-Miami-All_lineup.json`: Comcast Xfinity Miami, 329 channels, from the list Kyle1519 contributed in issue #42. The local stations match streams named by callsign, and one stream per station fills both the SD and the HD channel. Known limit: a stream for the ABC channel `WSVN-D2` can also be added to the FOX channel `WSVN`.
- Dutch lineup `NL_ZIGGO_lineup.json`: Ziggo Digital TV, 269 television and radio channels, contributed on Discord.

### Removed

- The plugin no longer sends usage counts. Earlier versions sent the number of channels created and a random install id to a statistics server, and this was on by default. The reporting code and the setting "Share anonymous usage counts" are gone, and nothing replaces them. The server stopped accepting reports on 2026-12-23 and the data it had stored was deleted, so versions that are already installed no longer add anything to it. This answers the Plugin Hub audit (Dispatcharr/Plugins#722).

## 1.26.3532136 (2026-12-19)

This version needs Dispatcharr 0.34.0 or newer, as before. It includes the fixes from 1.26.3531149, 1.26.3531955 and 1.26.3532016, which were not released on their own.

### Fixed

- A manual Full Sync now holds one operation lock from its first step to its last, as a scheduled run does. Before, the lock was released after each step, so a scheduled Full Sync or another Lineuparr action could start between two steps. A Full Sync started while another operation holds the lock stops before its first step with "Another operation is in progress. Try again later."
- A stream named `WETV` (for example `WETV USA` or `US: WETV`) now matches the channel `WE tv`. The new alias does not make `WE tv` take a stream named `All Reality WeTV`, which is a separate channel (issue #39).
- A stream named exactly like one channel of the lineup no longer goes to a different channel by a near match. For example, in a lineup with both `Spectrum SportsNet` and `Spectrum SportsNet LA`, the streams `Spectrum SportsNet` and `Spectrum SportsNet USA` now go only to `Spectrum SportsNet` (issue #39). Exact and alias matches are not affected, and names that differ only by accents still share streams.
- The UKTV channels `U&Yesterday`, `U&Gold` and `U&Alibi`, spelled this way in `UK_Combined` and the Sky TV England lineups, now match streams named with the old short names (`UK: YESTERDAY`, `UK: GOLD`, `UK: ALIBI`). The alias table had these channels only as `U&YESTERDAY`, `U&GOLD` and `U&alibi`, and alias names must match the lineup's spelling exactly.
- The UKTV timeshift channels `U&Gold +1` and `U&Alibi +1` now match streams named `UK: GOLD +1` and `UK: ALIBI +1`. No alias existed for either channel. `U&Gold` and `U&Alibi` still do not take the +1 streams.

## 1.26.3500141 (2026-12-16)

This version needs Dispatcharr 0.34.0 or newer, as before. It includes the fixes from 1.26.3460219, which was not released on its own.

### Added

- Automatic Full Sync runs Full Sync on a schedule: daily, weekly, monthly or a custom cron expression, in Dispatcharr's time zone or one you set. It is off by default. A scheduled run is skipped when another Lineuparr operation is running. Show Status and Validate Settings report the last scheduled run. After installing or updating, restart the Dispatcharr container once before relying on the schedule (PR #33 by sbcrumb, closes #31).
- Swiss lineup `CH_Init7-TV7_lineup.json`: Init7 TV7 plus free Swiss channels, 267 channels (PR #40 by Maxren2).

### Fixed

- A stream name that starts with `AT&T:` now matches its channel. The prefix counts as United States unless a country tag follows it (issue #41).
- A stream name that ends in USA now matches its channel, for example `TBS USA` on the channel `TBS`. It is treated as a United States stream, so it stays off a lineup for another country. Names that contain USA, such as `5 USA`, `USA Network` and `Faith TV USA`, match as before (issue #39).
- A country tag followed by a bar, or by a hyphen with a space beside it, is now removed for every country Lineuparr knows. `CH| SRF 1` matches `SRF 1`, as `CH: SRF 1` already did.
- Channels named `n-tv`, `K-TV` and `ONE` now match streams with the same name. Their names were shortened to one character, which matched nothing.

## 1.26.3302148 (2026-11-26)

This version needs Dispatcharr 0.34.0 or newer, as before. It answers the Hub storage audit in Dispatcharr/Plugins#621.

### Fixed

- The Channels Created total counts lines that an older worker wrote. The total now reads those lines before it sums, so a count written by the previous release is no longer missing from the total.
- The tally append runs under the same lock as the tally sync, so two workers cannot interleave lines in the tally file.
- The shared storage layer counts legacy tally lines once after a failed first copy, and it catches up in the same process instead of waiting for the next start.
- State files the plugin writes are owner-only, including the temporary files it creates before a rename.

## 1.26.3301641 (2026-11-26)

This version needs Dispatcharr 0.34.0 or newer, as before. The plugin code is unchanged from 1.26.3301606.

### Fixed

- Installs from the Plugin Hub now get the same plugin manifest as the GitHub release. The Hub copy was missing the task setting on Preview, Full Sync, Sync Channels and the stream, EPG and logo Apply actions, which 1.26.3262133 added so their result shows in the task banner, and it declared no capabilities. Installs from the GitHub release were not affected.

## 1.26.3301606 (2026-11-26)

This version needs Dispatcharr 0.34.0 or newer, as before.

### Changed

- Lineuparr's private state moves into Dispatcharr's per-plugin data directory, `/data/plugins/_data/lineuparr/`. The files are the saved state, the progress file, the Channels Created tally and the usage reporter's install id and send record. On the first start after the upgrade the plugin copies the old files across. It never deletes, renames or edits an old file, and a file already in the data directory is left as it is. The copy is recorded in `migrated.json` in that directory.
- The operation lock stays cross-worker: it sits beside the data directories at `/data/plugins/_data/lineuparr.operation.lock`. During the rollout the plugin also takes the previous version's lock at `/data/lineuparr_operation.lock`, first, so a worker on the previous release and a worker on this one cannot run an operation at the same time.
- The emailed reports move to `/data/plugins/_shared/newsflasharr/lineuparr/`, the folder Newsflasharr attaches from. The report count stays at `/data/lineuparr/report_count.json`, which Newsflasharr reads at that fixed path.
- The CSV exports in `/data/exports` stay where they are, because seven plugins share that folder.
- The README has a new section, "Where Lineuparr keeps its files", that says what moves, what sits beside the data directory, what stays, and when the old files are safe to delete.

## 1.26.3262133 (2026-11-22)

This version needs Dispatcharr 0.34.0 or newer, as before.

### Changed

- Preview, Full Sync, Sync Channels and the stream, EPG and logo Apply actions report their real result on Dispatcharr 0.34. They now run as Dispatcharr tasks, so the task banner turns green or red with the plugin's own message when the run ends, and the plugin page's Tasks list shows the percentage while it runs. A Plugins page reload waits until a running action finishes. On Dispatcharr 0.33 they run in the background as before.
- Built-in aliases for ESPN8 The Ocho, Yahoo Finance, ITV (ITV1) and Great! Movies. Timeshift feeds such as ITV +1 and Great Movies +1 are not matched by them.
- Export file names and the CSV "Generated" line use Dispatcharr's time zone instead of UTC.

### Fixed

- A stream rescued by a call-letter alias is skipped when it names a different network from the channel, so a CBS channel no longer receives the FOX feed a station carries on a subchannel under the same call letters.

## 1.26.3251844 (2026-11-21)

This version needs Dispatcharr 0.34.0 or newer. Its manifest declares
manifest version 1, so the Plugin Hub does not offer it to Dispatcharr 0.33.0
or older.

### Changed

- On Dispatcharr 0.34 the settings form is split into five collapsible
  sections: Lineup & Sources, Channel Groups & Numbering, Stream & EPG
  Matching, Report delivery and Advanced. Report delivery and Advanced start
  closed.
- Channel Profiles is a pick list of the channel profiles that exist. Profiles
  saved as text before carry over.
- EPG Sources for Matching is a pick list. The order you pick sources in is
  their priority: a source picked earlier wins. Besides every source name, it
  offers wildcards that fit two or more sources, such as `guru-* (4 sources)`.
  A value saved as text before carries over, wildcards included, in the same
  order.
- Custom Channel Aliases is a table with one row per lineup channel. When the
  saved JSON holds something a row cannot show, the text box stays.
- The pick lists read the profiles and EPG sources when the plugin loads.
  After creating a profile or adding a source, press the refresh control on the
  Plugins page to see it.

### Fixed

- The country filter now reads a full country name in parentheses anywhere in
  a stream name, the form public iptv-org playlists use, such as
  `TNT (Russia) HD (1080p)` or `Cinemax (Czech Republic)`. Before, these
  streams counted as untagged and reached the channels of a lineup from
  another country. `ESPN (United States)` now counts as a US stream and ranks
  first on a US lineup. Only the whole bracket counts, and only for countries
  the lineup files use, so `(New York)`, `(East)` and `(Georgia)` stay
  untagged. Reported by magrhino in issue #38.

## 1.26.3052143 (2026-11-01)

### Changed

- The Channel Profile setting is now Channel Profiles and takes more than one
  profile. It is a text box instead of a dropdown, because Dispatcharr's
  plugin settings have no multi-select field: list the profile names
  separated by commas (for example `Living Room, Kids`), in any letter case.
  Synced channels are enabled in every profile listed. The profiles that
  exist are listed in the setting's help text. A profile saved with the old
  dropdown carries over unchanged, and a blank value still means no profile.

## 1.26.2901915 (2026-10-17)

### Added

- Four lineups for the Dominican Republic and Peru, taking the built-in count
  from 25 to 29, contributed by taos15 in pull request #29 (issue #28).
  `DO_Altice_lineup.json` carries Altice, 224 channels across 11 categories.
  `DO_Claro_lineup.json` carries Claro, 261 channels across 11 categories.
  `DO_Combined_lineup.json` merges the two into 309 channels across 11
  categories. `PE_Claro_lineup.json` carries Claro Peru, 201 channels across
  12 categories. The `DO` and `PE` alias sections help these lineups match
  local channel names.

### Fixed

- Matching no longer pauses the rest of Dispatcharr while it prepares. Before
  matching, each action prepares every stream or EPG name once, and that step
  never paused for other work: on an installation with about 23,000 EPG names
  it held the Dispatcharr worker for over a second, so other requests and
  streams served by that worker waited. It now pauses every 500 names. Match
  results are unchanged.

### Changed

- The release archive now carries signed build provenance. Check a downloaded
  copy with `gh attestation verify Lineuparr.zip -R
  PiratesIRC/Dispatcharr-Lineuparr-Plugin --signer-workflow
  PiratesIRC/Dispatcharr-Lineuparr-Plugin/.github/workflows/ci.yml`.

### Known

- `DO` and `PE` are not recognized country codes, so stream matching does not
  apply the country filter to these lineups.
- The two Dominican Republic provider lists are dated 2018, the newest public
  lists found.

## 1.26.2881058 (2026-10-15)

### Added

- Three Tanzania lineups, taking the built-in count from 22 to 25, contributed
  by FainiDenis in pull request #36 (issue #35). `TZ_Azam-TV_lineup.json`
  carries Azam TV, 146 channels across 11 categories.
  `TZ_DStv-Premium_lineup.json` carries DStv Premium in Tanzania, 192
  channels across 11 categories. `TZ_Combined_lineup.json` merges the two
  into 310 channels across 13 categories, with each channel the two packages
  share listed once and renumbered by category, because the two providers
  use the same numbers for different channels.

### Known

- `TZ` is not one of the recognized country codes, so stream matching does
  not apply the country filter to the Tanzania lineups.
- In the Azam TV lineup, `Zodiak` and `Zodiak TV` share number 163, and the
  combined lineup carries the same pair at 955 and 956. Matching removes
  "TV" from a name, so one stream can match both.

## 1.26.2880000 (2026-10-15)

### Fixed

- UK Combined lineup: 45 channels are back in their proper category (issue
  #34). Sky Sports Main Event, Mix, News and F1 and TNT Sports 1 to 4 are in
  Sports again (209 to 223), and the same fix returns TRT World to News, Film4
  to Movies, Boomerang, Cartoon Network, Nick Jr. and Nickelodeon to Kids, the
  Sky, U& and factual channels to Entertainment, QVC and four others to
  Shopping, and six Indian channels to International. An earlier clean-up had
  kept the copy of each channel from Sky's "Secondary & Information" list.
  No channel was added or removed, and the other UK lineups were not affected.
  **After updating:** Full Sync creates each moved channel in its new group and
  leaves the old copy, with its streams, in the old group. Delete any of these
  channels that now appear twice; the copy to remove is the one in the old
  group.

## 1.26.2831530 (2026-10-10)

### Added

- Anonymous usage counts. The Channels Created and Active Installs badges now
  count every install that keeps the new "Share anonymous usage counts" setting
  ticked (it is on by default and is the last setting in the Advanced section)
  and runs at least one action or sync. When an action or sync finishes, at most
  once an hour, or ten minutes after the last report when a sync has just
  created channels, the plugin sends its Channels Created total and a random id
  for this plugin on this install to plugin-stats.dpas.workers.dev. No names,
  channels, streams, providers or settings are sent. Unticking the setting stops
  the reports and has this install's figures deleted from the server the next
  time an action or sync finishes. The user guide section "Anonymous usage
  counts" describes exactly what the server stores and for how long.

## 1.26.2821835 (2026-10-09)

### Fixed

- Category Detail set to None now names the single channel group with the
  group prefix alone, as the setting describes, instead of `<prefix>: All`.
  A group created under the old name is renamed in place the next time Full
  Sync or Sync Channels runs, so its channels stay where they are and no
  second group is created. If both names already exist, neither is changed
  and a warning is logged. Contributed by sbcrumb in pull request #32,
  fixing issue #30.
- Automatic channel numbering no longer hands out a number another channel
  already shows. Dispatcharr 0.32.0 keeps a number assigned in its interface
  to an auto-synced channel in a separate override field, and the
  Auto-assign next available, Auto-assign after highest and Use specific
  number modes did not read it. They now count those numbers as taken.

## 1.26.2561550 (2026-09-13)

### Added

- Two contributed lineups, taking the built-in count from 20 to 22.
  `QA_beIN-MENA_lineup.json` carries beIN's Middle East and North Africa
  package, 168 channels across 9 categories, contributed by Adam through the
  Dispatcharr Discord server. `NL_KPN_lineup.json` carries KPN Interactive TV
  in the Netherlands, 290 television and radio channels across 29 categories,
  contributed by ZenimNL in issue #22.

### Fixed

- The country filter now applies to a Qatar lineup. `QA` was missing from the
  recognized country codes, so stream matching skipped the filter entirely for
  the beIN MENA lineup and an Australian, Belgian or French beIN feed could
  attach to one of its channels. Only `QA` was added: the lineup is regional
  and the filter is single country, so recognizing the other Middle East and
  North Africa codes would make it reject streams it legitimately carries.

### Known

- In the beIN MENA lineup, `QBC 4K` at 343 and `QBC HD` at 344 cannot be told
  apart, because matching removes quality tags from a name. Turning on
  Quality Aware Stream Matching separates them.
- In the KPN lineup, four regional radio stations share a name with the
  television channel of the same broadcaster, separated only by an `HD`
  suffix that matching removes: Omroep Brabant, Omroep Zeeland, Omrop
  Fryslan and XITE Klassiek. Four of its categories are empty and will create
  empty channel groups.

## 1.26.2481702 (2026-09-05)

- See the GitHub release for v1.26.2481702.

## 1.26.2421451 (2026-08-30)

- See the GitHub release for v1.26.2421451.

## 1.26.2291211 (2026-08-17)

- See the GitHub release for v1.26.2291211.

## 1.26.2271740 (2026-08-15)

- See the GitHub release for v1.26.2271740.

## 1.26.2241618 (2026-08-12)

- See the GitHub release for v1.26.2241618.

## 1.26.2171315 (2026-08-05)

- See the GitHub release for v1.26.2171315.

## 1.26.2142327 (2026-08-02)

- See the GitHub release for v1.26.2142327.

## 1.26.1931114 (2026-07-12)

- See the GitHub release for v1.26.1931114.

## 1.26.1791747 (2026-06-28)

- See the GitHub release for v1.26.1791747.

## 1.26.1641222 (2026-06-13)

- See the GitHub release for v1.26.1641222.

## 1.26.1582125 (2026-06-07)

- See the GitHub release for v1.26.1582125.

## 1.26.1431300 (2026-05-23)

- See the GitHub release for v1.26.1431300.

## 1.26.1421711 (2026-05-22)

- See the GitHub release for v1.26.1421711.

## 1.26.1370103 (2026-05-16)

- See the GitHub release for v1.26.1370103.

## 1.26.1091027 (2026-04-19)

- See the GitHub release for v1.26.1091027.

## 1.26.1021446 (2026-04-12)

- See the GitHub release for v1.26.1021446.

## 1.26.1001146 (2026-04-10)

- See the GitHub release for v1.26.1001146.

## 1.26.9520 (2026-04-05)

- See the GitHub release for v1.26.9520.
