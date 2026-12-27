
# -*- coding: utf-8 -*-
"""Download a missing Koikatsu zipmod (by GUID) from the public sideload.betterrepack.com index.

Usage: python kk_mod_dl.py --mods-dir <mods dir> --cache-dir <cache dir> --guid <GUID> [--refresh]
Prints one JSON line describing the result.
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request, zipfile, shutil, threading, subprocess
from concurrent.futures import ThreadPoolExecutor

BASE = 'https://sideload.betterrepack.com'
ROOTS = ['/download/KKEC/']
INDEX_TTL = 7 * 24 * 3600
UA = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    'Accept': '*/*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Connection': 'keep-alive',
}

def fetch_text(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')

def crawl_index():
    seen = set()
    frontier = list(ROOTS)
    files = []
    lock = threading.Lock()
    while frontier:
        batch = frontier[:32]
        del frontier[:32]
        def one(d):
            u = BASE + d
            try:
                html = fetch_text(u)
            except Exception:
                return d, []
            links = re.findall(r'href="([^"]+)"', html)
            dirs = []
            out = []
            for l in links:
                if l.startswith('?') or l.startswith('http') or l.startswith('#'):
                    continue
                full = urllib.parse.urljoin(d, l)
                if full.endswith('/'):
                    if full.startswith('/download/KKEC/') and full not in seen:
                        dirs.append(full)
                elif full.lower().endswith('.zipmod') or full.lower().endswith('.zip'):
                    out.append((BASE + full, urllib.parse.unquote(os.path.basename(full))))
            return dirs, out
        results = []
        with ThreadPoolExecutor(max_workers=16) as ex:
            for r in ex.map(lambda dd: one(dd), batch):
                results.append(r)
        # merge frontier from results; need seen updated
        for item in results:
            if item and isinstance(item[0], list):
                for d in item[0]:
                    if d not in seen:
                        seen.add(d)
                        frontier.append(d)
        frontier = list(dict.fromkeys(frontier))
        for item in results:
            if len(item) == 2 and isinstance(item[1], list):
                for f in item[1]:
                    files.append(f)
    return files

def load_index(cache_dir, refresh=False):
    os.makedirs(cache_dir, exist_ok=True)
    p = os.path.join(cache_dir, 'sideload_index.json')
    if not refresh and os.path.exists(p):
        try:
            j = json.load(open(p, 'r', encoding='utf-8'))
            if time.time() - j.get('ts', 0) < INDEX_TTL and j.get('files'):
                return j['files']
        except Exception:
            pass
    files = crawl_index()
    try:
        json.dump({'ts': time.time(), 'files': files}, open(p, 'w', encoding='utf-8'))
    except Exception:
        pass
    return files

def manifest_guid(zf):
    for n in zf.namelist():
        if n.lower().endswith('manifest.xml'):
            b = zf.read(n)
            try:
                if b[:2] in (b'\xff\xfe', b'\xfe\xff'):
                    s = b.decode('utf-16', 'replace')
                elif b.count(b'\x00') > len(b) // 4:
                    s = b.decode('utf-16-le', 'replace')
                else:
                    s = b.decode('utf-8-sig', 'replace')
            except Exception:
                s = ''
            m = re.search(r'<guid>\s*(.*?)\s*</guid>', s, re.S | re.I)
            return (m.group(1).strip() if m else '')
    return ''

def fallback_lookup(guid):
    """When the GUID is not in the public modpack, look it up on KK Archive and return (archive_page, telegram_url)."""
    q = urllib.parse.quote(guid)
    search_url = 'https://koikatsucards.com/mod_library?q=' + q
    try:
        html = fetch_text(search_url)
    except Exception:
        return search_url, ''
    m = re.search(r'href="(/mod_library/\d+-[^"#?]+)"', html)
    if not m:
        return search_url, ''
    page = urllib.parse.urljoin('https://koikatsucards.com', m.group(1))
    tg = ''
    try:
        ph = fetch_text(page)
        tm = re.search(r'href="(https?://t\.me/[^"]+)"', ph) or re.search(r'href="(tg://[^"]+)"', ph)
        if tm:
            tg = tm.group(1)
    except Exception:
        pass
    return page, tg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mods-dir', required=True)
    ap.add_argument('--cache-dir', required=True)
    ap.add_argument('--guid', required=True)
    ap.add_argument('--refresh', action='store_true')
    a = ap.parse_args()
    out = {'ok': False, 'guid': a.guid, 'message': ''}
    try:
        files = load_index(a.cache_dir, a.refresh)
        if not files:
            out['message'] = 'public index empty or unreachable'
            print(json.dumps(out)); return
        tail = a.guid.split('.', 1)[1] if '.' in a.guid else a.guid
        low = tail.lower()
        cands = [(u, n) for (u, n) in files if low in n.lower()]
        guid_low = a.guid.lower()
        cands.sort(key=lambda un: (0 if un[1].lower().startswith('[' + guid_low.split('.')[0].lower() + ']') else 1, len(un[1])))
        if not cands:
            out['message'] = 'not found in public Sideloader Modpack index'
            page, tg = fallback_lookup(a.guid)
            out['fallback_page'] = page
            out['fallback_tg'] = tg
            print(json.dumps(out)); return
        dl_dir = os.path.join(a.mods_dir, '_downloaded')
        os.makedirs(dl_dir, exist_ok=True)
        tried = 0
        for url, name in cands:
            tried += 1
            tmp = os.path.join(dl_dir, name + '.part')
            try:
                ok_dl = False
                for _attempt in range(3):
                    try:
                        req = urllib.request.Request(url, headers=UA)
                        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, 'wb') as f:
                            while True:
                                chunk = r.read(1 << 20)
                                if not chunk:
                                    break
                                f.write(chunk)
                        ok_dl = True
                        break
                    except Exception:
                        time.sleep(1.5)
                if not ok_dl:
                    try:
                        subprocess.run(['curl.exe', '-s', '-L', '-A', 'Mozilla/5.0', '-o', tmp, url], timeout=600, check=True)
                        ok_dl = os.path.exists(tmp) and os.path.getsize(tmp) > 0
                    except Exception:
                        ok_dl = False
                if not ok_dl:
                    out['message'] = 'download failed (urllib and curl)'
                    if os.path.exists(tmp):
                        os.remove(tmp)
                    continue
                if not zipfile.is_zipfile(tmp):
                    os.remove(tmp)
                    continue
                with zipfile.ZipFile(tmp) as zf:
                    g = manifest_guid(zf).lower()
                if g == guid_low or not g:
                    dst = os.path.join(dl_dir, name)
                    try:
                        if os.path.exists(dst):
                            os.remove(dst)
                        os.replace(tmp, dst)
                    except Exception:
                        shutil.copyfile(tmp, dst)
                        os.remove(tmp)
                    out['ok'] = True
                    out['file'] = dst
                    out['message'] = 'downloaded %s' % name
                    break
                else:
                    os.remove(tmp)
            except Exception as e:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
                out['message'] = 'download failed: %r' % (e,)
            if tried >= 5:
                break
        if not out['ok'] and not out['message']:
            out['message'] = 'candidates found but none matched the GUID'
    except Exception as e:
        out['message'] = 'error: %r' % (e,)
    print(json.dumps(out, ensure_ascii=True))

if __name__ == '__main__':
    main()
