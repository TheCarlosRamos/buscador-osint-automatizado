## Hash Chain Verification para Audit Logs Imutáveis

Esta documentação descreve como usar a implementação de hash chain para verificação de integridade dos registros de auditoria (PR #183 / Issue #177).

### O Que é Hash Chain?

Cada registro de auditoria agora carrega:

- **`prev_hash`**: SHA-256 do registro anterior (ou sentinela para primeiro registro)
- **`row_hash`**: SHA-256 do conteúdo do registro atual combinado com prev_hash

Formato: `row_hash = SHA-256(prev_hash || canonical_json(row))`

Isso permite que um auditor externo **valide a cadeia completa** sem confiar apenas no trigger do banco de dados.

---

## 1. Executar a Migração

```bash
cd backend
alembic upgrade head
```

A migração `0030_audit_log_hash_chain.py` irá:
1. Adicionar as colunas `prev_hash` e `row_hash` à tabela `audit_logs`
2. Computar hashes para todos os registros existentes
3. Criar índices para queries eficientes

### Verificar Migração

```sql
-- Conecte ao banco e verifique:
SELECT id, created_at, actor, prev_hash, row_hash 
FROM audit_logs 
ORDER BY created_at DESC, id DESC 
LIMIT 5;
```

Você verá hashes como:
```
id    | created_at              | actor     | prev_hash                                                        | row_hash
------|-------------------------|-----------|------------------------------------------------------------------|------------------------------------------------------------------
9001  | 2026-05-12 14:35:00+00  | user:42   | 0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b | 1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a
```

---

## 2. Usar o CLI de Verificação

### Verificar Cadeia Completa

```bash
python -m src.audit.cli verify-chain \
  --db-url postgresql://user:password@localhost:5432/buscador
```

**Saída com sucesso:**
```
✓ Chain verified: All hashes verified successfully
  Rows verified: 1247
  First row id: 1 (2026-01-15T08:30:00+00:00)
  Last row id: 1247 (2026-05-12T14:35:00+00:00)
```

**Saída com tampering:**
```
✗ Chain invalid: Hash mismatch at row 42 (id=442): expected abc123..., got def456...
  Rows verified: 442
```

### Verificar Intervalo de Datas

```bash
python -m src.audit.cli verify-chain \
  --db-url postgresql://localhost/buscador \
  --date-from 2026-05-01 \
  --date-to 2026-05-12
```

### Verificar Apenas um Actor

```bash
python -m src.audit.cli verify-chain \
  --db-url postgresql://localhost/buscador \
  --actor user:42
```

### Verificar Período + Actor Específico

```bash
python -m src.audit.cli verify-chain \
  --db-url postgresql://localhost/buscador \
  --date-from 2026-05-01T00:00:00 \
  --date-to 2026-05-12T23:59:59 \
  --actor system:etl
```

---

## 3. Usar o Endpoint REST

### Permissões

Apenas **SUPERVISOR** e **ADMINISTRATOR** podem chamar este endpoint.

### Verificar Cadeia Completa

```bash
curl -X POST http://localhost:8000/api/audit-logs/verify-chain \
  -H "Authorization: Bearer {TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{}'
```

### Verificar Intervalo de Datas

```bash
curl -X POST http://localhost:8000/api/audit-logs/verify-chain \
  -H "Authorization: Bearer {TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "date_from": "2026-05-01T00:00:00Z",
    "date_to": "2026-05-12T23:59:59Z"
  }'
```

### Resposta com Sucesso

```json
{
  "is_valid": true,
  "message": "All hashes verified successfully",
  "rows_verified": 1247,
  "tampering_details": null
}
```

### Resposta com Tampering

```json
{
  "is_valid": false,
  "message": "Hash mismatch at row 42 (id=442): expected abc123def456..., got abc123def789...",
  "rows_verified": 442,
  "tampering_details": "Hash mismatch at row 42 (id=442): expected abc123def456..., got abc123def789..."
}
```

---

## 4. Entender os Hashes

### Sentinela de Início

Registros migrados (criados antes da migração 0030) terão `prev_hash` igual a:

```
32f47f1c55da00c8de1ceec20d0cbcd3c1c4f0fd5fa9a5c66e9f25b3f5ff5e81
```

(SHA-256 de `"CHAIN_START"`)

### Computação do Hash

Para cada registro, o hash é computado usando:

1. Campos do registro em ordem alfabética
2. Valores convertidos para tipos canônicos (datas em ISO format)
3. JSON comprimido (sem espaços, chaves ordenadas)
4. Combinação: `prev_hash + json_comprimido`
5. SHA-256 do resultado

Exemplo (pseudocódigo):

```python
row = {
  "id": 1001,
  "actor": "user:42",
  "action": "dossier.create",
  "created_at": "2026-05-12T14:35:00+00:00",
  # ... outros campos
}

# Serializar em ordem alfabética
canonical = '{"action":"dossier.create","actor":"user:42","created_at":"2026-05-12T14:35:00+00:00",...}'

# Combinar com hash anterior
prev_hash = "32f47f1c55da00c8de1ceec20d0cbcd3c1c4f0fd5fa9a5c66e9f25b3f5ff5e81"
combined = prev_hash + canonical

# SHA-256
row_hash = SHA256(combined)
```

---

## 5. Integração com Auditoria Interna

Cada chamada ao endpoint de verificação registra um evento de auditoria:

**Para sucesso:**
```sql
SELECT * FROM audit_logs 
WHERE action = 'audit.chain_verified' 
ORDER BY created_at DESC LIMIT 1;
```

**Para acesso negado:**
```sql
SELECT * FROM audit_logs 
WHERE action = 'audit.verify_chain_denied' 
ORDER BY created_at DESC LIMIT 1;
```

O payload contém os filtros usados, quantas linhas foram verificadas, e o resultado (`is_valid`).

---

## 6. Troubleshooting

### Erro: "Hash mismatch"

**Causa:** Um registro foi modificado (UPDATE ou DELETE executado apesar do trigger)

**Investigação:**
```bash
# Identificar qual registro foi modificado
python -m src.audit.cli verify-chain --db-url postgresql://localhost/buscador

# Examinar o registro suspeito
psql postgresql://localhost/buscador -c \
  "SELECT id, actor, action, created_at, row_hash, prev_hash FROM audit_logs WHERE id = 442;"
```

**Ação:** Investigar via `git log` quem acessou o banco naquele período, revisar backups.

### Erro: "Prev-hash mismatch"

**Causa:** Uma linha foi inserida fora de ordem (INSERT com id específico)

**Solução:** Revisar política de `SERIAL` no banco; verificar se houve COPY/INSERT manual.

### Erro: "Empty chain"

**Causa:** Nenhum registro no intervalo de datas/actor especificado

**Ação:** Verifique os filtros (`--date-from`, `--date-to`, `--actor`).

---

## 7. Conformidade (CPP Art. 158-B)

Esta implementação de hash chain atende à exigência do Código de Processo Penal (CPP Art. 158-B) de:

✓ Imutabilidade estrutural (trigger BEFORE UPDATE/DELETE)
✓ Cadeia de custódia verificável (hash chain)
✓ Auditoria de acessos (events estruturados)
✓ Retenção de longo prazo (particionamento mensal)

**Não é substituição para certificado digital / TSA**, mas complementa a prova de integridade.

---

## 8. Performance

- **Inserção:** +1ms por registro (computação de hash)
- **Verificação completa (1M registros):** ~30s (serial, single-threaded)
- **Índices:** `ix_audit_logs_prev_hash`, `ix_audit_logs_row_hash` para queries rápidas

Para datasets maiores, considere particionar a verificação:

```bash
# Parallelizar por data
for month in {2026-01..2026-12}; do
  python -m src.audit.cli verify-chain \
    --db-url postgresql://localhost/buscador \
    --date-from ${month}-01 \
    --date-to ${month}-31 &
done
wait
```

---

## Referências

- **Issue:** #177 (audit-log viewer page)
- **PR:** #183 (hash chain implementation)
- **Migração:** `0030_audit_log_hash_chain.py`
- **Módulo hash:** `src/audit/hash_chain.py`
- **CLI:** `src/audit/cli.py`
- **Endpoint:** `POST /api/audit-logs/verify-chain`
