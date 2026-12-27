
# -*- coding: utf-8 -*-
"""Fetch a file from the user's running Telegram Desktop (already logged in) via UI Automation.

Usage: python kk_tg_fetch.py --url https://t.me/CHANNEL/123 --term zzzcecilia --mods-dir <mods dir>
Prints one JSON line: {"ok": bool, "file": ..., "message": ...}
"""
import argparse, json, os, re, shutil, subprocess, sys, time

def find_channel_window(timeout=25):
    import uiautomation as auto
    deadline = time.time() + timeout
    while time.time() < deadline:
        root = auto.GetRootControl()
        cands = []
        for c in root.GetChildren():
            try:
                nm = c.Name or ''
                if c.ControlTypeName == 'WindowControl' and ('Archive' in nm or 'KK Archive' in nm):
                    cands.append(c)
            except Exception:
                pass
        if cands:
            return cands[0]
        time.sleep(0.5)
    return None

def get_messages_list(win):
    import uiautomation as auto
    lst = auto.ListControl(searchFromControl=win, Name='Messages')
    if lst.Exists(0, 0):
        return lst
    return None

def item_matches(name, term):
    low = (name or '').lower()
    return term.lower() in low and ('.zipmod' in low or '.zip' in low)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='')
    ap.add_argument('--term', required=True)
    ap.add_argument('--mods-dir', required=True)
    a = ap.parse_args()
    out = {'ok': False, 'message': ''}
    try:
        import uiautomation as auto
        # 1) open the channel post deep link so Telegram Desktop shows that channel
        if a.url:
            tg = a.url
            if 't.me/' in tg and not tg.startswith('tg://'):
                rest = tg.split('t.me/', 1)[1].strip('/')
                parts = rest.split('/')
                if len(parts) >= 2:
                    tg = 'tg://resolve?domain=%s&post=%s' % (parts[0], parts[1])
            try:
                os.startfile(tg)
            except Exception:
                subprocess.Popen(['cmd', '/C', 'start', '', tg])
            time.sleep(2.5)
        win = find_channel_window()
        if not win:
            out['message'] = 'Telegram channel window not found'
            print(json.dumps(out)); return
        try: win.SetActive()
        except Exception: pass
        time.sleep(0.5)
        # 2) search inside the channel
        auto.SendKeys('{Ctrl}f', waitTime=0.6)
        auto.SendKeys(a.term, waitTime=1.2)
        time.sleep(1.0)
        lst = get_messages_list(win)
        target = None
        if lst:
            deadline = time.time() + 15
            while time.time() < deadline and not target:
                try:
                    for it in lst.GetChildren():
                        nm = it.Name or ''
                        if item_matches(nm, a.term):
                            target = it; break
                except Exception:
                    pass
                if not target: time.sleep(0.6)
        if not target:
            out['message'] = 'no matching telegram message for term %r' % a.term
            print(json.dumps(out)); return
        nm = target.Name or ''
        # 3) click to start download (if not already downloaded)
        if 'Not downloaded' in nm:
            try: target.Click(simulateMove=True, waitTime=0.3)
            except Exception: pass
            time.sleep(2.5)
            try: nm = target.Name or nm
            except Exception: pass
            if 'Not downloaded' in nm:
                try: target.DoubleClick(simulateMove=True, waitTime=0.3)
                except Exception: pass
                time.sleep(2.0)
                try: nm = target.Name or nm
                except Exception: pass
        # 4) wait until the item reports Downloaded or the file appears in the Telegram download folder
        dl_root = os.path.join(os.environ.get('USERPROFILE', ''), 'Downloads', 'Telegram Desktop')
        def find_file():
            try:
                for dp, dn, fn in os.walk(dl_root):
                    for f in fn:
                        if a.term.lower() in f.lower() and f.lower().endswith(('.zipmod', '.zip')):
                            fp = os.path.join(dp, f)
                            if os.path.getsize(fp) > 0:
                                return fp
            except Exception:
                pass
            return None
        found = find_file()
        deadline = time.time() + 130
        while not found and time.time() < deadline:
            try: nm2 = target.Name or nm
            except Exception: nm2 = nm
            if 'Downloaded' in nm2:
                found = find_file()
                if not found:
                    time.sleep(1.0)
                    found = find_file()
                    if found: break
            elif 'Not downloaded' in nm2:
                try: target.Click(simulateMove=True, waitTime=0.3)
                except Exception: pass
            else:
                found = find_file()
            if not found:
                time.sleep(1.5)
        if not found:
            out['message'] = 'download did not start or finish (item: %s)' % nm[:120]
            print(json.dumps(out)); return
        dst_dir = os.path.join(a.mods_dir, '_downloaded')
        os.makedirs(dst_dir, exist_ok=True)
        dst = os.path.join(dst_dir, os.path.basename(found))
        if os.path.abspath(found) != os.path.abspath(dst):
            try:
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(found, dst)
            except Exception:
                try:
                    shutil.copyfile(found, dst)
                except Exception:
                    dst = found
        out['ok'] = True
        out['file'] = dst
        out['message'] = 'fetched from Telegram: %s' % os.path.basename(found)
    except Exception as e:
        out['message'] = 'error: %r' % (e,)
    print(json.dumps(out, ensure_ascii=True))

if __name__ == '__main__':
    main()
