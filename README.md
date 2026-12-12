<p align="center">
  <a href="https://tikultra.com/signup?utm_source=github&utm_medium=readme&utm_campaign=verified-scraper&utm_content=hero&ref=gh-verified-scraper-hero"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.png"><img src="assets/hero-light.png" alt="TikTok Profile API: Verified badges, followers, likes and bios for any account, as JSON. Get a free Tikultra API key." width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://tikultra.com/signup?utm_source=github&utm_medium=readme&utm_campaign=verified-scraper&utm_content=btn-free-key&ref=gh-verified-scraper-btn-free-key"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/btn-free-key-dark.png"><img src="assets/btn-free-key-light.png" alt="Get Free API Key" height="52"></picture></a>
  <a href="https://tikultra.com/signup?plan=hobby&utm_source=github&utm_medium=readme&utm_campaign=verified-scraper&utm_content=btn-plan&ref=gh-verified-scraper-btn-plan"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/btn-plan-dark.png"><img src="assets/btn-plan-light.png" alt="Get 12,500 Requests ($19/mo)" height="52"></picture></a>
  <a href="https://tikultra.com/tiktok-profile-api?utm_source=github&utm_medium=readme&utm_campaign=verified-scraper&utm_content=btn-guide"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/btn-guide-dark.png"><img src="assets/btn-guide-light.png" alt="Profile API Guide" height="52"></picture></a>
</p>

# TikTok Verified Scraper

Fast Python scraper for collecting verified TikTok creators and brands. Pulls verified accounts from keyword search, a-z prefix sweeps (`--crawl`), follower/following graph snowballing (`--snowball`), or bulk handle lists (`25` per call), and exports deduplicated leads with bio emails, Instagram/YouTube links, follower counts, and badges.

- search verified accounts by niche keywords, region, or full `aa..zz` prefix sweep (`--crawl 2`)
- crawl verified accounts from any creator's followings/followers with optional `--snowball` BFS expansion
- bulk-filter a wordlist of usernames down to verified accounts only (`25` per call, multi-threaded)
- filter by `--min-followers`, `--max-followers`, or `--has-email` (auto-extracts bio emails & IG/YouTube)
- live append to `.txt` (`user:followers:uid:sec_uid:region`) or `.jsonl` (safe on Ctrl+C), plus `.csv` and `--json`
- optional Telegram bot & Discord webhook alerts on hits
- no proxies, cookies, or captcha solving needed, just a free key from [tikultra.com](https://tikultra.com/signup?ref=verified)

### Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# add your free key from https://tikultra.com/signup?ref=verified to .env
```

### Usage

```bash
# scrape verified creators by niche keyword
python scraper.py search "music" --limit 50 --min-followers 50000 --region US -o verified.csv

# sweep 2-letter prefixes (aa, ab, ...) like classic Verifinder and save live to .txt
python scraper.py search --crawl 2 --limit 100 -o veris.txt

# snowball verified accounts starting from a seed account's followings
python scraper.py followings tiktok --snowball --limit 50 -o verified.csv

# bulk-filter a wordlist down to verified accounts with bio emails
python scraper.py filter -f handles.txt --has-email -t 3 -o leads.csv
```

### Output

```text
  __   __       _  __ _        _   ___
  \ \ / /__ _ _(_)/ _(_)___ __| | / __| __ _ _ __ _ _ __ ___ _ _
   \ V / -_) '_| |  _| / -_) _` | \__ \/ _| '_/ _` | '_ / -_) '_|
    \_/\___|_| |_|_| |_\___\__,_| |___/\__|_| \__,_| .__\___|_|
                                                   |_|
  @xtekky · verified account scraper · search, graph & bulk filter

18:35:02  +  @disneymusic                7.4M followers  verified account  ig:disneymusic
18:35:02  +  @makhadzimusic              4.6M followers  Verified account
18:35:02  +  @maverickcitymusic          3.6M followers  Popular creator   ig:maverickcitymusic

  done in 5.1s · verified 3 · scanned 10 profiles
  saved -> verified.csv
```

### Telegram

Questions, ideas, or script updates: [t.me/onlpx](https://t.me/onlpx)

---

<sub>Old local X-Gorgon script is kept in <code>old/main.py</code> and <code>utils/</code>.</sub>

<details>
<summary>Original 2022 preview</summary>

unpatched L bytedance

![image](https://user-images.githubusercontent.com/98614666/188977418-a69784a5-d7f8-4362-ac52-46922dccae05.png)

</details>
