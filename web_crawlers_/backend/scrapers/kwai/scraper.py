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
    return re.sub(r"[^a-z0-9._]", "", text.lower())


def _username_candidates(name: str) -> list:
    parts = name.strip().split()
    if not parts:
        return []

    base = _slugify(name.replace(" ", ""))
    candidates = [base]

    if len(parts) >= 2:
        first = _slugify(parts[0])
        last = _slugify(parts[-1])
        candidates += [
            f"{first}.{last}",
            f"{first}_{last}",
            f"{first}{last}",
            f"{last}.{first}",
            f"{last}{first}",
            first,
            last,
        ]

    seen, unique = set(), []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique[:3]  # Limite para manter task dentro do timeout


class KwaiScraper(BaseScraper):
    name = "kwai"
    supported_types = ["NAME", "EMAIL"]

    # Kwai responde melhor a User-Agents mobile
    USER_AGENTS = [
        "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    ]

    def _headers(self):
        return {
            "User-Agent": random.choice(self.USER_AGENTS),
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": "https://www.kwai.com/",
        }

    def _proxies(self):
        proxy = os.getenv("HTTP_PROXY")
        return {"http": proxy, "https": proxy} if proxy else None

    # ------------------------------------------------------------------
    # Busca via API pública do Kwai
    # ------------------------------------------------------------------
    def _fetch_profile_api(self, username: str) -> dict | None:
        """
        Kwai expoe dados do perfil via endpoint de API nao documentado
        que retorna JSON — mais confiavel que scraping de HTML.
        """
        api_url = f"https://www.kwai.com/rest/n/feed/profile/photolist?userId={username}&count=1"
        try:
            r = requests.get(
                api_url,
                headers=self._headers(),
                proxies=self._proxies(),
                timeout=6,
            )
            if r.status_code == 200:
                data = r.json()
                user = data.get("user") or data.get("userProfile") or {}
                if user:
                    return self._parse_api_user(user, username)
        except Exception as e:
            import logging

            logging.warning(f"Failed to fetch Kwai user data: {e}")
        return None

    def _parse_api_user(self, user: dict, username: str) -> dict:
        return {
            "source": "kwai",
            "username": user.get("kwaiId") or username,
            "display_name": user.get("name") or user.get("userName", ""),
            "bio": user.get("description") or user.get("userDescription", ""),
            "photo_url": user.get("headerUrl") or user.get("headUrl", ""),
            "followers": user.get("fanCount") or user.get("followerCount", 0),
            "following": user.get("followingCount", 0),
            "likes": user.get("likeCount", 0),
            "video_count": user.get("photoCount", 0),
            "verified": bool(user.get("verified") or user.get("isVerified")),
            "url": f"https://www.kwai.com/@{username}",
        }

    # ------------------------------------------------------------------
    # Busca via scraping de HTML do perfil
    # ------------------------------------------------------------------
    def _fetch_profile_html(self, username: str) -> dict | None:
        url = f"https://www.kwai.com/@{username}"
        try:
            r = requests.get(
                url,
                headers=self._headers(),
                proxies=self._proxies(),
                timeout=6,
                allow_redirects=True,
            )
            if r.status_code != 200:
                return None

            soup = BeautifulSoup(r.text, "html.parser")

            # Kwai injeta estado da aplicacao em __INITIAL_STATE__ ou similar
            for script in soup.find_all("script"):
                text = script.string or ""
                if "userProfile" in text or "fanCount" in text:
                    # Extrai o objeto JSON embutido no JS
                    match = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\});", text, re.S)
                    if match:
                        try:
                            data = json.loads(match.group(1))
                            user = data.get("userProfile", {}) or data.get("profile", {}).get(
                                "user", {}
                            )
                            if user:
                                return self._parse_api_user(user, username)
                        except json.JSONDecodeError:
                            pass

            # Fallback: Open Graph
            return self._parse_og(soup, url, username)

        except Exception as e:
            print(f"[KwaiScraper] Erro ao buscar @{username}: {e}")
            return None

    def _parse_og(self, soup: BeautifulSoup, profile_url: str, username: str) -> dict | None:
        title = soup.find("meta", property="og:title")
        description = soup.find("meta", property="og:description")
        image = soup.find("meta", property="og:image")

        if not title:
            return None

        return {
            "source": "kwai",
            "username": username,
            "display_name": (title.get("content") or "").split("|")[0].strip(),
            "bio": (description.get("content") or "") if description else "",
            "photo_url": (image.get("content") or "") if image else "",
            "followers": None,
            "following": None,
            "likes": None,
            "video_count": None,
            "verified": False,
            "url": profile_url,
        }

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
            print(f"[KwaiScraper-Playwright] Erro: {e}")
            return None

    async def _playwright_async(self, username: str) -> dict | None:
        url = f"https://www.kwai.com/@{username}"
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
                viewport={"width": 390, "height": 844},  # mobile viewport
            )
            await ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>false})"
            )
            page = await ctx.new_page()
            try:
                await page.goto(url, wait_until="networkidle", timeout=20000)
                html = await page.content()
                soup = BeautifulSoup(html, "html.parser")

                for script in soup.find_all("script"):
                    text = script.string or ""
                    match = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\});", text, re.S)
                    if match:
                        try:
                            data = json.loads(match.group(1))
                            user = data.get("userProfile", {}) or data.get("profile", {}).get(
                                "user", {}
                            )
                            if user:
                                return self._parse_api_user(user, username)
                        except json.JSONDecodeError:
                            pass

                return self._parse_og(soup, url, username)
            except Exception as e:
                print(f"[KwaiScraper-Playwright] Erro na pagina @{username}: {e}")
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
            query = query.split("@")[0]

        candidates = _username_candidates(query)
        print(f"[KwaiScraper] Candidatos para '{query}': {candidates}")

        found = []
        for username in candidates:
            if not username:
                continue

            # 1. Tenta API publica (mais eficiente)
            result = self._fetch_profile_api(username)

            # 2. Tenta scraping de HTML
            if result is None:
                result = self._fetch_profile_html(username)

            # 3. Playwright como ultimo recurso
            if result is None and PLAYWRIGHT_AVAILABLE:
                print(f"[KwaiScraper] Tentando Playwright para @{username}")
                result = self._fetch_profile_playwright(username)

            if result:
                print(f"[KwaiScraper] Perfil encontrado: @{result['username']}")
                found.append(result)
                if len(found) >= 3:
                    break

        if not found:
            search_url = f"https://www.kwai.com/search?keyword={query.replace(' ', '%20')}&tab=user"
            found.append(
                {
                    "source": "kwai",
                    "username": None,
                    "display_name": None,
                    "bio": None,
                    "photo_url": None,
                    "followers": None,
                    "following": None,
                    "url": search_url,
                    "note": "Perfil nao confirmado — verifique manualmente",
                }
            )

        return found
