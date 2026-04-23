import json
import os
import random
import re
import unicodedata

import requests
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper

# Playwright opcional
try:
    import asyncio

    from playwright.async_api import async_playwright

    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


def _slugify(text: str) -> str:
    """Remove acentos e caracteres especiais para gerar possíveis usernames."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9._]", "", text.lower())
    return text


def _username_candidates(name: str) -> list:
    """Gera variações de username a partir de um nome completo."""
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

    # Deduplicar mantendo ordem
    seen = set()
    unique = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique[:3]  # Limite para manter task dentro do timeout


class TikTokScraper(BaseScraper):
    name = "tiktok"
    supported_types = ["NAME", "EMAIL"]

    USER_AGENTS = [
        # Desktop
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        # Mobile – TikTok retorna mais dados públicos para mobile UA
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
    ]

    def _headers(self):
        return {
            "User-Agent": random.choice(self.USER_AGENTS),
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": "https://www.tiktok.com/",
            "sec-fetch-dest": "document",
            "sec-fetch-mode": "navigate",
            "sec-fetch-site": "none",
        }

    def _proxies(self):
        proxy = os.getenv("HTTP_PROXY")
        return {"http": proxy, "https": proxy} if proxy else None

    # ------------------------------------------------------------------
    # Busca do perfil via requests (extrai JSON embutido na página)
    # ------------------------------------------------------------------
    def _fetch_profile(self, username: str) -> dict | None:
        url = f"https://www.tiktok.com/@{username}"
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

            # TikTok injeta os dados do perfil num <script> específico
            script_tag = soup.find("script", {"id": "__UNIVERSAL_DATA_FOR_REHYDRATION__"})
            if script_tag:
                try:
                    data = json.loads(script_tag.string or "{}")
                    user_info = (
                        data.get("__DEFAULT_SCOPE__", {})
                        .get("webapp.user-detail", {})
                        .get("userInfo", {})
                    )
                    if user_info:
                        return self._parse_user_info(user_info, url)
                except (json.JSONDecodeError, AttributeError):
                    pass

            # Fallback: tenta extrair meta tags Open Graph
            og = self._parse_og(soup, url, username)
            if og:
                return og

        except Exception as e:
            print(f"[TikTokScraper] Erro ao buscar @{username}: {e}")

        return None

    def _parse_user_info(self, user_info: dict, profile_url: str) -> dict:
        user = user_info.get("user", {})
        stats = user_info.get("stats", {})
        return {
            "source": "tiktok",
            "username": user.get("uniqueId", ""),
            "display_name": user.get("nickname", ""),
            "bio": user.get("signature", ""),
            "photo_url": user.get("avatarLarger") or user.get("avatarMedium", ""),
            "followers": stats.get("followerCount", 0),
            "following": stats.get("followingCount", 0),
            "likes": stats.get("heartCount", 0),
            "video_count": stats.get("videoCount", 0),
            "verified": user.get("verified", False),
            "private": user.get("privateAccount", False),
            "url": profile_url,
        }

    def _parse_og(self, soup: BeautifulSoup, profile_url: str, username: str) -> dict | None:
        """Extrai informações mínimas via Open Graph quando o JSON não está disponível."""
        title = soup.find("meta", property="og:title")
        description = soup.find("meta", property="og:description")
        image = soup.find("meta", property="og:image")

        if not title:
            return None

        return {
            "source": "tiktok",
            "username": username,
            "display_name": (title.get("content") or "").split("|")[0].strip(),
            "bio": (description.get("content") or "") if description else "",
            "photo_url": (image.get("content") or "") if image else "",
            "followers": None,
            "following": None,
            "likes": None,
            "video_count": None,
            "verified": False,
            "private": False,
            "url": profile_url,
        }

    # ------------------------------------------------------------------
    # Busca Playwright (para quando requests é bloqueado)
    # ------------------------------------------------------------------
    def _fetch_profile_playwright(self, username: str) -> dict | None:
        if not PLAYWRIGHT_AVAILABLE:
            return None
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(self._playwright_async(username))
        except Exception as e:
            print(f"[TikTokScraper-Playwright] Erro: {e}")
            return None

    async def _playwright_async(self, username: str) -> dict | None:
        url = f"https://www.tiktok.com/@{username}"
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
            )
            await ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>false})"
            )
            page = await ctx.new_page()
            try:
                await page.goto(url, wait_until="networkidle", timeout=20000)
                html = await page.content()
                soup = BeautifulSoup(html, "html.parser")

                script_tag = soup.find("script", {"id": "__UNIVERSAL_DATA_FOR_REHYDRATION__"})
                if script_tag:
                    data = json.loads(script_tag.string or "{}")
                    user_info = (
                        data.get("__DEFAULT_SCOPE__", {})
                        .get("webapp.user-detail", {})
                        .get("userInfo", {})
                    )
                    if user_info:
                        return self._parse_user_info(user_info, url)

                return self._parse_og(soup, url, username)
            except Exception as e:
                print(f"[TikTokScraper-Playwright] Erro na página @{username}: {e}")
                return None
            finally:
                await page.close()
                await ctx.close()
                await browser.close()

    # ------------------------------------------------------------------
    # Ponto de entrada principal
    # ------------------------------------------------------------------
    def search(self, intent: dict) -> list:
        query = intent["value"]

        # E-mail: usa a parte antes do @
        if intent.get("type") == "EMAIL" and "@" in query:
            query = query.split("@")[0]

        candidates = _username_candidates(query)
        print(f"[TikTokScraper] Candidatos para '{query}': {candidates}")

        found = []
        for username in candidates:
            if not username:
                continue

            # 1. Tenta via requests (mais rápido)
            result = self._fetch_profile(username)

            # 2. Se bloqueado, tenta Playwright
            if result is None and PLAYWRIGHT_AVAILABLE:
                print(f"[TikTokScraper] Requests falhou, tentando Playwright para @{username}")
                result = self._fetch_profile_playwright(username)

            if result:
                # Perfil privado ainda é um achado OSINT relevante
                print(f"[TikTokScraper] ✓ Perfil encontrado: @{result['username']}")
                found.append(result)
                if len(found) >= 3:
                    break

        if not found:
            # Retorna ao menos o link de busca na plataforma
            search_url = f"https://www.tiktok.com/search/user?q={query.replace(' ', '%20')}"
            found.append(
                {
                    "source": "tiktok",
                    "username": None,
                    "display_name": None,
                    "bio": None,
                    "photo_url": None,
                    "followers": None,
                    "following": None,
                    "url": search_url,
                    "note": "Perfil não confirmado — verifique manualmente",
                }
            )

        return found
