import json
import hashlib
import re
import shutil
from pathlib import Path
from zipfile import ZipFile
from edapro import web, showcase

out = Path("dist")
out.mkdir(exist_ok=True)
retired_covers = ("chicken-rice.webp", "fried-rice.webp", "chicken-omelette.webp",
                  "rice-with-lentils.webp", "pasta-with-beans.webp", "potatoes-with-mushrooms.webp",
                  "buckwheat-with-vegetables.webp")
shutil.copytree("edapro/static", out / "static", dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(*retired_covers))
for name in retired_covers:
    (out / "static" / name).unlink(missing_ok=True)
for file in Path("pages").glob("*"):
    shutil.copy(file, out)
snapshot = json.loads((out/"offers.json").read_text(encoding="utf8"))
showcase.products = lambda: snapshot
with web.app_server(0) as server:
    initial = {"plan":server.plan,"result":web.calculate(server.database_path,server.plan,{})}
(out/"initial.json").write_text(json.dumps(initial), encoding="utf8")
with ZipFile(out/"backend.zip","w") as z:
    for file in Path("edapro").glob("*.py"):
        z.write(file)
for f in (out/"static").glob("*.js"):
    text = f.read_text(encoding="utf8").replace("/static/", "./static/")
    text = text.replace("await fetch(endpoint, options)", "await pagesRequest(endpoint, options)")
    text = text.replace('await fetch("/api/foodie/"', 'await pagesRequest("/api/foodie/"')
    f.write_text(text, encoding="utf8")
html = (out/"static/index.html").read_text(encoding="utf8").replace("/static/","./static/")
html = html.replace("<title>", '<link rel="icon" href="./static/icon-ui-chef-hat.webp"><script src="./bridge.js" defer></script><title>')
html = html.replace("Цены витрин без привязки к адресу.", "Снимок витрин от 12 декабря 2026 года без привязки к адресу. Онлайн-обновление отключено.")
html = html.replace("Снимок витрин</span>", "Цены на 12.12.2026</span>")
html = html.replace("Авторские рецепты в исходных порциях.", "Шаги приготовления доступны по ссылке на оригинал.")
# Update the entire browser dependency chain when a release changes.
digest = hashlib.sha256()
for asset in sorted(out.rglob("*")):
    if asset.is_file() and "runtime" not in asset.parts and asset.name != "index.html":
        digest.update(asset.read_bytes())
version = digest.hexdigest()[:14]
for name in ("bridge.js", "engine.js"):
    path = out/name
    script = path.read_text(encoding="utf8")
    for resource in ("engine.js", "backend.zip", "initial.json", "offers.json", "recipes.json"):
        script = script.replace(resource, resource + "?v=" + version)
    path.write_text(script, encoding="utf8")
html = re.sub(r'(?:src|href)="[^"]+\.(?:js|css)"', lambda m: m[0][:-1] + "?v=" + version + '"', html)
(out/"index.html").write_text(html, encoding="utf8")
(out/"static/index.html").unlink()
