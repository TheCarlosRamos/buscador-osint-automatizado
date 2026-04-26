import re


def parse_intent(query: str, search_type: str = None) -> dict:
    q = query.strip()

    # Tipo explícito sobrescreve detecção automática
    if search_type:
        return {"type": search_type.upper(), "value": q}

    # Detecção automática
    if re.match(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", q):
        return {"type": "CPF", "value": q}
    if "@" in q:
        return {"type": "EMAIL", "value": q}
    if re.match(r"\+?\d{8,13}", q):
        return {"type": "PHONE", "value": q}
    return {"type": "NAME", "value": q}
