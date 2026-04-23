import json
import os
import random
import re
import unicodedata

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
    return re.sub(r"[^a-z0-9-]", "", text.lower().replace(" ", "-"))


def _username_candidates(name: str) -> list:
    """
    LinkedIn usa o formato firstname-lastname (com hifens).
    Gera variações comuns de slug de perfil.
    """
    parts = name.strip().split()
    if not parts:
        return []

    slugged = [_slugify(p) for p in parts]
    first = slugged[0]
    last = slugged[-1] if len(slugged) > 1 else ""

    candidates = []
    if last:
        candidates += [
            f"{first}-{last}",
            f"{first[0]}-{last}",  # inicial-sobrenome (ex: j-silva)
            f"{first}.{last}",
            f"{first}{last}",
        ]
    candidates.append(first)

    seen, unique = set(), []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique[:3]  # Limite para manter task dentro do timeout


class LinkedInScraper(BaseScraper):
    name = "linkedin"
    supported_types = ["NAME", "EMAIL"]

    # LinkedIn é muito sensivel ao User-Agent — desktop Chrome tem melhor taxa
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
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "sec-fetch-dest": "document",
            "sec-fetch-mode": "navigate",
            "sec-fetch-site": "none",
            "sec-fetch-user": "?1",
        }

    def _proxies(self):
        proxy = os.getenv("HTTP_PROXY")
        return {"http": proxy, "https": proxy} if proxy else None

    # ------------------------------------------------------------------
    # Extrai dados do JSON-LD que o LinkedIn injeta em perfis publicos
    # ------------------------------------------------------------------
    def _parse_html(self, html: str, profile_url: str, username: str) -> dict | None:
        soup = BeautifulSoup(html, "html.parser")

        # LinkedIn injeta JSON-LD — pode ser @type direto ou dentro de @graph
        for script in soup.find_all("script", {"type": "application/ld+json"}):
            try:
                data = json.loads(script.string or "{}")

                # Formato 1: { "@type": "Person", ... }
                entries = []
                if isinstance(data, dict):
                    if data.get("@type") == "Person":
                        entries = [data]
                    elif data.get("@type") == "ProfilePage":
                        entries = [data.get("mainEntity", {})]
                    elif "@graph" in data:
                        entries = data["@graph"]

                for entry in entries:
                    if entry.get("@type") == "Person" and entry.get("name"):
                        return self._parse_jsonld(entry, profile_url, username)

            except (json.JSONDecodeError, AttributeError):
                continue

        # Fallback: meta tags Open Graph
        return self._parse_meta(soup, profile_url, username)

    def _parse_jsonld(self, person: dict, profile_url: str, username: str) -> dict:
        interactions = person.get("interactionStatistic", [])
        followers = 0
        for stat in interactions if isinstance(interactions, list) else []:
            if stat.get("interactionType") == "https://schema.org/FollowAction":
                followers = stat.get("userInteractionCount", 0)

        # jobTitle pode ser string ou lista
        job_title = person.get("jobTitle", "")
        if isinstance(job_title, list):
            job_title = " | ".join(job_title)

        return {
            "source": "linkedin",
            "username": username,
            "display_name": person.get("name", ""),
            "bio": person.get("description", ""),
            "headline": job_title,
            "location": person.get("address", {}).get("addressLocality", "")
            if isinstance(person.get("address"), dict)
            else "",
            "photo_url": person.get("image", {}).get("contentUrl", "")
            if isinstance(person.get("image"), dict)
            else person.get("image", ""),
            "followers": followers,
            "connections": person.get("numberOfConnections"),
            "url": profile_url,
        }

    def _parse_meta(self, soup: BeautifulSoup, profile_url: str, username: str) -> dict | None:
        title = soup.find("meta", property="og:title") or soup.find("title")
        description = soup.find("meta", property="og:description")
        image = soup.find("meta", property="og:image")

        # Se a pagina pedir login e nao tiver titulo util, descarta
        name_text = ""
        if title:
            name_text = title.get("content", "") if title.name == "meta" else title.get_text()
            name_text = name_text.split("|")[0].split("-")[0].strip()

        if not name_text or "linkedin" in name_text.lower():
            return None

        # Tenta extrair headline do description
        desc = (description.get("content") or "") if description else ""
        headline, bio = "", desc
        if " - " in desc:
            parts = desc.split(" - ", 1)
            headline = parts[0].strip()
            bio = parts[1].strip()

        return {
            "source": "linkedin",
            "username": username,
            "display_name": name_text,
            "bio": bio,
            "headline": headline,
            "location": "",
            "photo_url": (image.get("content") or "") if image else "",
            "followers": None,
            "connections": None,
            "url": profile_url,
        }

    # ------------------------------------------------------------------
    # Busca via requests
    # ------------------------------------------------------------------
    def _fetch_profile(self, username: str) -> dict | None:
        url = f"https://www.linkedin.com/in/{username}/"
        try:
            r = requests.get(
                url,
                headers=self._headers(),
                proxies=self._proxies(),
                timeout=6,
                allow_redirects=True,
            )

            if r.status_code == 404:
                return None

            if r.status_code == 200:
                result = self._parse_html(r.text, url, username)
                if result and result.get("display_name"):
                    return result

        except Exception as e:
            print(f"[LinkedInScraper] Erro ao buscar @{username}: {e}")

        return None

    # ------------------------------------------------------------------
    # Busca na pagina de resultados de pesquisa do LinkedIn
    # ------------------------------------------------------------------
    def _search_people(self, query: str) -> list:
        """
        Retorna lista de URLs de perfis encontrados na busca publica.
        LinkedIn bloqueia esta pagina com frequencia — retorna link de busca como fallback.
        """
        search_url = (
            f"https://www.linkedin.com/search/results/people/"
            f"?keywords={query.replace(' ', '%20')}&origin=GLOBAL_SEARCH_HEADER"
        )
        try:
            r = requests.get(
                search_url, headers=self._headers(), proxies=self._proxies(), timeout=6
            )
            if r.status_code != 200:
                return [search_url]

            soup = BeautifulSoup(r.text, "html.parser")
            profiles = []
            for a in soup.select("a[href*='/in/']"):
                href = a.get("href", "")
                match = re.search(r"/in/([\w-]+)", href)
                if match:
                    slug = match.group(1)
                    full = f"https://www.linkedin.com/in/{slug}/"
                    if full not in profiles:
                        profiles.append(full)
                        if len(profiles) >= 5:
                            break

            return profiles if profiles else [search_url]

        except Exception as e:
            print(f"[LinkedInScraper] Erro na busca: {e}")
            return [search_url]

    # ------------------------------------------------------------------
    # Playwright como ultimo recurso
    # ------------------------------------------------------------------
    def _fetch_profile_playwright(self, username: str) -> dict | None:
        if not PLAYWRIGHT_AVAILABLE:
            return None
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(self._playwright_async(username))
        except Exception as e:
            print(f"[LinkedInScraper-Playwright] Erro: {e}")
            return None

    async def _playwright_async(self, username: str) -> dict | None:
        url = f"https://www.linkedin.com/in/{username}/"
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
            page = await ctx.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                # Aguarda um pouco para JS renderizar
                await page.wait_for_timeout(2000)
                html = await page.content()
                result = self._parse_html(html, url, username)
                if result and result.get("display_name"):
                    return result
                return None
            except Exception as e:
                print(f"[LinkedInScraper-Playwright] Erro na pagina @{username}: {e}")
                return None
            finally:
                await page.close()
                await ctx.close()
                await browser.close()

    # ------------------------------------------------------------------
    # Ponto de entrada
    # ------------------------------------------------------------------
    def search(self, intent: dict) -> list:
        query = intent["value"]

        if intent.get("type") == "EMAIL" and "@" in query:
            query = query.split("@")[0].replace(".", " ")

        candidates = _username_candidates(query)
        print(f"[LinkedInScraper] Candidatos para '{query}': {candidates}")

        found = []

        # 1. Tenta perfis diretos pelos slugs candidatos
        for username in candidates:
            if not username:
                continue

            result = self._fetch_profile(username)

            if result is None and PLAYWRIGHT_AVAILABLE:
                print(f"[LinkedInScraper] Playwright para @{username}")
                result = self._fetch_profile_playwright(username)

            if result:
                print(f"[LinkedInScraper] Perfil encontrado: {result.get('display_name')}")
                found.append(result)
                if len(found) >= 3:
                    break

        # 2. Se nao encontrou nada via slug, retorna link de busca
        if not found:
            search_url = (
                f"https://www.linkedin.com/search/results/people/"
                f"?keywords={query.replace(' ', '%20')}"
            )
            found.append(
                {
                    "source": "linkedin",
                    "username": None,
                    "display_name": None,
                    "bio": None,
                    "headline": None,
                    "location": None,
                    "photo_url": None,
                    "followers": None,
                    "connections": None,
                    "url": search_url,
                    "note": "Perfil nao confirmado — LinkedIn exige login para dados completos",
                }
            )

        return found
