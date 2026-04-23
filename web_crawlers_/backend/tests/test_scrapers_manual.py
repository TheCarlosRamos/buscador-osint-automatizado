"""
Teste manual dos scrapers OSINT - roda contra endpoints reais (sem mock).
Util para verificar visualmente se cada scraper esta retornando dados.

Uso (a partir da pasta backend/):
    python tests/test_scrapers_manual.py tiktok   "Khaby Lame"
    python tests/test_scrapers_manual.py kwai     "Joao Silva"
    python tests/test_scrapers_manual.py linkedin "Bill Gates"
    python tests/test_scrapers_manual.py facebook "Cristiano Ronaldo"
    python tests/test_scrapers_manual.py all      "Charli DAmelio"
"""

import importlib
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

# Garante que os modulos do backend sejam encontrados
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# -- Helpers de cor no terminal -----------------------------------------------
def _c(text, code):
    return f"\033[{code}m{text}\033[0m"


def bold(t):
    return _c(t, "1")


def green(t):
    return _c(t, "32")


def yellow(t):
    return _c(t, "33")


def cyan(t):
    return _c(t, "36")


def red(t):
    return _c(t, "31")


SCRAPERS_MAP = {
    "tiktok": ("scrapers.tiktok.scraper", "TikTokScraper"),
    "kwai": ("scrapers.kwai.scraper", "KwaiScraper"),
    "linkedin": ("scrapers.linkedin.scraper", "LinkedInScraper"),
    "facebook": ("scrapers.facebook.scraper", "FacebookScraper"),
}


def _print_result(r: dict):
    print(f"    {cyan('URL:')}        {r.get('url', '-')}")

    if r.get("username"):
        print(f"    {cyan('Username:')}   @{r['username']}")
    if r.get("display_name"):
        print(f"    {cyan('Nome:')}       {r['display_name']}")
    if r.get("headline"):
        print(f"    {cyan('Headline:')}   {r['headline']}")
    if r.get("location"):
        print(f"    {cyan('Local:')}      {r['location']}")
    if r.get("bio"):
        bio = r["bio"][:120] + ("..." if len(r["bio"]) > 120 else "")
        print(f"    {cyan('Bio:')}        {bio}")
    if r.get("photo_url"):
        photo = r["photo_url"][:90]
        print(f"    {cyan('Foto:')}       {photo}")

    followers = r.get("followers")
    following = r.get("following")
    if followers is not None:
        seg_str = f"{followers:,}" if isinstance(followers, int) else str(followers)
        fol_str = (
            f"{following:,}"
            if isinstance(following, int)
            else (str(following) if following is not None else "-")
        )
        print(f"    {cyan('Seguidores:')} {seg_str}   {cyan('Seguindo:')} {fol_str}")
    if r.get("likes") is not None:
        print(
            f"    {cyan('Likes:')}      {r['likes']:,}   "
            f"{cyan('Videos:')} {r.get('video_count', '?')}"
        )

    if r.get("verified"):
        print(f"    {green('[VERIFICADO]')}")
    if r.get("private"):
        print(f"    {yellow('[CONTA PRIVADA]')}")
    if r.get("friends"):
        amigos = ", ".join(r["friends"][:5])
        print(f"    {cyan('Conexoes:')}   {amigos}")
    if r.get("note"):
        print(f"    {yellow('Nota:')}      {r['note']}")


def run(scraper_name: str, query: str):
    sep = "-" * 55
    print(bold(f"\n{sep}"))
    print(bold(f'  [BUSCANDO] {scraper_name.upper()} -> "{query}"'))
    print(bold(f"{sep}"))

    if scraper_name not in SCRAPERS_MAP:
        print(red(f"  Scraper '{scraper_name}' desconhecido."))
        return

    module_path, class_name = SCRAPERS_MAP[scraper_name]
    try:
        module = importlib.import_module(module_path)
        scraper = getattr(module, class_name)()
    except ModuleNotFoundError:
        print(yellow(f"  [{scraper_name.upper()}] ainda nao implementado."))
        return
    except Exception as e:
        print(red(f"  Erro ao carregar scraper: {e}"))
        return

    intent = {"type": "NAME", "value": query}
    t0 = time.time()
    results = scraper.search(intent)
    elapsed = time.time() - t0

    if results:
        print(green(f"\n  [OK] {len(results)} resultado(s) em {elapsed:.1f}s\n"))
        for i, r in enumerate(results, 1):
            print(bold(f"  [{i}]"))
            _print_result(r)
            print()
    else:
        print(yellow(f"\n  [VAZIO] Sem resultados ({elapsed:.1f}s)\n"))


def main():
    if len(sys.argv) < 3:
        print(bold("\nUso (rode a partir da pasta backend/):"))
        print('  python tests/test_scrapers_manual.py tiktok   "Khaby Lame"')
        print('  python tests/test_scrapers_manual.py kwai     "Joao Silva"')
        print('  python tests/test_scrapers_manual.py linkedin "Bill Gates"')
        print('  python tests/test_scrapers_manual.py facebook "Cristiano Ronaldo"')
        print('  python tests/test_scrapers_manual.py all      "Charli DAmelio"')
        sys.exit(1)

    scraper_arg = sys.argv[1].lower()
    query = sys.argv[2]

    if scraper_arg == "all":
        for name in SCRAPERS_MAP:
            run(name, query)
    else:
        run(scraper_arg, query)

    print()


if __name__ == "__main__":
    main()
