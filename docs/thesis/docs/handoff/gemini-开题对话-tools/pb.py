import sqlite3, sys

def varint(b, i):
    r = 0; s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7f) << s; s += 7
        if not c & 0x80: return r, i

def parse(b):
    """Return list of (field, wiretype, value) or None if not valid protobuf."""
    out = []; i = 0; n = len(b)
    try:
        while i < n:
            key, i = varint(b, i)
            f, wt = key >> 3, key & 7
            if f == 0: return None
            if wt == 0:
                v, i = varint(b, i)
            elif wt == 1:
                v = b[i:i+8]; i += 8
            elif wt == 2:
                l, i = varint(b, i)
                if i + l > n: return None
                v = b[i:i+l]; i += l
            elif wt == 5:
                v = b[i:i+4]; i += 4
            else:
                return None
            out.append((f, wt, v))
        if i != n: return None
        return out
    except IndexError:
        return None

def dump(b, depth=0, path="", maxdepth=12):
    msgs = parse(b) if depth < maxdepth else None
    for f, wt, v in msgs or []:
        p = f"{path}.{f}"
        if wt == 2:
            sub = parse(v) if len(v) > 0 else None
            txt = None
            try:
                txt = v.decode("utf-8")
            except UnicodeDecodeError:
                pass
            if txt is not None and (sub is None or (len(txt) > 0 and sum(ch.isprintable() or ch in '\n\t' for ch in txt)/len(txt) > 0.95 and not all(x[0] < 30 for x in sub))):
                # prefer text if mostly printable
                if sub is not None and len(v) < 40 and not txt.isprintable():
                    print("  "*depth + f"{p} <msg>"); dump(v, depth+1, p); continue
                print("  "*depth + f"{p} STR({len(txt)}): {txt[:300]!r}")
            elif sub is not None:
                print("  "*depth + f"{p} <msg {len(v)}>")
                dump(v, depth+1, p)
            else:
                print("  "*depth + f"{p} BYTES({len(v)})")
        else:
            print("  "*depth + f"{p} wt{wt}={v if wt==0 else v.hex()}")

if __name__ == "__main__":
    db = sys.argv[1]; idx = int(sys.argv[2]); col = sys.argv[3] if len(sys.argv) > 3 else "step_payload"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    b = con.execute(f"select {col} from steps where idx=?", (idx,)).fetchone()[0]
    dump(b)
