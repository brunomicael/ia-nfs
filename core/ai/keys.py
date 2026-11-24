import uuid


def api_key_ref(tenant_id: uuid.UUID) -> str:
    """Vault reference of the office's Claude API key (the database stores only this)."""
    return f"llm/{tenant_id}/anthropic"
