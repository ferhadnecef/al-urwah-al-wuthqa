#!/usr/bin/env python3
import html as html_mod
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile

SRC_DIR = "/storage/emulated/0/Download/عروة_الوثقى_نص"
OUT_DATA = "/workspace/urwa-app/app/src/main/assets/data"
os.makedirs(OUT_DATA, exist_ok=True)

AR_DIAC = re.compile(r"[\u064B-\u065F\u0670\u0640]")

def norm_key(s: str) -> str:
    s = AR_DIAC.sub("", s or "")
    s = (s.replace("\u200c", "")
          .replace("ی", "ي")
          .replace("ک", "ك")
          .replace("گ", "ك")
          .replace("پ", "ب")
          .replace("أ", "ا")
          .replace("إ", "ا")
          .replace("آ", "ا")
          .replace("ة", "ه")
          .replace("ئ", "ي")
          .replace("ؤ", "و"))
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"يي$", "ي", s)
    return s.strip()

def to_arab_display(s: str) -> str:
    # Unify Persian kaf/yeh to standard Arabic for clean consistent display & search
    return (s or "").replace("ی", "ي").replace("ک", "ك").strip()

def strip_tags(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html_mod.unescape(s)

def get_epub_spine(z: zipfile.ZipFile):
    opf_name = None
    for n in z.namelist():
        if n.endswith(".opf"):
            opf_name = n
            break
    if not opf_name:
        return sorted([n for n in z.namelist() if n.endswith(".htm") or n.endswith(".html")]), None
    opf_dir = os.path.dirname(opf_name)
    root = ET.fromstring(z.read(opf_name))
    manifest = {}
    for item in root.iter():
        if item.tag.endswith("item"):
            manifest[item.attrib.get("id", "")] = item.attrib.get("href", "")
    spine = []
    for iref in root.iter():
        if iref.tag.endswith("itemref"):
            idref = iref.attrib.get("idref", "")
            href = manifest.get(idref, "")
            if href:
                full = os.path.normpath(os.path.join(opf_dir, href)).replace("\\", "/")
                spine.append(full)
    ncx_path = None
    for mid, href in manifest.items():
        if href.endswith(".ncx"):
            ncx_path = os.path.normpath(os.path.join(opf_dir, href)).replace("\\", "/")
            break
    return spine, ncx_path

def parse_ncx(z: zipfile.ZipFile, ncx_path: str):
    if not ncx_path or ncx_path not in z.namelist():
        return {}
    ncx_dir = os.path.dirname(ncx_path)
    root = ET.fromstring(z.read(ncx_path))
    file_titles = {}
    for np in root.iter():
        if np.tag.endswith("navPoint"):
            lbl = ""
            src = ""
            for ch in np:
                if ch.tag.endswith("navLabel"):
                    for t in ch.iter():
                        if t.tag.endswith("text") and t.text:
                            lbl = t.text.strip()
                elif ch.tag.endswith("content"):
                    src = ch.attrib.get("src", "").split("#")[0]
            if lbl and src:
                full = os.path.normpath(os.path.join(ncx_dir, src)).replace("\\", "/")
                file_titles.setdefault(full, []).append(to_arab_display(lbl))
    return file_titles

def clean_note_text(raw_div: str):
    txt = strip_tags(raw_div).strip()
    # Remove leading "1- 1. " or "1- "
    txt = re.sub(r"^\d+\s*-\s*(?:\d+\s*\.\s*)?", "", txt).strip()
    # Extract trailing (MarjaName) list
    names = []
    pm = re.search(r"(\([^()]+\)(?:\s*[،,]\s*\([^()]+\))*)\s*\.?\s*$", txt)
    if pm:
        candidate_block = pm.group(1)
        # Verify these look like scholar names (not Quranic verse / year / ref)
        parts = [p.strip() for p in re.findall(r"\(([^()]+)\)", candidate_block)]
        if parts and all(len(p) <= 60 and not re.search(r"^\d+$", p) for p in parts):
            for p in parts:
                for sub in re.split(r"\s*[،,]\s*", p):
                    sub = to_arab_display(sub)
                    if sub:
                        names.append(sub)
            txt = txt[:pm.start()].strip()
    return txt, names

VOL_SUBTITLES = {
    1: "الاجتهاد والتقليد · الطهارة",
    2: "الطهارة (المطهرات، النجاسات، الغسل، التيمم)",
    3: "أحكام الأموات · كتاب الصلاة (المقدمات)",
    4: "كتاب الصلاة (الأوقات، القبلة، اللباس، المكان)",
    5: "كتاب الصلاة (الأذان، القراءة، الركوع، السجود)",
    6: "كتاب الصلاة (التعقيب، الشكوك، صلاة الجمعة والعيدين)",
    7: "كتاب الصلاة (صلاة المسافر، القضاء، الاستئجار)",
    8: "كتاب الزكاة",
    9: "كتاب الخمس · كتاب الصوم",
    10: "كتاب الاعتكاف · كتاب الحج (المقدمات)",
    11: "كتاب الحج (المواقيت، الإحرام، الطواف)",
    12: "كتاب الحج (السعي، الوقوف، المناسك)",
    13: "كتاب الحج (التتمات) · كتاب التجارة",
    14: "كتاب المتاجر (الخيارات، الشروط، الربا)",
    15: "كتاب النكاح · الإجارة · الوصية والمواريث",
}

global_marja = {}  # norm_key -> {"k": norm, "d": display, "c": count}
meta_vols = []

def register_marja(display_name: str, count: int = 1):
    d = to_arab_display(display_name)
    k = norm_key(d)
    if not k:
        return None
    if k not in global_marja:
        global_marja[k] = {"k": k, "d": d, "c": 0}
    global_marja[k]["c"] += count
    return k

# 1) Volumes 1..5 from urwa/vol1..5.html
for vol in range(1, 6):
    path = os.path.join(SRC_DIR, "urwa", f"vol{vol}.html")
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    m = re.search(r'<script[^>]*id=["\']data["\'][^>]*>(.*?)</script>', raw, re.S)
    assert m, f"No data in vol{vol}.html"
    d = json.loads(m.group(1))
    pages = d["pg"]
    toc = []
    seen_toc = set()
    vol_marja = {}

    for pg in pages:
        pno = pg.get("p")
        # Normalize mk anchors: remove data-p if present (compact)
        for blk in pg.get("m", []):
            if "h" in blk:
                h_txt = strip_tags(blk["h"]).strip()
                if h_txt and len(h_txt) < 120 and h_txt not in seen_toc and not h_txt.startswith("("):
                    seen_toc.add(h_txt)
                    toc.append({"p": pno, "t": h_txt})
            for fld in ("t", "h"):
                if fld in blk and "<a " in blk[fld]:
                    blk[fld] = re.sub(r'<a class="mk"[^>]*data-n="([^"]+)"[^>]*>', r'<a class="mk" data-n="\1">', blk[fld])
        # Register marja from notes
        for num, arr in pg.get("n", {}).items():
            for item in arr:
                new_keys = []
                for nm in item.get("n", []):
                    k = register_marja(nm, 1)
                    if k:
                        new_keys.append(k)
                        vol_marja[k] = vol_marja.get(k, 0) + 1
                item["nk"] = new_keys

    # Also ensure names from d["names"] are registered
    for nm in d.get("names", []):
        k = norm_key(nm["d"])
        if k not in global_marja:
            global_marja[k] = {"k": k, "d": to_arab_display(nm["d"]), "c": nm.get("c", 0)}

    out_obj = {
        "vol": vol,
        "title": f"الجزء {vol}",
        "sub": VOL_SUBTITLES[vol],
        "toc": toc,
        "pg": pages,
    }
    with open(os.path.join(OUT_DATA, f"vol{vol}.js"), "w", encoding="utf-8") as out:
        out.write(f"window.__URWA_LOAD({vol},")
        json.dump(out_obj, out, ensure_ascii=False, separators=(",", ":"))
        out.write(");")

    meta_vols.append({
        "vol": vol,
        "pages": len(pages),
        "tocCount": len(toc),
        "sub": VOL_SUBTITLES[vol],
    })
    print(f"vol{vol} (HTML): {len(pages)} pages, {len(toc)} toc, {len(vol_marja)} maraji")

# 2) Volumes 6..15 from vol6..15.epub
for vol in range(6, 16):
    epub_path = os.path.join(SRC_DIR, f"vol{vol}.epub")
    with zipfile.ZipFile(epub_path) as z:
        spine, ncx_path = get_epub_spine(z)
        ncx_titles = parse_ncx(z, ncx_path)
        pages = []
        toc = []
        seen_toc = set()
        vol_marja = {}
        total_links = 0
        total_notes_matched = 0
        auto_p = 1

        for fn in spine:
            if fn not in z.namelist():
                continue
            c = z.read(fn).decode("utf-8", errors="ignore")
            body_m = re.search(r"<body[^>]*>(.*)</body>", c, re.S)
            if not body_m:
                continue
            body = body_m.group(1)

            # Split body at <hr class="contenthr"/> into main text and bottom notes
            parts = re.split(r"<hr[^>]*class=[\"']contenthr[\"'][^>]*/?>", body, maxsplit=1)
            main_html = parts[0]
            notes_html = parts[1] if len(parts) > 1 else ""

            # Skip empty / cover-only / image-only pages with no text
            plain_main = strip_tags(main_html).strip()
            if not plain_main:
                continue

            # Parse bottom notes
            notes_map = {}  # note_id -> (num, text, names)
            detected_page = None
            for nm in re.finditer(r'<div[^>]*id=["\']content_note_(\d+)_(\d+)["\'][^>]*>(.*?)</div>', notes_html, re.S):
                p_num = int(nm.group(1))
                n_num = nm.group(2)
                if detected_page is None:
                    detected_page = p_num
                ntxt, nnames = clean_note_text(nm.group(3))
                notes_map[f"content_note_{p_num}_{n_num}"] = (n_num, ntxt, nnames)

            pno = detected_page if detected_page is not None else auto_p
            auto_p = pno + 1

            # Extract headings & paragraphs in order
            m_blocks = []
            page_n = {}
            page_f = {}

            for bm in re.finditer(r"<(h[1-6]|p)\b[^>]*>(.*?)</\1>", main_html, re.S):
                tag = bm.group(1).lower()
                inner = bm.group(2)
                # Replace contentnotelink anchors with <a class="mk" data-n="...">
                def repl_link(am):
                    global total_links, total_notes_matched
                    total_links += 1
                    full_a = am.group(0)
                    href_m = re.search(r'href=["\']#([^"\']+)["\']', full_a)
                    nid = href_m.group(1) if href_m else ""
                    lbl_txt = strip_tags(am.group(1)).strip()
                    n_num = re.sub(r"[^\d]", "", lbl_txt) or str(total_links)
                    if nid in notes_map:
                        total_notes_matched += 1
                        _, ntxt, nnames = notes_map[nid]
                        n_num = notes_map[nid][0]
                        if nnames:
                            nkeys = []
                            for nm_str in nnames:
                                k = register_marja(nm_str, 1)
                                if k:
                                    nkeys.append(k)
                                    vol_marja[k] = vol_marja.get(k, 0) + 1
                            page_n.setdefault(n_num, []).append({
                                "t": ntxt,
                                "n": nnames,
                                "nk": nkeys,
                            })
                        else:
                            page_f[n_num] = ntxt
                    return f'<a class="mk" data-n="{n_num}">({n_num})</a>'

                processed = re.sub(r'<a\b[^>]*class=["\']contentnotelink["\'][^>]*>(.*?)</a>', repl_link, inner, flags=re.S)
                # Strip remaining tags except our <a class="mk"...>
                tokens = re.split(r'(<a class="mk" data-n="[^"]+">\([^)]+\)</a>)', processed)
                clean_parts = []
                for idx, tok in enumerate(tokens):
                    if idx % 2 == 1:
                        clean_parts.append(tok)
                    else:
                        clean_parts.append(strip_tags(tok))
                final_txt = "".join(clean_parts).strip()
                if not final_txt:
                    continue

                if tag.startswith("h"):
                    m_blocks.append({"h": final_txt})
                    plain_h = strip_tags(final_txt).strip()
                    if plain_h and plain_h not in seen_toc:
                        seen_toc.add(plain_h)
                        toc.append({"p": pno, "t": plain_h})
                else:
                    m_blocks.append({"t": final_txt})

            if not m_blocks:
                continue

            # Also check NCX titles if no h-tag caught it
            for nt in ncx_titles.get(fn, []):
                if nt and nt not in seen_toc:
                    seen_toc.add(nt)
                    toc.append({"p": pno, "t": nt})

            pg_obj = {"p": pno, "m": m_blocks}
            if page_n:
                pg_obj["n"] = page_n
            if page_f:
                pg_obj["f"] = page_f
            pages.append(pg_obj)

        out_obj = {
            "vol": vol,
            "title": f"الجزء {vol}",
            "sub": VOL_SUBTITLES[vol],
            "toc": toc,
            "pg": pages,
        }
        with open(os.path.join(OUT_DATA, f"vol{vol}.js"), "w", encoding="utf-8") as out:
            out.write(f"window.__URWA_LOAD({vol},")
            json.dump(out_obj, out, ensure_ascii=False, separators=(",", ":"))
            out.write(");")

        meta_vols.append({
            "vol": vol,
            "pages": len(pages),
            "tocCount": len(toc),
            "sub": VOL_SUBTITLES[vol],
        })
        print(f"vol{vol} (EPUB): {len(pages)} pages, {len(toc)} toc, links={total_links}, matched={total_notes_matched}, {len(vol_marja)} maraji")

# Write meta.js with sorted maraji (top/most frequent first, keeping >= 5 occurrences or in urwa)
maraji_list = sorted(
    [m for m in global_marja.values() if m["c"] >= 10],
    key=lambda x: (-x["c"], x["d"])
)
meta_obj = {
    "title": "العروة الوثقى والتعليقات عليها",
    "author": "السيد محمد كاظم الطباطبائي اليزدي",
    "vols": meta_vols,
    "maraji": maraji_list,
}
with open(os.path.join(OUT_DATA, "meta.js"), "w", encoding="utf-8") as out:
    out.write("window.__URWA_META=")
    json.dump(meta_obj, out, ensure_ascii=False, separators=(",", ":"))
    out.write(";")

total_sz = sum(os.path.getsize(os.path.join(OUT_DATA, f)) for f in os.listdir(OUT_DATA))
print(f"\nDONE! Total data size: {total_sz/1024/1024:.2f} MB | Unique maraji: {len(maraji_list)}")
