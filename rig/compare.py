#!/usr/bin/env python3
"""Two versions of a chapter next to each other, on one scroll bar.

  compare.py OUT.html NAME=FOLDER NAME=FOLDER [NAME=FOLDER ...] [--title T] [--embed] [--quality 85] [--width 1000] [--gap 0]

Writes one HTML file to open in a browser. Pages are matched by file name (without its ending), so the folders can be the raw pages, a finished chapter
(RUN/out/CHAPTER), or two tries at the same pages. With more than two folders the page opens with all of them in
columns (key 4), and has a menu for each side for the other ways.

Three ways to look, on buttons and keys: 1 side by side, 2 a divider to drag over one picture, 3 one version at a time (hold the space bar, or press on
the picture, for the other). Left and right of one page always stand at the same height, also when their sizes differ. A page one side does not have yet is grey.

Without --embed the file points at the pictures where they lie: quick, and a reload shows pages made since. With --embed they are inside it as JPEG, one file to
take to a phone. The pictures are not uploaded anywhere."""
import argparse
import base64
import html
import io
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "manga-localize", "tools"))
import findpython  # noqa: E402
findpython.need()
from PIL import Image

KINDS = (".png", ".jpg", ".jpeg", ".webp")


def natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]


def pictures(folder):
    """{page name: path}"""
    return {os.path.splitext(f)[0]: os.path.join(os.path.abspath(folder), f) for f in sorted(os.listdir(folder), key=natural) if f.lower().endswith(KINDS) and not f.startswith(".")}


def address(path, embed, quality, page, width=1000):
    if not embed:
        return urllib.parse.quote(os.path.relpath(path, os.path.dirname(page)))
    b = io.BytesIO()
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
        im.save(b, "JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def build(out, versions, title="", embed=False, quality=85, gap=0, width=1000):
    """versions: [(name, folder)]. Returns the pages, in order: [{"name", "size", "src": [one for each version, or null]}]"""
    out = os.path.abspath(out)
    P = [pictures(d) for _, d in versions]
    names = sorted({n for p in P for n in p}, key=natural)
    if not names:
        raise ValueError("no pictures in " + ", ".join(d for _, d in versions))
    pages = []
    for n in names:
        with Image.open(next(p[n] for p in P if n in p)) as im:
            size = im.size
        # a page not made yet is still named where it will be, so that a reload finds it
        src = [address(p[n], embed, quality, out, width) if n in p else None if embed else urllib.parse.quote(os.path.relpath(os.path.join(os.path.abspath(d), n + ".png"), os.path.dirname(out)))
               for p, (_, d) in zip(P, versions)]
        pages.append({"name": n, "size": size, "src": src})
    data = json.dumps({"versions": [n for n, _ in versions], "pages": pages, "gap": gap}, ensure_ascii=False).replace("</", "<\\/")
    text = PAGE.replace("{{title}}", html.escape(title or " / ".join(n for n, _ in versions))).replace("{{data}}", data)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    return pages


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{title}}</title>
<style>
:root{--bar:46px} *{box-sizing:border-box} body{margin:0;background:#1b1c1f;color:#e8e8ea;font:14px/1.3 system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;min-height:var(--bar);display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;padding:6px 10px;background:#26282cf2;border-bottom:1px solid #3a3d43}
h1{font-size:14px;margin:0 6px 0 0;font-weight:600} .grow{flex:1}
button,select,input[type=number]{font:inherit;color:inherit;background:#34373d;border:1px solid #4a4e56;border-radius:6px;padding:5px 9px;min-height:32px}
button[aria-pressed=true]{background:#3f6fd8;border-color:#3f6fd8} button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #9dbcff}
label{display:flex;gap:6px;align-items:center} input[type=range]{width:110px} input[type=number]{width:64px}
main{margin:0 auto;position:relative} .row{display:flex;justify-content:center;position:relative}
.cell{position:relative;overflow:hidden;background:#4a4d53;flex:none} .cell img{position:absolute;inset:0;width:100%;height:100%;display:block;-webkit-user-drag:none;user-select:none}
.cell.none::after{content:attr(data-say);position:absolute;top:40%;left:0;right:0;text-align:center;color:#c9ccd2}
.no{position:absolute;left:4px;top:4px;z-index:2;font-size:11px;padding:1px 5px;border-radius:4px;background:#000a;color:#fff;opacity:0} .numbers .no{opacity:1}
.wipe .row .cell+.cell,.flip .row .cell+.cell{position:absolute;top:0}
.wipe .row .cell+.cell{clip-path:inset(0 0 0 var(--at,50%))} .flip .row .cell+.cell{visibility:hidden} .flip.other .row .cell+.cell{visibility:visible}
#line{display:none;position:fixed;top:0;bottom:0;width:30px;margin-left:-15px;z-index:4;cursor:ew-resize;touch-action:none} .wipe #line{display:block}
#line::before{content:"";position:absolute;left:14px;top:0;bottom:0;width:2px;background:#ff4d4d} #line::after{content:"\2194";position:absolute;left:0;top:50%;width:30px;height:30px;border-radius:50%;background:#ff4d4d;color:#fff;display:grid;place-items:center;font-size:18px}
#heads{display:none;flex:0 0 calc(100% + 20px);margin:0 -10px;text-align:center;font-weight:600} .all #heads{display:flex;justify-content:center;gap:6px} .all #a,.all #b{display:none}
.flip main{cursor:pointer} .short{display:none}
@media(max-width:700px){h1,#num,.long,.grow,#sizes{display:none} .short{display:inline}header{gap:5px;padding:5px} select{max-width:30vw} button,select,input[type=number]{padding:5px 7px} input[type=number]{width:52px}}
</style></head><body>
<header><h1>{{title}}</h1>
<select id="a" aria-label="Left"></select><select id="b" aria-label="Right"></select>
<button data-way="side">1<span class="long"> Side by side</span><span class="short"> Both</span></button><button data-way="wipe">2<span> Divider</span></button><button data-way="flip">3<span class="long"> One at a time</span><span class="short"> One</span></button><button data-way="all" id="all">4<span> All</span></button>
<label id="sizes">Size <input id="size" type="range" min="25" max="100" value="100"></label>
<label>Page <input id="page" type="number" min="1" value="1"> <span id="of"></span></label>
<button id="num" aria-pressed="false">Page names</button><span class="grow"></span><span id="now" aria-live="polite"></span><div id="heads"></div></header>
<main id="m"></main><div id="line" role="slider" aria-label="Divider" tabindex="0" aria-valuemin="0" aria-valuemax="100"></div>
<script id="data" type="application/json">{{data}}</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),$=i=>document.getElementById(i),B=document.body,M=$('m');
const keep=(k,v)=>{try{if(v===undefined)return localStorage.getItem('cmp-'+k);localStorage.setItem('cmp-'+k,v)}catch(e){return null}};
const many=D.versions.length>2,wayKey=many?'way3':'way';let way=keep(wayKey)||(many&&innerWidth>700?'all':'side'),A=0,Z=Math.min(1,D.versions.length-1),at=.5,rows=[],W=0,X=0,here=0;
for(const s of [$('a'),$('b')]) D.versions.forEach((n,i)=>s.add(new Option(n,i)));
$('a').value=A;$('b').value=Z;$('of').textContent='of '+D.pages.length;$('page').max=D.pages.length;
if(D.versions.length<2)$('b').hidden=true;if(!many)$('all').hidden=true;
for(const n of D.versions){const h=document.createElement('span');h.textContent=n;$('heads').append(h)}
const shown=()=>way==='all'?D.versions.map((_,i)=>i):[A,Z];
function cell(p,v){const c=document.createElement('div');c.className='cell';if(p.src[v]){const i=new Image();i.loading='lazy';i.decoding='async';i.alt=D.versions[v]+', '+p.name;i.src=p.src[v];
  i.onerror=()=>{i.remove();c.classList.add('none');c.dataset.say=D.versions[v]+': not made yet'};c.append(i)}else{c.classList.add('none');c.dataset.say=D.versions[v]+': not made yet'}return c}
function fill(){M.textContent='';rows=D.pages.map(p=>{const r=document.createElement('div');r.className='row';const t=document.createElement('span');t.className='no';t.textContent=p.name;r.append(...shown().map(v=>cell(p,v)));r.firstChild.append(t);M.append(r);return r});lay(true)}
// whole pixels for every page: with fractions a hairline shows between the pieces of a strip
function lay(fresh){const n=fresh||!rows.length?null:where();const full=document.documentElement.clientWidth,two=way==='side'||way==='all',k=two?shown().length:1,g=two?6:0,widest=Math.max(...D.pages.map(p=>p.size[0]));
  const w=Math.floor(Math.min(widest*(devicePixelRatio>1?1.3:1.6),two?(full-g*(k-1))/k:Math.min(full,1000))*$('size').value/100);W=w;X=two?0:Math.round((full-w)/2);
  rows.forEach((r,i)=>{const [a,b]=D.pages[i].size,h=Math.round(w*b/a);r.style.gap=g+'px';r.style.marginBottom=D.gap+'px';for(const c of r.querySelectorAll('.cell')){c.style.width=w+'px';c.style.height=h+'px'}if(!two)r.lastChild.style.left=X+'px';else r.lastChild.style.left=''});
  for(const h of $('heads').children)h.style.width=w+'px';B.classList.remove('side','wipe','flip','all');B.classList.add(way);document.querySelectorAll('[data-way]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.way===way));put(at);if(n)go(n[0],n[1])}
function where(){const y=$('m').getBoundingClientRect().top,t=document.querySelector('header').offsetHeight;for(let i=0;i<rows.length;i++){const r=rows[i].getBoundingClientRect();if(r.bottom>t+1)return[i,Math.max(0,(t-r.top)/(r.height||1))]}return[rows.length-1,0]}
function go(i,f=0){const r=rows[i];if(r)scrollTo(0,r.getBoundingClientRect().top+scrollY-document.querySelector('header').offsetHeight+r.offsetHeight*f)}
function put(v){at=Math.max(0,Math.min(1,v));B.style.setProperty('--at',at*100+'%');$('line').style.left=X+at*W+'px';$('line').setAttribute('aria-valuenow',Math.round(at*100))}
function name(){$('now').textContent=way==='flip'?D.versions[B.classList.contains('other')?Z:A]:''}
function set(w){const n=where(),re=(w==='all')!==(way==='all');way=w;keep(wayKey,w);B.classList.remove('other');re?fill():lay();go(n[0],n[1]);name()}
function other(on){if(way==='flip'){B.classList.toggle('other',on);name()}}
document.querySelectorAll('[data-way]').forEach(b=>b.onclick=()=>set(b.dataset.way));
$('a').onchange=e=>{const n=where();A=+e.target.value;fill();go(n[0],n[1]);name()};$('b').onchange=e=>{const n=where();Z=+e.target.value;fill();go(n[0],n[1]);name()};
$('size').oninput=()=>lay();$('page').onchange=e=>go(Math.max(0,Math.min(rows.length-1,e.target.value-1)));
$('num').onclick=()=>$('num').setAttribute('aria-pressed',B.classList.toggle('numbers'));
$('line').onpointerdown=e=>{$('line').setPointerCapture(e.pointerId);$('line').onpointermove=v=>put((v.clientX-X)/W)};$('line').onpointerup=()=>$('line').onpointermove=null;
M.onpointerdown=e=>{if(e.pointerType==='mouse')other(true)};addEventListener('pointerup',e=>{if(e.pointerType==='mouse')other(false)});M.onclick=e=>{if(e.pointerType&&e.pointerType!=='mouse')other(!B.classList.contains('other'))};
addEventListener('keydown',e=>{if(/INPUT|SELECT/.test(e.target.tagName)&&e.target.type!=='range')return;if('123'.includes(e.key)||e.key==='4'&&many)set(['side','wipe','flip','all'][e.key-1]);
  else if(e.key===' '&&way==='flip'){e.preventDefault();other(true)}else if(way==='wipe'&&/Arrow(Left|Right)/.test(e.key)){e.preventDefault();put(at+(e.key==='ArrowLeft'?-.03:.03))}
  else if(e.key==='j'||e.key==='k'){const n=where();go(Math.max(0,Math.min(rows.length-1,n[0]+(e.key==='j'?1:n[1]>.02?0:-1))))}});
addEventListener('keyup',e=>{if(e.key===' ')other(false)});
let tick;addEventListener('scroll',()=>{if(!tick)tick=requestAnimationFrame(()=>{tick=0;const i=where()[0];if(document.activeElement!==$('page'))$('page').value=i+1})},{passive:true});
let old=innerWidth;addEventListener('resize',()=>{if(innerWidth!==old){old=innerWidth;lay()}});
fill();name();
</script></body></html>
"""


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("out")
    a.add_argument("versions", nargs="+", metavar="NAME=FOLDER")
    a.add_argument("--title", default="")
    a.add_argument("--embed", action="store_true", help="put the pictures into the file")
    a.add_argument("--quality", type=int, default=85, help="JPEG quality with --embed")
    a.add_argument("--width", type=int, default=1000, help="with --embed, wider pictures are made this wide")
    a.add_argument("--gap", type=int, default=0, help="pixels between pages; 0 for a strip")
    a = a.parse_args()
    V = [v.split("=", 1) if "=" in v else (os.path.basename(os.path.normpath(v)), v) for v in a.versions]
    for n, d in V:
        if not os.path.isdir(d):
            sys.exit(f"{n}: no such folder: {d}")
    pages = build(a.out, V, a.title, a.embed, a.quality, a.gap, a.width)
    missing = [sum(p["src"][k] is None or not a.embed and not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(a.out)), urllib.parse.unquote(p["src"][k]))) for p in pages) for k in range(len(V))]
    print(f"{a.out}: {len(pages)} pages, " + ", ".join(f"{n}: {len(pages) - m}" for (n, _), m in zip(V, missing)) + f", {os.path.getsize(a.out) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
