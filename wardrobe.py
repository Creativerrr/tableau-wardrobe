#!/usr/bin/env python3
"""wardrobe.py — give one Tableau dashboard several outfits and a switch between them.

CALL:  none (Python 3 standard library only; no other file is imported)
ADAPT: none
REUSE: none
NEW:   census (what carries colour on a dashboard, and what a theme can and cannot reach)
       and dress (one themed copy of the dashboard per theme file + a row of Go-to-Sheet
       buttons on every copy).

    python3 wardrobe.py census <workbook.twb|.twbx> --dash "<Dashboard>"
    python3 wardrobe.py dress  <workbook.twb|.twbx> --dash "<Dashboard>" --themes <dir> --out <new.twb|.twbx>
    python3 wardrobe.py check  --themes <dir>          (validate theme files only)

HOW IT WORKS (the whole construction, so you can do it by hand too — see BY-HAND.md):
  For every theme file it makes a COPY of the dashboard and a COPY of every worksheet on
  it (suffix " · <Theme>"), so each outfit owns its own colours. It repaints the copies'
  colour literals by ROLE (canvas, card, ink, muted, rule, accent..., low/mid/high), adds
  the few format rules a plain worksheet lacks (sheet background, text colour, gridlines),
  copies the dashboard's actions so filters keep working, and puts one Go-to-Sheet text
  button per theme at the top of every copy. Pressing a button goes to that outfit.
  Your original dashboard and worksheets are left exactly as they were.

  It never writes over its input. If it cannot dress the dashboard it exits non-zero,
  says why, and writes nothing.
"""
import argparse
import colorsys
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

ROLES = ("canvas", "card", "ink", "muted", "rule",
         "accent", "accent2", "accent3", "accent4", "low", "mid", "high")
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class Refuse(Exception):
    """The kit cannot dress this; the message says why. Nothing is written."""


# ----------------------------------------------------------------- colour helpers
def rgb(h):
    h = h.lstrip("#")[:6]
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def lum(h):
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def saturated(h):
    r, g, b = (c / 255.0 for c in rgb(h))
    _, l, s = colorsys.rgb_to_hls(r, g, b)
    return s > 0.35 and 0.15 < l < 0.85


def is_clear(v):
    """#rrggbb00 = fully transparent: leave it alone, it is not a colour anyone sees."""
    return len(v) == 9 and v.lower().endswith("00")


def text_role(h):
    if saturated(h):
        return "accent"
    return "ink" if lum(h) < 0.2 or lum(h) > 0.8 else "muted"


# ----------------------------------------------------------------- themes
def load_themes(d):
    if not os.path.isdir(d):
        raise Refuse("themes: %r is not a folder" % d)
    fs = sorted(f for f in os.listdir(d) if f.endswith(".json"))
    if len(fs) < 2:
        raise Refuse("themes: need at least two theme files in %r, found %d" % (d, len(fs)))
    out = []
    for f in fs:
        p = os.path.join(d, f)
        try:
            t = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            raise Refuse("theme %s: not valid JSON (%s)" % (f, e))
        roles = t.get("roles") if isinstance(t, dict) else None
        if not isinstance(roles, dict):
            raise Refuse("theme %s: needs a \"roles\" object" % f)
        missing = [r for r in ROLES if r not in roles]
        if missing:
            raise Refuse("theme %s: missing role(s) %s — every theme needs all of %s"
                         % (f, ", ".join(missing), ", ".join(ROLES)))
        bad = [r for r in ROLES if not HEX.match(str(roles[r]))]
        if bad:
            raise Refuse("theme %s: role(s) %s are not #rrggbb colours" % (f, ", ".join(bad)))
        name = str(t.get("name") or f[:-5]).strip()
        if not re.match(r"^[A-Za-z0-9 ]{1,24}$", name):
            raise Refuse("theme %s: name %r must be plain letters, digits, spaces" % (f, name))
        for a, b, need in (("ink", "canvas", 4.5), ("ink", "card", 4.5), ("muted", "card", 3.0)):
            c = contrast(roles[a], roles[b])
            if c < need:
                raise Refuse("theme %s: %s on %s reads at %.1f:1, needs %.1f:1 — the outfit "
                             "would be unreadable" % (f, a, b, c, need))
        out.append({"file": f, "name": name, "roles": {r: roles[r].lower() for r in ROLES}})
    names = [t["name"].lower() for t in out]
    if len(set(names)) != len(names):
        raise Refuse("themes: two theme files share a name: %s" % names)
    return out


# ----------------------------------------------------------------- workbook i/o
def read_workbook(path):
    if not os.path.isfile(path):
        raise Refuse("%s: no such file" % path)
    if path.lower().endswith(".twbx"):
        try:
            z = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise Refuse("%s: not a packaged workbook (not a zip)" % path)
        twbs = [n for n in z.namelist() if n.lower().endswith(".twb") and "/" not in n.strip("/")]
        if len(twbs) != 1:
            raise Refuse("%s: expected one .twb at the top of the package, found %s" % (path, twbs))
        text = z.read(twbs[0]).decode("utf-8")
        pkg = (z, twbs[0])
    else:
        try:
            text = open(path, encoding="utf-8", newline="").read()
        except UnicodeDecodeError:
            raise Refuse("%s: not a Tableau workbook (not UTF-8 text)" % path)
        pkg = None
    if "<workbook" not in text[:4000]:
        raise Refuse("%s: not a Tableau workbook (no <workbook> element)" % path)
    try:
        ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        raise Refuse("%s: not well-formed XML (%s)" % (path, e))
    return text, pkg


def write_workbook(out, text, pkg):
    d = os.path.dirname(os.path.abspath(out))
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    os.close(fd)
    try:
        if out.lower().endswith(".twbx"):
            if pkg is None:
                raise Refuse("--out is .twbx but the input is a .twb; write a .twb")
            z, inner = pkg
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as o:
                o.writestr(inner, text.encode("utf-8"))          # the workbook goes first
                for i in z.infolist():
                    if i.filename != inner:
                        o.writestr(i, z.read(i.filename))
        else:
            open(tmp, "w", encoding="utf-8", newline="").write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ----------------------------------------------------------------- xml text helpers
def esc(s):
    return s.replace("&", "&amp;").replace("'", "&apos;").replace("<", "&lt;").replace(">", "&gt;")


def unesc(s):
    return (s.replace("&apos;", "'").replace("&quot;", '"').replace("&lt;", "<")
            .replace("&gt;", ">").replace("&amp;", "&"))


def block(x, tag, name, extra=""):
    """(start, end) of the first <tag ... name='name' ...>...</tag> (tags that do not nest)."""
    rx = r"<%s\b(?=[^>]*%s)[^>]*?\bname='%s'[^>]*>" % (tag, extra, re.escape(esc(name)))
    m = re.search(rx, x)
    if not m:
        return None
    if x[m.end() - 2] == "/":
        return m.start(), m.end()
    e = x.find("</%s>" % tag, m.end())
    if e < 0:
        return None
    return m.start(), e + len("</%s>" % tag)


def names(x, tag):
    return [unesc(n) for n in re.findall(r"<%s\b[^>]*?\bname='([^']*)'" % tag, x)]


def guid(seed):
    h = hashlib.md5(("wardrobe:" + seed).encode("utf-8")).hexdigest().upper()
    return "{%s-%s-%s-%s-%s}" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:32])


# ----------------------------------------------------------------- the census / painter
class Painter:
    """Walks one block of XML, decides a role for every colour literal, and (when a theme is
    given) rewrites it. With theme=None it only records — that is the census."""

    def __init__(self, theme, where, log):
        self.t = theme["roles"] if theme else None
        self.where = where
        self.log = log

    def note(self, kind, old, role, reached=True, why=""):
        self.log.append({"where": self.where, "kind": kind, "colour": old, "role": role,
                         "reached": reached, "why": why})

    def pick(self, role, old):
        return self.t[role] if self.t else old

    def fmt(self, s, scope):
        """<format attr='A' ... value='#hex'> sites."""
        def sub(m):
            tag = m.group(0)
            a = re.search(r"\battr='([^']*)'", tag)
            v = re.search(r"\bvalue='(#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?)'", tag)
            if not a or not v:
                return tag
            attr, old = a.group(1), v.group(1)
            if is_clear(old):
                return tag
            if attr == "background-color":
                role = "canvas" if scope == "canvas" else "card"
            elif attr in ("border-color", "stroke-color", "tick-color", "whisker-stroke-color",
                          "band-color"):
                role = "rule"
            elif attr == "color":
                role = text_role(old)
            elif attr == "mark-color":
                role = "accent"
            elif attr in ("fill-above", "fill-below", "fill-color"):
                role = "card"
            elif attr == "halo-color":
                role = "canvas"
            else:
                self.note("format " + attr, old, None, False, "attribute this kit does not map")
                return tag
            self.note("format " + attr, old, role)
            new = self.pick(role, old[:7]) + (old[7:] if len(old) == 9 else "")
            return tag[:v.start(1)] + new + tag[v.end(1):]
        return re.sub(r"<format\b[^>]*>", sub, s)

    def runs(self, s, kind="text run"):
        def sub(m):
            old = m.group(2)
            role = text_role(old)
            self.note(kind, old, role)
            return m.group(1) + self.pick(role, old) + m.group(3)
        return re.sub(r"(fontcolor=')(#[0-9A-Fa-f]{6})(')", sub, s)

    def title_runs(self, s):
        """A title <run> with no fontcolor is drawn in Tableau's default dark grey whatever the
        sheet's text colour says (measured on Desktop 2026.2.2): give it the ink role."""
        def blk(m):
            def run(k):
                tag = k.group(0)
                if "fontcolor=" in tag:
                    return tag
                self.note("title run (no colour of its own)", "default", "ink")
                if not self.t:
                    return tag
                return tag[:4] + " fontcolor='%s'" % self.t["ink"] + tag[4:]
            return re.sub(r"<run\b[^>]*>", run, m.group(0))
        return re.sub(r"<title>.*?</title>", blk, s, flags=re.S)

    def ramps(self, s):
        """worksheet-level continuous colour: custom ramps and named palettes -> low/mid/high."""
        def sub_custom(m):
            enc = m.group(0)
            div = "ordered-diverging" in enc or "center=" in enc
            olds = re.findall(r"<color>(#[0-9A-Fa-f]{6})</color>", enc)
            self.note("colour ramp", ",".join(olds[:3]) + ("…" if len(olds) > 3 else ""),
                      "low/mid/high" if div else "low/high")
            if not self.t:
                return enc
            stops = [self.t["low"], self.t["mid"], self.t["high"]] if div else [self.t["low"], self.t["high"]]
            body = "".join("<color>%s</color>" % c for c in stops)
            return re.sub(r"(<color-palette\b[^>]*>).*?(</color-palette>)",
                          lambda k: k.group(1) + body + k.group(2), enc, flags=re.S)
        s = re.sub(r"<encoding attr='color'[^>]*type='custom-interpolated'[^>]*>.*?</encoding>",
                   sub_custom, s, flags=re.S)

        def sub_named(m):
            enc = m.group(0)
            pal = re.search(r"palette='([^']*)'", enc).group(1)
            mn = re.search(r"\bmin='([^']*)'", enc)
            div = ("diverging" in pal or "orange-blue" in pal or "red-green" in pal
                   or "red-blue" in pal or (mn is not None and mn.group(1).startswith("-")))
            self.note("colour ramp (Tableau palette %s)" % pal, pal, "low/mid/high" if div else "low/high")
            if not self.t:
                return enc
            stops = [self.t["low"], self.t["mid"], self.t["high"]] if div else [self.t["low"], self.t["high"]]
            head = re.sub(r"\s*palette='[^']*'", "", enc[:-2].rstrip())
            head = head.replace("type='interpolated'", "type='custom-interpolated'")
            ptype = "ordered-diverging" if div else "ordered-sequential"
            return (head + "><color-palette custom='true' name='' type='%s'>" % ptype
                    + "".join("<color>%s</color>" % c for c in stops) + "</color-palette></encoding>")
        return re.sub(r"<encoding attr='color'[^>]*palette='[^']*'[^>]*type='interpolated'[^>]*/>",
                      sub_named, s)


# ----------------------------------------------------------------- worksheet dressing
def table_style_insert(ws, rules):
    """Add style-rules to the worksheet's table-level <style> (create it after </view>)."""
    t0 = ws.find("<table>")
    if t0 < 0:
        t0 = ws.find("<table ")
    if t0 < 0:
        return ws, False
    v = ws.find("</view>", t0)
    if v < 0:
        return ws, False
    v += len("</view>")
    m = re.match(r"\s*<style>", ws[v:])
    if m:
        close = ws.find("</style>", v)
        return ws[:close] + rules + ws[close:], True
    m2 = re.match(r"\s*<style\s*/>", ws[v:])
    if m2:
        return ws[:v] + "<style>" + rules + "</style>" + ws[v + m2.end():], True
    return ws[:v] + "<style>" + rules + "</style>" + ws[v:], True


def has_rule(style_block, element, attr):
    for m in re.finditer(r"<style-rule element='%s'>(.*?)</style-rule>" % element, style_block, re.S):
        if re.search(r"<format attr='%s'(?![^>]*\b(?:field|id|scope|data-class)=)" % attr, m.group(1)):
            return True
    return False


def dress_worksheet(ws, theme, where, log):
    p = Painter(theme, where, log)
    # tooltips are drawn by Tableau on its own white box: keep their colours
    tips = []

    def hide(m):
        tips.append(m.group(0))
        return "\x00TIP%d\x00" % (len(tips) - 1)
    ws = re.sub(r"<customized-tooltip>.*?</customized-tooltip>", hide, ws, flags=re.S)
    if tips:
        log.append({"where": where, "kind": "tooltip", "colour": "", "role": None, "reached": False,
                    "why": "Tableau draws tooltips on its own white box; their text colours are kept so they stay readable"})
    ws = p.fmt(ws, "sheet")
    ws = p.runs(ws)
    ws = p.title_runs(ws)
    ws = p.ramps(ws)
    # marks with no colour of their own: Tableau would paint its default blue
    def pane(m):
        pb = m.group(0)
        enc = re.search(r"<encodings>.*?</encodings>", pb, re.S)
        if (enc and "<color " in enc.group(0)) or "attr='mark-color'" in pb:
            if enc and "<color " in enc.group(0):
                col = re.search(r"<color column='([^']*)'", enc.group(0))
                log.append({"where": where, "kind": "marks coloured by a field", "colour": "",
                            "role": None, "reached": None, "field": unesc(col.group(1)) if col else "",
                            "why": "see 'field colours'"})
            return pb
        cls = re.search(r"<mark class='([^']*)'", pb)
        cls = cls.group(1) if cls else "Automatic"
        textual = cls == "Text" or (cls == "Automatic" and enc is not None and "<text " in enc.group(0))
        role = "ink" if textual else "accent"
        log.append({"where": where, "kind": "marks (%s, no colour field)" % cls, "colour": "default",
                    "role": role, "reached": True, "why": ""})
        if not theme:
            return pb
        rule = "<style-rule element='mark'><format attr='mark-color' value='%s' /></style-rule>" % theme["roles"][role]
        if re.search(r"<style>\s*</style>|<style\s*/>", pb):
            return re.sub(r"<style>\s*</style>|<style\s*/>", "<style>" + rule + "</style>", pb, count=1)
        if "<style>" in pb:
            i = pb.rfind("</style>")
            return pb[:i] + rule + pb[i:]
        i = pb.rfind("</pane>")
        return pb[:i] + "<style>" + rule + "</style>" + pb[i:]
    ws = re.sub(r"<pane\b[^>]*[^/]>.*?</pane>", pane, ws, flags=re.S)
    # the format rules a plain worksheet does not carry
    if theme:
        r = theme["roles"]
        ts = re.search(r"</view>\s*<style>(.*?)</style>", ws, re.S)
        tsb = ts.group(1) if ts else ""
        add = ""
        if not has_rule(tsb, "table", "background-color"):
            add += "<style-rule element='table'><format attr='background-color' value='%s' /></style-rule>" % r["card"]
        if not has_rule(tsb, "worksheet", "color"):
            add += "<style-rule element='worksheet'><format attr='color' value='%s' /></style-rule>" % r["ink"]
        if not has_rule(tsb, "gridline", "stroke-color"):
            add += "<style-rule element='gridline'><format attr='stroke-color' value='%s' /></style-rule>" % r["rule"]
        if not has_rule(tsb, "zeroline", "stroke-color"):
            add += "<style-rule element='zeroline'><format attr='stroke-color' value='%s' /></style-rule>" % r["rule"]
        if "<mapsource" in ws:
            style = "dark" if lum(r["canvas"]) < 0.25 else "light"
            if has_rule(tsb, "map", "map-style"):
                ws = re.sub(r"(<style-rule element='map'>(?:(?!</style-rule>).)*?<format attr='map-style' value=')[^']*(')",
                            lambda k: k.group(1) + style + k.group(2), ws, count=1, flags=re.S)
            else:
                add += "<style-rule element='map'><format attr='map-style' value='%s' /></style-rule>" % style
        if add:
            ws, ok = table_style_insert(ws, add)
            if not ok:
                raise Refuse("%s: worksheet has no <table><view> — cannot add its background" % where)
    log.append({"where": where, "kind": "sheet background + text + gridlines", "colour": "default",
                "role": "card/ink/rule", "reached": True, "why": "added as worksheet format rules"})
    if "<mapsource" in ws:
        log.append({"where": where, "kind": "background map", "colour": "map tiles", "role": "light/dark",
                    "reached": True, "why": "only Tableau's light or dark map style; tile colours themselves cannot be themed"})
    for i, t in enumerate(tips):
        ws = ws.replace("\x00TIP%d\x00" % i, t)
    return ws


# ----------------------------------------------------------------- field colours (datasource level)
def field_colour_maps(x):
    """{(ds, column-instance) : (start, end) of its datasource-level palette <encoding>}"""
    out = {}
    for dm in re.finditer(r"<datasource\b[^>]*\bname='([^']*)'[^>]*>", x):
        if x[dm.end() - 2] == "/":
            continue
        e = x.find("</datasource>", dm.end())
        seg = x[dm.end():e]
        if "<connection" not in seg and "inline='true'" not in dm.group(0):
            continue
        for em in re.finditer(r"<encoding attr='color' field='(\[[^\]]+\])' type='palette'>.*?</encoding>", seg, re.S):
            out[(dm.group(1), em.group(1))] = (dm.end() + em.start(), dm.end() + em.end())
    return out


def plan_field_copies(x, sheet_blocks, log, dash):
    """Which nominal fields colour marks on these worksheets via a datasource-level colour map.
    Those maps are SHARED by every sheet in the workbook, so an outfit can only own its own
    colours through its own copy of the field."""
    maps = field_colour_maps(x)
    want = {}
    for w, b in sheet_blocks.items():
        for col in re.findall(r"<color column='\[([^\]]+)\]\.\[([^\]]+)\]'", b):
            ds, inst = col
            key = (ds, "[" + inst + "]")
            if key in maps:
                want.setdefault(key, set()).add(w)
            else:
                m = re.match(r"(\w+):(.+):(\w+)$", inst)
                kind = "measure or continuous field (worksheet ramp)" if m and m.group(3).startswith("q") else "field with Tableau's automatic colours"
                log.append({"where": w, "kind": "field colours", "colour": unesc(inst), "role": None,
                            "reached": bool(m is not None and m.group(3).startswith("q")
                                            and re.search(r"<encoding attr='color'[^>]*field='[^']*%s'" % re.escape("[" + inst + "]"), b)),
                            "why": kind})
    return {k: sorted(v) for k, v in want.items()}, maps


def column_xml(seg, col):
    return re.search(r"<column\b[^>]*\bname='\[%s\]'[^>]*?(?:/>|>.*?</column>)" % re.escape(col), seg, re.S)


def recolour_map(enc, theme, old_field, new_field):
    cyc = [theme["roles"][k] for k in ("accent", "accent2", "accent3", "accent4")]
    n = [0]

    def rep(k):
        c = cyc[n[0] % len(cyc)]
        n[0] += 1
        return "<map to='%s'>" % c
    return re.sub(r"<map to='#[0-9A-Fa-f]{6}'>", rep, enc).replace("field='%s'" % old_field, "field='%s'" % new_field, 1)


def copy_column_direct(x, ds, inst, theme, maps):
    """A field placed on Color by its own name (a group, a set, a plain column): duplicate the
    column itself under a new name — what Tableau's Duplicate does — with its own colour map."""
    col = inst[1:-1]
    dm = re.search(r"<datasource\b[^>]*\bname='%s'[^>]*>" % re.escape(ds), x)
    seg = x[dm.end():x.find("</datasource>", dm.end())]
    cm = column_xml(seg, col)
    if not cm:
        raise Refuse("colour field %s has no column definition in data source %s" % (inst, ds))
    slug = re.sub(r"[^a-z0-9]", "", theme["name"].lower())
    newcol = "%s__wardrobe_%s" % (col, slug)
    newinst = "[%s]" % newcol
    if ("name='%s'" % newinst) in seg:
        return x, newinst
    c = cm.group(0)
    c = c.replace("name='%s'" % inst, "name='%s'" % newinst, 1)
    if re.search(r"^<column\b[^>]*\bcaption='", c):
        c = re.sub(r"(^<column\b[^>]*?\bcaption=')([^']*)(')", lambda k: k.group(1) + k.group(2) + " · " + esc(theme["name"]) + k.group(3), c, count=1)
    else:
        c = c.replace("<column ", "<column caption='%s · %s' " % (esc(unesc(col)), esc(theme["name"])), 1)
    c = re.sub(r"\s*hidden='true'", "", c, count=1)
    s0, s1 = maps[(ds, inst)]
    newenc = recolour_map(x[s0:s1], theme, inst, newinst)
    x = x[:s1] + newenc + x[s1:]
    seg = x[dm.end():x.find("</datasource>", dm.end())]
    cm = column_xml(seg, col)
    cpos = dm.end() + cm.end()
    x = x[:cpos] + c + x[cpos:]
    return x, newinst


def make_field_copy(x, ds, inst, theme, maps):
    """Add a calc '<field> · <Theme>' = [field] with its own colour map. Returns (x, new_inst)."""
    m = re.match(r"\[(\w+):(.+):(\w+)\]$", inst)
    if not m:
        return copy_column_direct(x, ds, inst, theme, maps)
    deriv, col, suffix = m.groups()
    dm = re.search(r"<datasource\b[^>]*\bname='%s'[^>]*>" % re.escape(ds), x)
    de = x.find("</datasource>", dm.end())
    seg = x[dm.end():de]
    cm = re.search(r"<column\b[^>]*\bname='\[%s\]'[^>]*?(/>|>.*?</column>)" % re.escape(col), seg, re.S)
    slug = re.sub(r"[^a-z0-9]", "", theme["name"].lower())
    newcol = "%s__wardrobe_%s" % (col, slug)
    newinst = "[%s:%s:%s]" % (deriv, newcol, suffix)
    if newcol in seg:
        return x, newinst
    if cm:
        tag = re.match(r"<column\b[^>]*", cm.group(0)).group(0)
        cap = re.search(r"\bcaption='([^']*)'", tag)
        caption = (cap.group(1) if cap else col) + " · " + theme["name"]
        keep = " ".join("%s='%s'" % kv for kv in re.findall(r"\b(datatype|role|type)='([^']*)'", tag))
    else:
        caption = col + " · " + theme["name"]
        keep = "datatype='string' role='dimension' type='nominal'"
    newcolumn = ("<column caption='%s' %s name='[%s]'><calculation class='tableau' formula='[%s]' /></column>"
                 % (caption, keep, newcol, col))
    newci = ("<column-instance column='[%s]' derivation='%s' name='%s' pivot='key' type='nominal' />"
             % (newcol, "None" if deriv == "none" else deriv, newinst))
    s0, s1 = maps[(ds, inst)]
    enc = x[s0:s1]
    cyc = [theme["roles"][k] for k in ("accent", "accent2", "accent3", "accent4")]
    n = [0]

    def rep(k):
        c = cyc[n[0] % len(cyc)]
        n[0] += 1
        return "<map to='%s'>" % c
    newenc = re.sub(r"<map to='#[0-9A-Fa-f]{6}'>", rep, enc).replace("field='%s'" % inst, "field='%s'" % newinst, 1)
    # insert: column after the original column (or after the last column), instance after the
    # last column-instance, colour map right after the original map
    x = x[:s1] + newenc + x[s1:]
    seg = x[dm.end():x.find("</datasource>", dm.end())]
    lci = [mm.end() for mm in re.finditer(r"<column-instance\b[^>]*/>", seg)]
    if cm:
        cpos = dm.end() + seg.find(cm.group(0)) + len(cm.group(0))
    else:
        lc = [mm.end() for mm in re.finditer(r"</column>|<column\b[^>]*/>", seg)]
        if not lc:
            raise Refuse("datasource %s has no columns to sit a copy beside" % ds)
        cpos = dm.end() + lc[-1]
    if lci:
        ipos = dm.end() + lci[-1]
        if ipos < cpos:
            raise Refuse("datasource %s keeps columns after column-instances" % ds)
        x = x[:ipos] + newci + x[ipos:]
        x = x[:cpos] + newcolumn + x[cpos:]
    else:
        x = x[:cpos] + newcolumn + newci + x[cpos:]
    return x, newinst


def repoint_colour(ws, ds, inst, newinst, newcol_xml_ci, newcol_xml_col):
    """In one worksheet copy: the colour shelf reads the outfit's own field copy."""
    old = "[%s].%s" % (ds, inst)
    new = "[%s].%s" % (ds, newinst)
    ws = ws.replace("<color column='%s'" % old, "<color column='%s'" % new)
    dd = re.search(r"<datasource-dependencies datasource='%s'>" % re.escape(ds), ws)
    if dd:
        e = ws.find("</datasource-dependencies>", dd.end())
        ws = ws[:e] + newcol_xml_col + newcol_xml_ci + ws[e:]
    return ws


# ----------------------------------------------------------------- the switch
def button(target_uuid, caption, active, r, zid):
    bg, ink = (r["ink"], r["canvas"]) if active else (r["card"], r["muted"])
    return ("<zone fixed-size='104' h='4000' id='%d' is-fixed='true' type-v2='dashboard-object' w='9000' x='0' y='0'>"
            "<button action='tabdoc:goto-sheet window-id=&quot;%s&quot;' button-type='text'>"
            "<button-visual-state><caption>%s</caption><tooltip-text>Wear %s</tooltip-text>"
            "<button-caption-font-style fontcolor='%s' fontsize='10' /></button-visual-state></button>"
            "<zone-style><format attr='border-color' value='%s' /><format attr='border-style' value='solid' />"
            "<format attr='border-width' value='1' /><format attr='margin' value='4' />"
            "<format attr='background-color' value='%s' /></zone-style></zone>"
            % (zid, target_uuid, esc(caption), esc(caption), ink, r["rule"], bg))


def add_switch(db, themes, me, uuids):
    ids = [int(i) for i in re.findall(r"<zone\b[^>]*\bid='(\d+)'", db)]
    zid = max(ids + [0]) + 1
    r = me["roles"]
    btns = "".join(button(uuids[t["name"]], t["name"], t["name"] == me["name"], r, zid + 2 + i)
                   for i, t in enumerate(themes))
    zs = db.find("<zones>")
    if zs < 0:
        raise Refuse("dashboard has no <zones>")
    ze = db.find("</zones>", zs)
    zones = db[zs:ze]
    # tiled: the first vertical layout container gets a switch row as its first child
    vm = re.search(r"<zone\b[^>]*param='vert'[^>]*type-v2='layout-flow'[^>]*>|"
                   r"<zone\b[^>]*type-v2='layout-flow'[^>]*param='vert'[^>]*>", zones)
    if vm and not vm.group(0).endswith("/>"):
        row = ("<zone fixed-size='40' h='4000' id='%d' is-fixed='true' param='horz' type-v2='layout-flow' w='100000' x='0' y='0'>"
               "<zone h='4000' id='%d' type-v2='empty' w='50000' x='0' y='0' />%s</zone>"
               % (zid, zid + 1, btns))
        pos = zs + vm.end()
        return db[:pos] + row + db[pos:], "a row at the top of the dashboard's first vertical container"
    # otherwise: float the buttons in the top-right corner
    fl = ""
    n = len(themes)
    for i, t in enumerate(themes):
        b = button(uuids[t["name"]], t["name"], t["name"] == me["name"], r, zid + 2 + i)
        b = b.replace("x='0' y='0'", "x='%d' y='500'" % (100000 - (n - i) * 9500), 1)
        fl += b
    return db[:ze] + fl + db[ze:], "floating buttons in the top-right corner (no vertical container to hold a row)"


def ensure_manifest(x, flags):
    m = re.search(r"<document-format-change-manifest>(.*?)</document-format-change-manifest>", x, re.S)
    if not m:
        w = re.search(r"<workbook\b[^>]*>", x)
        return x[:w.end()] + "<document-format-change-manifest>%s</document-format-change-manifest>" % (
            "".join("<%s />" % f for f in flags)) + x[w.end():]
    have = m.group(1)
    add = "".join("<%s />" % f for f in flags if not re.search(r"[<.]%s\s*/>" % f, have))
    return x[:m.end(1)] + add + x[m.end(1):]


# ----------------------------------------------------------------- census
def find_dashboard(x, dash):
    """The dashboard's span; refuses a missing name or a story (census and dress share this)."""
    dspan = block(x, "dashboard", dash)
    real = [n for n, t in re.findall(r"<dashboard\b([^>]*)>", x) and
            [(unesc(re.search(r"\bname='([^']*)'", a).group(1)), a) for a in re.findall(r"<dashboard\b([^>]*)>", x)
             if re.search(r"\bname='", a)] if "type='storyboard'" not in t]
    if not dspan:
        raise Refuse("no dashboard %r (dashboards: %s)" % (dash, real))
    if "type='storyboard'" in x[dspan[0]:x.find(">", dspan[0])]:
        raise Refuse("%r is a story, not a dashboard — dress one of its dashboards instead (dashboards: %s)" % (dash, real))
    return dspan


def census(path, dash):
    x, _ = read_workbook(path)
    dspan = find_dashboard(x, dash)
    db = x[dspan[0]:dspan[1]]
    wsn = set(names(x, "worksheet"))
    sheets = sorted(set(unesc(n) for n in re.findall(r"<zone\b[^>]*?\bname='([^']*)'", db)) & wsn)
    log = []
    Painter(None, "dashboard", log).fmt(db, "zone")
    Painter(None, "dashboard", log).runs(db)
    Painter(None, "dashboard", log).title_runs(db)
    if not re.search(r"<style-rule element='table'>\s*<format attr='background-color'", db):
        log.append({"where": "dashboard", "kind": "dashboard background", "colour": "default white",
                    "role": "canvas", "reached": True, "why": "added as a dashboard format rule"})
    for kind, why in (("bitmap", "an image: its pixels cannot be recoloured by a theme"),
                      ("web", "a web page object: its colours belong to the page"),
                      ("extension", "a dashboard extension: draws itself")):
        for _ in re.findall(r"type-v2='%s'" % kind, db):
            log.append({"where": "dashboard", "kind": kind + " object", "colour": "", "role": None,
                        "reached": False, "why": why})
    for kind in ("filter", "color", "paramctrl", "highlighter", "size", "shape"):
        n = len(re.findall(r"type-v2='%s'" % kind, db))
        if n:
            log.append({"where": "dashboard", "kind": "%d %s card(s)" % (n, kind), "colour": "",
                        "role": "card/ink", "reached": True,
                        "why": "card ground from its zone; its text through dashboard format rules (check on screen)"})
    blocks_ = {}
    for w in sheets:
        s = block(x, "worksheet", w)
        blocks_[w] = x[s[0]:s[1]]
        dress_worksheet(blocks_[w], None, w, log)
    want, maps = plan_field_copies(x, blocks_, log, dash)
    verdict = "dress can write this dashboard"
    trial = {"name": "Trial", "roles": {r: "#808080" for r in ROLES}}
    try:
        xt = x
        for (ds, inst) in want:
            xt, _ = make_field_copy(xt, ds, inst, trial, field_colour_maps(xt))
    except Refuse as e:
        verdict = "dress would REFUSE: %s" % e
    for (ds, inst), ws_ in want.items():
        log.append({"where": ", ".join(ws_), "kind": "field colours", "colour": unesc(inst), "role": "accent…accent4",
                    "reached": True, "why": "the colour map lives in the data source and is shared by every sheet; "
                    "each outfit gets its own copy of the field with its own map"})
    reached = [r for r in log if r.get("reached") is True]
    not_reached = [r for r in log if r.get("reached") is False]
    reasons = {}
    for r in not_reached:
        reasons[r["kind"] + ": " + r["why"]] = reasons.get(r["kind"] + ": " + r["why"], 0) + 1
    return {"workbook": os.path.basename(path), "dashboard": dash, "worksheets": sheets,
            "carries_colour": log,
            "summary": {"dress": verdict, "sites": len(log), "a_theme_reaches": len(reached), "a_theme_cannot_reach": len(not_reached),
                        "cannot_reach_because": reasons,
                        "construction": "one copy of the dashboard and its worksheets per theme; Go-to-Sheet buttons switch"}}


# ----------------------------------------------------------------- dress
def dress(path, dash, theme_dir, out):
    if os.path.abspath(path) == os.path.abspath(out):
        raise Refuse("--out must be a NEW file, not the input")
    if os.path.exists(out):
        raise Refuse("--out %s already exists; pick a new name" % out)
    themes = load_themes(theme_dir)
    x, pkg = read_workbook(path)
    if out.lower().endswith(".twbx") != (pkg is not None):
        raise Refuse("--out must have the same kind as the input (.twb -> .twb, .twbx -> .twbx)")
    dspan = find_dashboard(x, dash)
    db0 = x[dspan[0]:dspan[1]]
    wsn = set(names(x, "worksheet"))
    allnames = wsn | set(names(x, "dashboard"))
    zone_names = set(unesc(n) for n in re.findall(r"<zone\b[^>]*?\bname='([^']*)'", db0))
    sheets = sorted(zone_names & wsn)
    if not sheets:
        raise Refuse("dashboard %r shows no worksheet" % dash)
    stories = zone_names - wsn - {""}
    stories = [n for n in stories if n in allnames]
    if stories:
        raise Refuse("dashboard %r embeds other dashboards/stories %s — not supported" % (dash, stories))
    for t in themes:
        for n in [dash] + sheets:
            if (n + " · " + t["name"]) in allnames:
                raise Refuse("%r already exists — was this workbook dressed before? Dress the original" % (n + " · " + t["name"]))
    sb = {}
    for w in sheets:
        s = block(x, "worksheet", w)
        sb[w] = x[s[0]:s[1]]
    dwin = block(x, "window", dash, "class='dashboard'")
    if not dwin:
        raise Refuse("dashboard %r has no window entry" % dash)
    dwin_text = x[dwin[0]:dwin[1]]
    wwins = {}
    for w in sheets:
        sp_ = block(x, "window", w, "class='worksheet'")
        wwins[w] = x[sp_[0]:sp_[1]] if sp_ else None
    acts = []
    am = re.search(r"<actions>(.*?)</actions>", x, re.S)
    if am:
        for a in re.finditer(r"<action\b[^>]*>.*?</action>", am.group(1), re.S):
            if re.search(r"<source\b[^>]*\bdashboard='%s'" % re.escape(esc(dash)), a.group(0)):
                acts.append(a.group(0))
    uuids = {t["name"]: guid(dash + " · " + t["name"] + "/window") for t in themes}
    log = []
    plan, maps = plan_field_copies(x, sb, [], dash)
    new_ws, new_db, new_win, new_act = [], [], [], []
    report = []
    for t in themes:
        sfx = " · " + t["name"]
        nm = {w: w + sfx for w in sheets}
        tlog = []
        # field copies first (they edit the datasource)
        copies = {}
        for (ds, inst), _ws in plan.items():
            x, newinst = make_field_copy(x, ds, inst, t, field_colour_maps(x))
            mi = re.match(r"\[\w+:(.+):\w+\]$", newinst)
            col = mi.group(1) if mi else newinst[1:-1]
            m = column_xml(x, col)
            ci = re.search(r"<column-instance\b[^>]*\bname='%s'[^>]*/>" % re.escape(newinst), x) if mi else None
            if not m:
                raise Refuse("internal: the copy of colour field %s did not land; nothing written" % inst)
            copies[(ds, inst)] = (newinst, m.group(0), ci.group(0) if ci else "")
            tlog.append({"where": ", ".join(_ws), "kind": "field colours", "colour": unesc(inst),
                         "role": "accent…accent4", "reached": True, "why": "own copy of the field"})
        for w in sheets:
            b = sb[w]
            b = re.sub(r"(<worksheet\b[^>]*?\bname=')[^']*(')", lambda k: k.group(1) + esc(nm[w]) + k.group(2), b, count=1)
            b = re.sub(r"<simple-id uuid='[^']*' />", "<simple-id uuid='%s' />" % guid(nm[w] + "/sheet"), b)
            b = dress_worksheet(b, t, nm[w], tlog)
            for (ds, inst), (ni, cx, cix) in copies.items():
                if w in plan[(ds, inst)]:
                    b = repoint_colour(b, ds, inst, ni, cix, cx)
            new_ws.append(b)
            if wwins[w]:
                wb = wwins[w]
            else:
                wb = "<window class='worksheet' name='%s'><simple-id uuid='%s' /></window>" % (esc(w), guid(w))
            wb = re.sub(r"(<window\b[^>]*?\bname=')[^']*(')", lambda k: k.group(1) + esc(nm[w]) + k.group(2), wb, count=1)
            if "hidden='true'" not in wb[:200]:
                wb = wb.replace("<window class='worksheet'", "<window class='worksheet' hidden='true'", 1)
            wb = re.sub(r"\s*maximized='true'", "", wb, count=1)
            wb = re.sub(r"<simple-id uuid='[^']*' />", "<simple-id uuid='%s' />" % guid(nm[w] + "/window"), wb)
            new_win.append(wb)
        # the dashboard copy
        d = db0
        d = re.sub(r"(<dashboard\b[^>]*?\bname=')[^']*(')", lambda k: k.group(1) + esc(dash + sfx) + k.group(2), d, count=1)
        d = re.sub(r"(<zone\b[^>]*?\bname=')([^']*)(')",
                   lambda k: k.group(1) + (esc(nm[unesc(k.group(2))]) if unesc(k.group(2)) in nm else k.group(2)) + k.group(3), d)
        for (ds, inst), (ni, _, _) in copies.items():
            d = d.replace("param='[%s].%s'" % (ds, inst), "param='[%s].%s'" % (ds, ni))
        d = re.sub(r"<simple-id uuid='[^']*' />", "<simple-id uuid='%s' />" % guid(dash + sfx + "/dashboard"), d)
        p = Painter(t, dash + sfx, tlog)
        d = p.fmt(d, "zone")
        d = p.runs(d)
        d = p.title_runs(d)
        r = t["roles"]
        rules = ("<style-rule element='table'><format attr='background-color' value='%s' /></style-rule>"
                 "<style-rule element='dash-title'><format attr='color' value='%s' /></style-rule>"
                 "<style-rule element='dash-text'><format attr='color' value='%s' /></style-rule>"
                 "<style-rule element='quick-filter'><format attr='color' value='%s' /><format attr='background-color' value='%s' /></style-rule>"
                 "<style-rule element='quick-filter-title'><format attr='color' value='%s' /></style-rule>"
                 "<style-rule element='legend'><format attr='color' value='%s' /><format attr='background-color' value='%s' /></style-rule>"
                 "<style-rule element='legend-title'><format attr='color' value='%s' /></style-rule>"
                 "<style-rule element='parameter-ctrl'><format attr='color' value='%s' /><format attr='background-color' value='%s' /></style-rule>"
                 % (r["canvas"], r["ink"], r["ink"], r["ink"], r["card"], r["ink"], r["ink"], r["card"],
                    r["ink"], r["ink"], r["card"]))
        # drop rules we are about to set, keep the rest
        def strip_rule(sty):
            for el in ("table", "dash-title", "dash-text", "quick-filter", "quick-filter-title",
                       "legend", "legend-title", "parameter-ctrl"):
                sty = re.sub(r"<style-rule element='%s'>.*?</style-rule>" % el, "", sty, flags=re.S)
            return sty
        sm = re.search(r"(<dashboard\b[^>]*>(?:(?!<zones>).)*?)<style>(.*?)</style>", d, re.S)
        sm2 = re.search(r"<dashboard\b[^>]*>(?:(?!<zones>).)*?<style\s*/>", d, re.S)
        if sm:
            d = d[:sm.start(2)] + strip_rule(sm.group(2)) + rules + d[sm.end(2):]
        elif sm2:
            d = d[:sm2.end()].rstrip("/>").rstrip() + ">" + rules + "</style>" + d[sm2.end():]
            d = re.sub(r"<style\s*>", "<style>", d, count=1)
        else:
            sz = re.search(r"<size\b", d)
            lo = re.search(r"</layout-options>", d)
            pos = lo.end() if lo and (not sz or lo.end() < sz.start()) else (sz.start() if sz else None)
            if pos is None:
                hd = re.match(r"<dashboard\b[^>]*>", d)
                pos = hd.end()
            d = d[:pos] + "<style>" + rules + "</style>" + d[pos:]
        tlog.append({"where": dash + sfx, "kind": "dashboard background, title, filter and legend text",
                     "colour": "", "role": "canvas/ink/card", "reached": True, "why": "dashboard format rules"})
        d, how = add_switch(d, themes, t, uuids)
        new_db.append(d)
        # its window
        wbx = dwin_text
        wbx = re.sub(r"(<window\b[^>]*?\bname=')[^']*(')", lambda k: k.group(1) + esc(dash + sfx) + k.group(2), wbx, count=1)
        wbx = re.sub(r"\s*maximized='true'", "", wbx, count=1)
        wbx = re.sub(r"(<viewpoint\b[^>]*?\bname=')([^']*)(')",
                     lambda k: k.group(1) + (esc(nm[unesc(k.group(2))]) if unesc(k.group(2)) in nm else k.group(2)) + k.group(3), wbx)
        if "<simple-id" in wbx:
            wbx = re.sub(r"<simple-id uuid='[^']*' />", "<simple-id uuid='%s' />" % uuids[t["name"]], wbx)
        else:
            wbx = wbx.replace("</window>", "<simple-id uuid='%s' /></window>" % uuids[t["name"]])
        new_win.append(wbx)
        # its actions
        for a in acts:
            na = a
            na = re.sub(r"(<action\b[^>]*?\bname='\[)([^\]_]*)_?[^\]]*(\]')",
                        lambda k: k.group(1) + k.group(2) + "_" + hashlib.md5((a + sfx).encode()).hexdigest().upper() + k.group(3), na, count=1)
            na = re.sub(r"(<action\b[^>]*?\bcaption=')([^']*)(')", lambda k: k.group(1) + k.group(2) + esc(sfx) + k.group(3), na, count=1)
            na = na.replace("dashboard='%s'" % esc(dash), "dashboard='%s'" % esc(dash + sfx))
            na = na.replace("<param name='target' value='%s' />" % esc(dash), "<param name='target' value='%s' />" % esc(dash + sfx))
            for w in sheets:
                na = na.replace("worksheet='%s'" % esc(w), "worksheet='%s'" % esc(nm[w]))
                na = na.replace("<exclude-sheet name='%s'" % esc(w), "<exclude-sheet name='%s'" % esc(nm[w]))

            def exc(k):
                v = [nm.get(s, s) for s in unesc(k.group(2)).split(",")]
                return k.group(1) + esc(",".join(v)) + k.group(3)
            na = re.sub(r"(<param name='exclude' value=')([^']*)(')", exc, na)
            q = urllib.parse.quote(dash, safe="")
            na = na.replace("tsl:%s?" % q, "tsl:%s?" % urllib.parse.quote(dash + sfx, safe=""))
            new_act.append(na)
        report.append({"theme": t["name"], "file": t["file"], "dashboard": dash + sfx,
                       "worksheets": [nm[w] for w in sheets], "actions_copied": len(acts),
                       "switch": how, "sites": len(tlog),
                       "not_reached": sorted(set(r_["kind"] + ": " + r_["why"] for r_ in tlog if r_.get("reached") is False))})
        log += tlog
    # splice everything in
    if "</worksheets>" not in x or "</dashboards>" not in x or "</windows>" not in x:
        raise Refuse("workbook lacks a <worksheets>, <dashboards> or <windows> section")
    x = x.replace("</worksheets>", "".join(new_ws) + "</worksheets>", 1)
    x = x.replace("</dashboards>", "".join(new_db) + "</dashboards>", 1)
    x = x.replace("</windows>", "".join(new_win) + "</windows>", 1)
    if new_act:
        if "</actions>" in x:
            # plain <action>s come before nav/parameter actions inside <actions>
            a0 = x.find("<actions>")
            a1 = x.find("</actions>", a0)
            last = x.rfind("</action>", a0, a1)
            pos = last + len("</action>") if last > 0 else a0 + len("<actions>")
            x = x[:pos] + "".join(new_act) + x[pos:]
        else:
            x = x.replace("<worksheets>", "<actions>" + "".join(new_act) + "</actions><worksheets>", 1)
    flags = ["AccessibleZoneTabOrder", "BasicButtonObject", "BasicButtonObjectTextSupport", "NavigationAction"]
    if any("<mapsource" in w for w in sb.values()):
        flags.append("MapboxVectorStylesAndLayers")
    x = ensure_manifest(x, flags)
    # check before writing: well-formed, every dashboard's sheets exist, every button has a target
    try:
        ET.fromstring(x.encode("utf-8"))
    except ET.ParseError as e:
        raise Refuse("internal: the dressed workbook is not well-formed XML (%s); nothing written" % e)
    wsn2 = set(names(x, "worksheet"))
    for t in themes:
        sp = block(x, "dashboard", dash + " · " + t["name"])
        if not sp:
            raise Refuse("internal: outfit %s did not land; nothing written" % t["name"])
        dd = x[sp[0]:sp[1]]
        for n in set(unesc(n) for n in re.findall(r"<zone\b[^>]*?\bname='([^']*)'", dd)):
            if n not in wsn2:
                raise Refuse("internal: outfit %s names a sheet %r that does not exist; nothing written" % (t["name"], n))
        for u in re.findall(r"window-id=&quot;(\{[^&]*\})&quot;", dd):
            if "<simple-id uuid='%s' />" % u not in x:
                raise Refuse("internal: a switch button targets no window; nothing written")
    write_workbook(out, x, pkg)
    return {"input": os.path.basename(path), "output": os.path.basename(out), "dashboard": dash,
            "themes": [t["name"] for t in themes], "outfits": report,
            "not_reached": sorted(set(r_["kind"] + ": " + r_["why"] for r_ in log if r_.get("reached") is False)),
            "next": "open %s in Tableau Desktop, go to '%s · %s', and press the buttons at the top"
                    % (os.path.basename(out), dash, themes[0]["name"])}


# ----------------------------------------------------------------- cli
def main(argv=None):
    ap = argparse.ArgumentParser(prog="wardrobe.py", description=__doc__.split("\n\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("census", help="what carries colour on a dashboard, and what a theme can reach")
    c.add_argument("workbook")
    c.add_argument("--dash", required=True)
    d = sp.add_parser("dress", help="write a NEW workbook with one themed copy of the dashboard per theme")
    d.add_argument("workbook")
    d.add_argument("--dash", required=True)
    d.add_argument("--themes", required=True)
    d.add_argument("--out", required=True)
    k = sp.add_parser("check", help="validate a folder of theme files")
    k.add_argument("--themes", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "census":
            res = census(a.workbook, a.dash)
        elif a.cmd == "check":
            ts = load_themes(a.themes)
            res = {"themes": [{"name": t["name"], "file": t["file"],
                               "ink_on_canvas": round(contrast(t["roles"]["ink"], t["roles"]["canvas"]), 1),
                               "ink_on_card": round(contrast(t["roles"]["ink"], t["roles"]["card"]), 1)} for t in ts]}
        else:
            res = dress(a.workbook, a.dash, a.themes, a.out)
    except Refuse as e:
        print("wardrobe: REFUSED — %s" % e, file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
