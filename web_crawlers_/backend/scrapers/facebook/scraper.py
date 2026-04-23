import os
import random
import re
import time
import unicodedata
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper

try:
    import asyncio

    from playwright.async_api import async_playwright

    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9.]", "", text.lower().replace(" ", "."))


class FacebookScraper(BaseScraper):
    """
    Scraper do Facebook usando DuckDuckGo HTML como proxy de busca.
    O DuckDuckGo indexa perfis publicos do Facebook e serve HTML puro
    sem exigir JavaScript — tecnica classica de OSINT para contornar
    o bloqueio direto do Facebook.
    """

    name = "facebook"
    supported_types = ["NAME", "EMAIL"]

    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    ]

    def _headers(self):
        return {
            "User-Agent": random.choice(self.USER_AGENTS),
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Connection": "keep-alive",
        }

    def _proxies(self):
        proxy = os.getenv("HTTP_PROXY")
        return {"http": proxy, "https": proxy} if proxy else None

    # ------------------------------------------------------------------
    # Extrai URL real do redirect do DuckDuckGo
    # ------------------------------------------------------------------
    def _clean_ddg_url(self, href: str) -> str:
        if href.startswith("//duckduckgo.com/l/"):
            match = re.search(r"uddg=([^&]+)", href)
            if match:
                return unquote(match.group(1))
        if href.startswith("http"):
            return href
        return ""

    # ------------------------------------------------------------------
    # Extrai contagem de seguidores/curtidas do snippet
    # ------------------------------------------------------------------
    def _extract_followers(self, text: str) -> int | None:
        patterns = [
            r"([\d,. ]+)\s*(?:mil\s+)?(?:seguidores?|followers?)",
            r"([\d,. ]+)\s*(?:mil\s+)?(?:curtidas?|likes?)",
        ]
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                raw = re.sub(r"[\s,.]", "", m.group(1))
                try:
                    val = int(raw)
                    if "mil" in text[max(0, m.start() - 5) : m.end()].lower():
                        val *= 1000
                    return val
                except ValueError:
                    pass
        return None

    # ------------------------------------------------------------------
    # Busca principal via DuckDuckGo HTML
    # ------------------------------------------------------------------
    def _search_duckduckgo(self, name: str) -> list:
        """
        Usa o DuckDuckGo versao HTML puro para encontrar perfis do
        Facebook indexados publicamente. Retorna lista de perfis.
        """
        query = f'site:facebook.com "{name}"'
        encoded = query.replace(" ", "+").replace('"', "%22")
        url = f"https://html.duckduckgo.com/html/?q={encoded}"

        try:
            r = requests.get(
                url,
                headers=self._headers(),
                proxies=self._proxies(),
                timeout=6,
            )

            # 202 = DuckDuckGo rate limit temporario — tenta uma vez apos delay
            if r.status_code == 202:
                print("[FacebookScraper] DuckDuckGo rate-limit (202), aguardando 3s...")
                time.sleep(3)
                r = requests.get(url, headers=self._headers(), proxies=self._proxies(), timeout=6)

            if r.status_code not in (200, 202):
                return []

            soup = BeautifulSoup(r.text, "html.parser")
            results = soup.select(".result")
            print(f"[FacebookScraper] DuckDuckGo retornou {len(results)} resultados")

            profiles = []
            for res in results:
                title_tag = res.select_one(".result__title a")
                snippet_tag = res.select_one(".result__snippet")

                if not title_tag:
                    continue

                href = self._clean_ddg_url(title_tag.get("href", ""))
                display = (
                    title_tag.get_text(strip=True)
                    .replace(" | Facebook", "")
                    .replace(" - Facebook", "")
                )
                snippet_txt = snippet_tag.get_text(strip=True) if snippet_tag else ""

                if "facebook.com" not in href:
                    continue

                # Pula paginas internas que nao sao perfis
                skip_paths = (
                    "/login",
                    "/watch",
                    "/groups",
                    "/marketplace",
                    "/events",
                    "/gaming",
                    "/pages/",
                    "/photo",
                )
                if any(p in href.lower() for p in skip_paths):
                    continue

                # Extrai slug da URL do Facebook
                slug_match = re.search(r"facebook\.com/([^/?#\n]+)", href)
                slug = slug_match.group(1) if slug_match else ""

                if not slug or not display:
                    continue

                profile = {
                    "source": "facebook",
                    "username": slug,
                    "display_name": display,
                    "bio": snippet_txt[:250],
                    "photo_url": "",
                    "followers": self._extract_followers(snippet_txt),
                    "url": href,
                    "found_via": "duckduckgo_index",
                }

                if not any(p["username"] == slug for p in profiles):
                    profiles.append(profile)
                    if len(profiles) >= 3:
                        break

            return profiles

        except Exception as e:
            print(f"[FacebookScraper] Erro no DuckDuckGo: {e}")
            return []

    # ------------------------------------------------------------------
    # Enriquecimento: tenta buscar foto via Playwright nos perfis achados
    # ------------------------------------------------------------------
    def _enrich_with_playwright(self, profiles: list) -> list:
        if not PLAYWRIGHT_AVAILABLE:
            return profiles
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(self._enrich_async(profiles))
        except Exception:
            return profiles

    async def _enrich_async(self, profiles: list) -> list:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            ctx = await browser.new_context(
                user_agent=self.USER_AGENTS[0],
                viewport={"width": 1280, "height": 800},
                locale="pt-BR",
            )
            await ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>false})"
            )
            for profile in profiles[:2]:  # Limita para nao demorar
                try:
                    page = await ctx.new_page()
                    await page.goto(profile["url"], wait_until="domcontentloaded", timeout=15000)
                    await page.wait_for_timeout(1500)

                    if "login" in page.url or "checkpoint" in page.url:
                        await page.close()
                        continue

                    html = await page.content()
                    soup = BeautifulSoup(html, "html.parser")
                    img = soup.find("meta", property="og:image")
                    if img and img.get("content"):
                        profile["photo_url"] = img["content"]
                    await page.close()
                except Exception as e:
                    import logging

                    logging.warning(f"Failed to extract Facebook profile photo: {e}")

            await ctx.close()
            await browser.close()
        return profiles

    # ------------------------------------------------------------------
    # Ponto de entrada
    # ------------------------------------------------------------------
    def search(self, intent: dict) -> list:
        query = intent["value"]

        if intent.get("type") == "EMAIL" and "@" in query:
            query = query.split("@")[0].replace(".", " ")

        print(f"[FacebookScraper] Buscando '{query}' via DuckDuckGo...")

        # 1. Busca via DuckDuckGo HTML (principal)
        found = self._search_duckduckgo(query)

        # 2. Enriquece com foto via Playwright (opcional)
        if found:
            found = self._enrich_with_playwright(found)

        # Fallback: link de busca direta no Facebook
        if not found:
            print("[FacebookScraper] Sem resultados indexados, retornando link de busca")
            search_url = f"https://www.facebook.com/search/people/?q={query.replace(' ', '%20')}"
            found.append(
                {
                    "source": "facebook",
                    "username": None,
                    "display_name": None,
                    "bio": None,
                    "photo_url": None,
                    "followers": None,
                    "url": search_url,
                    "found_via": "fallback",
                    "note": "Perfil nao encontrado no indice publico — verifique manualmente",
                }
            )

        return found
