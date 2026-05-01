"""
Cache Redis estratégico para OSINT
Camada inteligente de cache com TTL diferenciado por fonte
"""

import fnmatch
import hashlib
import json
import os
from datetime import timedelta
from typing import Any

import redis


class OSINTCache:
    def __init__(self, host=None, port=6379, db=0):
        host = host or os.getenv("REDIS_HOST", "redis")
        self._memory_cache = {}
        self._redis_available = None
        self.redis = redis.Redis(
            host=host,
            port=port,
            db=db,
            decode_responses=True,
            socket_connect_timeout=0.2,
            socket_timeout=0.2,
        )
        self._test_connection()

    def _test_connection(self):
        """Testa conexão com Redis"""
        if self._redis_available is False:
            return False
        try:
            self.redis.ping()
            self._redis_available = True
            return True
        except Exception as e:
            self._redis_available = False
            print(f"Redis connection failed: {e}")
            return False

    def _normalize_query(self, query: str) -> str:
        """Normaliza query para cache key"""
        return query.lower().strip()

    def _generate_cache_key(self, intent: dict[str, Any]) -> str:
        """Gera chave de cache baseada na intenção"""
        normalized = self._normalize_query(intent.get("value", ""))
        intent_type = intent.get("type", "unknown")

        # Hash para evitar chaves muito longas
        query_hash = hashlib.sha256(normalized.encode()).hexdigest()[:8]
        return f"osint:{intent_type}:{query_hash}"

    def get(self, intent: dict[str, Any]) -> dict[str, Any] | None:
        """Busca resultados em cache"""
        cache_key = self._generate_cache_key(intent)
        if not self._test_connection():
            return self._memory_cache.get(cache_key)

        try:
            cached = self.redis.get(cache_key)
            if cached:
                print(f"Cache HIT for {cache_key}")
                return json.loads(cached)
            print(f"Cache MISS for {cache_key}")
            return None
        except Exception as e:
            print(f"Cache get error: {e}")
            return None

    def set(self, intent: dict[str, Any], results: dict[str, Any], ttl_minutes: int = 30):
        """Armazena resultados em cache com TTL"""
        cache_key = self._generate_cache_key(intent)
        if not self._test_connection():
            self._memory_cache[cache_key] = results
            return True

        try:
            # TTL diferente por fonte
            if "google" in str(results):
                ttl = timedelta(minutes=15)  # Google muda rápido
            elif "instagram" in str(results):
                ttl = timedelta(hours=1)  # Instagram mais estável
            else:
                ttl = timedelta(minutes=ttl_minutes)

            success = self.redis.setex(cache_key, int(ttl.total_seconds()), json.dumps(results))
            print(f"Cache SET for {cache_key} (TTL: {ttl})")
            return success
        except Exception as e:
            print(f"Cache set error: {e}")
            return False

    def invalidate_pattern(self, pattern: str):
        """Invalida cache por padrão"""
        if not self._test_connection():
            for key in list(self._memory_cache):
                if fnmatch.fnmatch(key, pattern):
                    del self._memory_cache[key]
            return True

        try:
            keys = self.redis.keys(pattern)
            if keys:
                self.redis.delete(*keys)
                print(f"Invalidated {len(keys)} cache entries for pattern: {pattern}")
            return True
        except Exception as e:
            print(f"Cache invalidate error: {e}")
            return False

    def get_stats(self) -> dict[str, Any]:
        """Estatísticas do cache"""
        if not self._test_connection():
            return {}

        try:
            info = self.redis.info()
            return {
                "used_memory": info.get("used_memory_human", "N/A"),
                "connected_clients": info.get("connected_clients", 0),
                "total_commands": info.get("total_commands_processed", 0),
            }
        except Exception as e:
            print(f"Cache stats error: {e}")
            return {}


# Instância global para uso em toda aplicação
cache = OSINTCache()
