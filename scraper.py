import argparse
import contextlib
import csv
import ctypes
import itertools
import json
import os
import re
import string
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter

BASE_URL  = 'https://api.tikultra.com'
KEY_URL   = 'https://tikultra.com/signup?ref=verified'
QUOTA_URL = 'https://tikultra.com/dash/billing?ref=verified'

EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')

BANNER_LINES = (
    r'  __   __       _  __ _        _   ___',
    r'  \ \ / /__ _ _(_)/ _(_)___ __| | / __| __ _ _ __ _ _ __ ___ _ _',
    r"   \ V / -_) '_| |  _| / -_) _` | \__ \/ _| '_/ _` | '_ / -_) '_|",
    r'    \_/\___|_| |_|_| |_\___\__,_| |___/\__|_| \__,_| .__\___|_|',
    r'                                                   |_|',
)

CSV_FIELDS = [
    'username',
    'nickname',
    'uid',
    'sec_uid',
    'followers',
    'following',
    'likes',
    'videos',
    'verified_badge',
    'region',
    'email',
    'instagram',
    'youtube',
    'bio',
]


class Palette:
    def __init__(self, enabled: bool) -> None:
        if enabled and os.name == 'nt':
            with contextlib.suppress(Exception):
                kernel32 = ctypes.windll.kernel32
                handle   = kernel32.GetStdHandle(-11)
                mode     = ctypes.c_ulong()
                kernel32.GetConsoleMode(handle, ctypes.byref(mode))
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        self.on = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f'\033[{code}m{text}\033[0m' if self.on else text

    def bold(self, text: str) -> str:
        return self._wrap('1', text)

    def dim(self, text: str) -> str:
        return self._wrap('2', text)

    def cyan(self, text: str) -> str:
        return self._wrap('96', text)

    def magenta(self, text: str) -> str:
        return self._wrap('95', text)

    def green(self, text: str) -> str:
        return self._wrap('92', text)

    def yellow(self, text: str) -> str:
        return self._wrap('93', text)


class ScraperError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        self.status  = status
        self.code    = code
        self.message = message
        super().__init__(self._format())

    def _format(self) -> str:
        if self.status == 401:
            return f'invalid API key ({self.code}). get one at {KEY_URL}'
        if self.status == 402:
            return f'quota limit reached. top up at {QUOTA_URL}'
        return f'[{self.status} {self.code}] {self.message}'


def resolve_api_key(api_key: str | None = None) -> str:
    if api_key:
        return api_key.strip()

    env_key = os.environ.get('TIKULTRA_API_KEY', '').strip()
    if env_key:
        return env_key

    dotenv = Path('.env')
    if dotenv.is_file():
        for raw in dotenv.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            if k.strip() == 'TIKULTRA_API_KEY':
                cleaned = v.strip().strip('\'"')
                if cleaned and cleaned != 'tku_your_api_key':
                    return cleaned

    raise RuntimeError(
        f'TIKULTRA_API_KEY is not set (add it to .env or your environment).\n'
        f'Free key: {KEY_URL}'
    )


def format_count(value: int) -> str:
    if value >= 1_000_000:
        return f'{value / 1_000_000:.1f}M'
    if value >= 1_000:
        return f'{value / 1_000:.1f}K'
    return str(value)


def set_terminal_title(text: str) -> None:
    if sys.stdout.isatty():
        sys.stdout.write(f'\033]0;{text}\007')
        sys.stdout.flush()


def print_banner(pal: Palette) -> None:
    colors = (pal.cyan, pal.cyan, pal.magenta, pal.magenta, pal.magenta)
    print()
    for line, color in zip(BANNER_LINES, colors, strict=True):
        print(color(line))
    print(pal.dim('  @xtekky · verified account scraper · search, graph & bulk filter'))
    print()


def iter_crawl_keywords(length: int = 2) -> list[str]:
    return [''.join(p) for p in itertools.product(string.ascii_lowercase, repeat=max(1, length))]


def extract_email(bio: str, explicit: str = '') -> str:
    if explicit.strip():
        return explicit.strip()
    match = EMAIL_RE.search(bio)
    return match.group(0) if match else ''


def normalize_verified(raw: dict[str, Any]) -> dict[str, Any] | None:
    user = raw.get('user_info') if isinstance(raw.get('user_info'), dict) else raw
    if not isinstance(user, dict):
        return None

    custom_verify = str(user.get('custom_verify') or '').strip()
    ent_verify    = str(user.get('enterprise_verify_reason') or '').strip()
    ver_type      = int(user.get('verification_type') or 0)
    is_verified   = bool(user.get('verified')) or ver_type > 0 or bool(custom_verify) or bool(ent_verify)
    if not is_verified:
        return None

    username = str(user.get('unique_id') or user.get('username') or user.get('target') or '').strip()
    if not username:
        return None

    bio   = str(user.get('signature') or '').replace('\n', ' ').strip()
    badge = custom_verify or ent_verify or ('verified' if user.get('verified') else f'type_{ver_type}')
    return {
        'username':       username,
        'nickname':       str(user.get('nickname') or '').strip(),
        'uid':            str(user.get('uid') or user.get('user_id') or ''),
        'sec_uid':        str(user.get('sec_uid') or ''),
        'followers':      int(user.get('follower_count') or 0),
        'following':      int(user.get('following_count') or 0),
        'likes':          int(user.get('total_favorited') or user.get('heart_count') or 0),
        'videos':         int(user.get('aweme_count') or 0),
        'verified_badge': badge,
        'region':         str(user.get('region') or '').upper(),
        'email':          extract_email(bio, str(user.get('bio_email') or '')),
        'instagram':      str(user.get('ins_id') or user.get('instagram_id') or '').strip(),
        'youtube':        str(user.get('youtube_channel_title') or '').strip(),
        'bio':            bio,
    }


def send_webhook(url: str, row: dict[str, Any]) -> None:
    parts = [f'{format_count(row["followers"])} followers', row['verified_badge']]
    if row['region']:
        parts.append(row['region'])
    if row['email']:
        parts.append(row['email'])
    with contextlib.suppress(requests.RequestException):
        requests.post(
            url     = url,
            json    = {
                'embeds': [
                    {
                        'title':       f'@{row["username"]} ({row["nickname"]})',
                        'url':         f'https://www.tiktok.com/@{row["username"]}',
                        'description': ' · '.join(parts),
                        'color':       0x22D3EE,
                    }
                ]
            },
            timeout = 5.0,
        )


def send_telegram(bot_token: str, chat_id: str, row: dict[str, Any]) -> None:
    reg   = f' · {row["region"]}' if row['region'] else ''
    extra = f'\nEmail: <code>{row["email"]}</code>' if row['email'] else ''
    text  = (
        f'Verified account: <b>@{row["username"]}</b> ({format_count(row["followers"])} followers)\n'
        f'Badge: {row["verified_badge"]}{reg}{extra}'
    )
    with contextlib.suppress(requests.RequestException):
        requests.post(
            url     = f'https://api.telegram.org/bot{bot_token}/sendMessage',
            json    = {
                'chat_id':                  chat_id,
                'text':                     text,
                'parse_mode':               'HTML',
                'disable_web_page_preview': True,
            },
            timeout = 6.0,
        )


class VerifiedScraper:
    def __init__(
        self,
        api_key:  str | None = None,
        base_url: str        = BASE_URL,
        timeout:  float      = 25.0,
        retries:  int        = 2,
        pool:     int        = 6,
    ) -> None:
        self.api_key  = resolve_api_key(api_key)
        self.base_url = base_url.rstrip('/')
        self.timeout  = timeout
        self.retries  = max(0, retries)
        self.pool     = max(2, pool)
        self._local   = threading.local()

    def _session(self) -> requests.Session:
        sess: requests.Session | None = getattr(self._local, 'session', None)
        if sess is None:
            sess    = requests.Session()
            adapter = HTTPAdapter(pool_connections=self.pool, pool_maxsize=self.pool)
            sess.mount('https://', adapter)
            sess.mount('http://', adapter)
            sess.headers.update(
                {
                    'X-API-Key': self.api_key,
                    'Accept':    'application/json',
                }
            )
            self._local.session = sess
        return sess

    def _call(
        self,
        method:  str,
        path:    str,
        params:  dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_params  = {k: v for k, v in params.items() if v is not None} if params else None
        clean_payload = {k: v for k, v in payload.items() if v is not None} if payload else None

        for attempt in range(self.retries + 1):
            resp = self._session().request(
                method  = method,
                url     = f'{self.base_url}{path}',
                params  = clean_params,
                json    = clean_payload,
                timeout = self.timeout,
            )
            data = resp.json() if resp.content else {}

            if resp.status_code in (429, 502, 503, 504) and attempt < self.retries:
                time.sleep(0.7 * (2 ** attempt))
                continue

            if resp.status_code >= 400:
                err  = data.get('error', {}) if isinstance(data, dict) else {}
                code = str(err.get('code', f'http_{resp.status_code}'))
                msg  = str(err.get('message', resp.text.strip() or resp.reason))
                raise ScraperError(status=resp.status_code, code=code, message=msg)

            return data

        raise ScraperError(status=503, code='retries_exhausted', message='request failed after retries')

    def search_page(
        self,
        keyword: str,
        cursor:  int        = 0,
        region:  str | None = None,
    ) -> dict[str, Any]:
        return self._call(
            method = 'GET',
            path   = '/v1/search/users',
            params = {
                'keyword': keyword,
                'count':   20,
                'cursor':  cursor,
                'region':  region,
            },
        )

    def relation_page(
        self,
        username: str,
        kind:     str        = 'followings',
        cursor:   str | None = None,
    ) -> dict[str, Any]:
        path = '/v1/user/followings' if kind == 'followings' else '/v1/user/followers'
        return self._call(
            method = 'GET',
            path   = path,
            params = {
                'username': username.lstrip('@'),
                'count':    50,
                'cursor':   cursor,
            },
        )

    def bulk_batch(self, usernames: list[str]) -> list[dict[str, Any]]:
        data = self._call(
            method  = 'POST',
            path    = '/v1/user/bulk-check',
            payload = {'usernames': usernames},
        )
        return list(data.get('accounts') or [])


class Collector:
    def __init__(
        self,
        pal:           Palette,
        limit:         int,
        min_followers: int,
        max_followers: int | None,
        has_email:     bool,
        json_mode:     bool,
        out_path:      Path | None,
        handles_only:  bool,
        webhook_url:   str,
        tg_token:      str,
        tg_chat:       str,
    ) -> None:
        self.pal           = pal
        self.limit         = limit
        self.min_followers = min_followers
        self.max_followers = max_followers
        self.has_email     = has_email
        self.json_mode     = json_mode
        self.out_path      = out_path
        self.handles_only  = handles_only
        self.webhook_url   = webhook_url
        self.tg_token      = tg_token
        self.tg_chat       = tg_chat
        self.seen:   set[str]            = set()
        self.rows:   list[dict[str, Any]] = []
        self.scanned = 0
        self.lock    = threading.Lock()
        self.t0      = time.perf_counter()
        self._stream = out_path if (out_path and out_path.suffix in ('.txt', '.jsonl')) else None
        if self._stream:
            self._stream.parent.mkdir(parents=True, exist_ok=True)

    @property
    def full(self) -> bool:
        return self.limit > 0 and len(self.rows) >= self.limit

    def add(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        with self.lock:
            self.scanned += 1
            if self.full:
                return None
            row = normalize_verified(raw)
            if not row:
                return None
            if row['followers'] < self.min_followers:
                return None
            if self.max_followers is not None and row['followers'] > self.max_followers:
                return None
            if self.has_email and not row['email']:
                return None

            key = row['uid'] or row['username'].lower()
            if key in self.seen:
                return None
            self.seen.add(key)
            self.rows.append(row)

            if self._stream:
                line = (
                    json.dumps(row, ensure_ascii=False)
                    if self._stream.suffix == '.jsonl'
                    else (
                        row['username']
                        if self.handles_only
                        else f'{row["username"]}:{row["followers"]}:{row["uid"]}:{row["sec_uid"]}:{row["region"]}'
                    )
                )
                with self._stream.open('a', encoding='utf-8') as f:
                    f.write(f'{line}\n')

            elapsed = max(time.perf_counter() - self.t0, 0.001)
            set_terminal_title(
                f'Verified Scraper | found: {len(self.rows)} | scanned: {self.scanned} | {len(self.rows) / elapsed:.1f}/s'
            )

            if not self.json_mode:
                ts    = datetime.now().strftime('%H:%M:%S')
                fol   = format_count(row['followers'])
                parts = [f'{fol:>6} followers']
                if row['region']:
                    parts.append(row['region'])
                if row['verified_badge']:
                    parts.append(self.pal.cyan(row['verified_badge']))
                if row['instagram']:
                    parts.append(self.pal.dim(f'ig:{row["instagram"]}'))
                if row['email']:
                    parts.append(self.pal.green(row['email']))
                detail = '  '.join(parts)
                handle = f'@{row["username"]}'
                print(f'{self.pal.dim(ts)}  {self.pal.green("+")}  {self.pal.bold(f"{handle:<25}")} {detail}')

        if self.webhook_url:
            send_webhook(self.webhook_url, row)
        if self.tg_token and self.tg_chat:
            send_telegram(self.tg_token, self.tg_chat, row)
        return row

    def finish(self) -> None:
        if self.out_path and not self._stream:
            self.out_path.parent.mkdir(parents=True, exist_ok=True)
            if self.out_path.suffix == '.json':
                self.out_path.write_text(json.dumps(self.rows, indent=2, ensure_ascii=False), encoding='utf-8')
            else:
                with self.out_path.open('w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction='ignore')
                    w.writeheader()
                    w.writerows(self.rows)

        if self.json_mode:
            print(json.dumps(self.rows, indent=2, ensure_ascii=False))
            return

        elapsed = max(time.perf_counter() - self.t0, 0.001)
        print()
        print(
            f'  done in {elapsed:.1f}s · verified {self.pal.green(str(len(self.rows)))} · '
            f'scanned {self.scanned} profiles'
        )
        if self.out_path:
            print(self.pal.dim(f'  saved -> {self.out_path}'))
        print()


def run_search(
    client:    VerifiedScraper,
    keywords:  list[str],
    region:    str | None,
    max_pages: int,
    collector: Collector,
) -> None:
    for kw in keywords:
        if collector.full:
            break
        cursor = 0
        for _ in range(max_pages):
            if collector.full:
                break
            page  = client.search_page(keyword=kw, cursor=cursor, region=region)
            items = page.get('results') or []
            if not items:
                break
            for raw in items:
                collector.add(raw)
                if collector.full:
                    break
            next_cursor = int(page.get('cursor') or 0)
            if not page.get('has_more') or next_cursor <= cursor:
                break
            cursor = next_cursor


def run_graph(
    client:    VerifiedScraper,
    seeds:     list[str],
    kind:      str,
    snowball:  bool,
    max_pages: int,
    collector: Collector,
) -> None:
    queue:   deque[str] = deque(s.lstrip('@') for s in seeds if s.strip())
    visited: set[str]   = set()

    while queue and not collector.full:
        seed = queue.popleft()
        key  = seed.lower()
        if key in visited:
            continue
        visited.add(key)

        cursor: str | None = None
        for _ in range(max_pages):
            if collector.full:
                break
            page  = client.relation_page(username=seed, kind=kind, cursor=cursor)
            items = page.get(kind) or []
            if not items:
                break
            for raw in items:
                hit = collector.add(raw)
                if hit and snowball and hit['username'].lower() not in visited:
                    queue.append(hit['username'])
                if collector.full:
                    break
            next_cursor = page.get('cursor')
            if not page.get('has_more') or not next_cursor or str(next_cursor) == cursor:
                break
            cursor = str(next_cursor)


def run_filter(
    client:    VerifiedScraper,
    handles:   list[str],
    threads:   int,
    collector: Collector,
) -> None:
    cleaned = list(dict.fromkeys(h.strip().lstrip('@') for h in handles if h.strip()))
    batches = [cleaned[i : i + 25] for i in range(0, len(cleaned), 25)]
    stop    = threading.Event()
    fatal: list[ScraperError] = []

    def worker(batch: list[str]) -> None:
        if stop.is_set() or collector.full:
            return
        try:
            accounts = client.bulk_batch(batch)
        except ScraperError as exc:
            if exc.status in (401, 402):
                fatal.append(exc)
                stop.set()
            return
        for item in accounts:
            collector.add(item)
            if collector.full:
                stop.set()
                break

    with ThreadPoolExecutor(max_workers=max(1, threads)) as pool:
        futs = [pool.submit(worker, b) for b in batches]
        for fut in as_completed(futs):
            fut.result()

    if fatal:
        raise fatal[0]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog            = 'scraper.py',
        description     = 'TikTok verified account scraper (search, graph snowball & bulk handle filter).',
        formatter_class = argparse.RawTextHelpFormatter,
    )
    parser.add_argument('--api-key',   help='API key (or set TIKULTRA_API_KEY / .env)')
    parser.add_argument('--retries',   type=int, default=2, help='retries on rate-limit / transient errors')
    parser.add_argument('--webhook',   help='Discord webhook URL for verified hits')
    parser.add_argument('--tg-token',  help='Telegram bot token for verified hits')
    parser.add_argument('--tg-chat',   help='Telegram chat ID for verified hits')
    parser.add_argument('--json',      action='store_true', help='output raw JSON')
    parser.add_argument('--no-color',  action='store_true', help='disable ANSI colors')

    sub = parser.add_subparsers(dest='cmd')

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument('-l', '--limit',       type=int, default=50, help='max verified accounts to collect (default: 50)')
        p.add_argument('--min-followers',     type=int, default=0, help='minimum follower count')
        p.add_argument('--max-followers',     type=int, help='maximum follower count')
        p.add_argument('--has-email',         action='store_true', help='keep only accounts with a bio email')
        p.add_argument('-o', '--out',         help='save output (.csv, .json, .jsonl, or .txt)')
        p.add_argument('--handles-only',      action='store_true', help='for .txt output, write only @usernames')

    p_srch = sub.add_parser('search', help='scrape verified accounts by keyword(s) or prefix sweep')
    p_srch.add_argument('keywords',       nargs='*', help='keywords to search')
    p_srch.add_argument('-f', '--file',   help='keywords file (one keyword per line)')
    p_srch.add_argument('--crawl',        type=int, help='sweep a-z prefixes of length N (e.g. --crawl 2)')
    p_srch.add_argument('--region',       help='country code filter (e.g. US, GB, DE)')
    p_srch.add_argument('--max-pages',    type=int, default=5, help='max pages per keyword (default: 5)')
    add_common(p_srch)

    for kind in ('followings', 'followers'):
        p_rel = sub.add_parser(kind, help=f'scrape verified accounts from a creator\'s {kind}')
        p_rel.add_argument('usernames',   nargs='+', help='seed username(s)')
        p_rel.add_argument('--snowball',  action='store_true', help='keep crawling newly found verified accounts')
        p_rel.add_argument('--max-pages', type=int, default=5, help='max pages per seed (default: 5)')
        add_common(p_rel)

    p_flt = sub.add_parser('filter', help='bulk-filter a list of handles down to verified accounts (25/call)')
    p_flt.add_argument('usernames',       nargs='*', help='usernames to check')
    p_flt.add_argument('-f', '--file',    help='wordlist file (one username per line)')
    p_flt.add_argument('-t', '--threads', type=int, default=3, help='concurrent batches (default: 3)')
    add_common(p_flt)

    return parser


def main() -> int:
    parser = build_parser()
    args   = parser.parse_args()
    pal    = Palette(enabled=sys.stdout.isatty() and not args.no_color and not args.json and not os.environ.get('NO_COLOR'))

    if not args.json:
        print_banner(pal)

    if not args.cmd:
        print('  usage:')
        print('    python scraper.py search "music" --limit 50 --min-followers 50000 -o verified.csv')
        print('    python scraper.py search --crawl 2 --limit 100 -o veris.txt')
        print('    python scraper.py followings tiktok --snowball --limit 50 -o verified.csv')
        print('    python scraper.py filter -f handles.txt --has-email -o leads.csv')
        print()
        return 0

    tg_tok  = args.tg_token or os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    tg_chat = args.tg_chat or os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    out     = Path(args.out) if args.out else None

    collector = Collector(
        pal           = pal,
        limit         = args.limit,
        min_followers = args.min_followers,
        max_followers = args.max_followers,
        has_email     = args.has_email,
        json_mode     = args.json,
        out_path      = out,
        handles_only  = args.handles_only,
        webhook_url   = args.webhook or '',
        tg_token      = tg_tok,
        tg_chat       = tg_chat,
    )

    try:
        client = VerifiedScraper(api_key=args.api_key, retries=args.retries)
        if args.cmd == 'search':
            kws = [k.strip() for k in args.keywords if k.strip()]
            if args.file:
                kws.extend(
                    line.strip()
                    for line in Path(args.file).read_text(encoding='utf-8').splitlines()
                    if line.strip() and not line.strip().startswith('#')
                )
            if args.crawl:
                kws.extend(iter_crawl_keywords(args.crawl))
            kws = list(dict.fromkeys(kws))
            if not kws:
                print('provide keyword(s), --file, or --crawl N', file=sys.stderr)
                return 2
            run_search(
                client    = client,
                keywords  = kws,
                region    = args.region,
                max_pages = args.max_pages,
                collector = collector,
            )
        elif args.cmd in ('followings', 'followers'):
            run_graph(
                client    = client,
                seeds     = args.usernames,
                kind      = args.cmd,
                snowball  = args.snowball,
                max_pages = args.max_pages,
                collector = collector,
            )
        else:
            handles = [h.strip() for h in args.usernames if h.strip()]
            if args.file:
                handles.extend(
                    line.strip()
                    for line in Path(args.file).read_text(encoding='utf-8').splitlines()
                    if line.strip() and not line.strip().startswith('#')
                )
            if not handles:
                print('provide usernames or --file <handles.txt>', file=sys.stderr)
                return 2
            run_filter(
                client    = client,
                handles   = handles,
                threads   = args.threads,
                collector = collector,
            )
    except KeyboardInterrupt:
        if not args.json:
            print(pal.dim('\ninterrupted, saving collected accounts...'))
    except (RuntimeError, requests.RequestException) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1

    collector.finish()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
