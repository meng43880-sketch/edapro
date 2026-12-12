import json
import shutil
from pathlib import Path
from zipfile import ZipFile
from edapro import web

out = Path("dist")
out.mkdir(exist_ok=True)
shutil.copytree("edapro/static", out / "static", dirs_exist_ok=True)
for file in Path("pages").glob("*"):
    shutil.copy(file, out)
with web.demo_server(0) as server:
    initial = {"plan":server.plan,"result":web.calculate(server.database_path,server.plan,{})}
(out/"initial.json").write_text(json.dumps(initial), encoding="utf8")
with ZipFile(out/"backend.zip","w") as z:
    for file in [*Path("edapro").glob("*.py"), *Path("data").glob("basket-*.json")]:
        z.write(file)
for f in (out/"static").glob("*.js"):
    text = f.read_text(encoding="utf8").replace("/static/", "./static/")
    text = text.replace("await fetch(endpoint, options)", "await pagesRequest(endpoint, options)")
    text = text.replace('await fetch("/api/foodie/"', 'await pagesRequest("/api/foodie/"')
    f.write_text(text, encoding="utf8")
html = (out/"static/index.html").read_text(encoding="utf8").replace("/static/","./static/")
html = html.replace("<title>", '<link rel="icon" href="./static/icon-ui-chef-hat.webp"><script src="./bridge.js" defer></script><title>')
html = html.replace("Цены витрин без привязки к адресу.", "Снимок витрин от 12 декабря 2026 года без привязки к адресу. Онлайн-обновление отключено.")
html = html.replace("Авторские рецепты в исходных порциях.", "Шаги приготовления доступны по ссылке на оригинал.")
(out/"index.html").write_text(html, encoding="utf8")
(out/"static/index.html").unlink()
