# ACT — Autoridade de Carimbo de Tempo (TSA)

O sistema utiliza uma **Autoridade de Carimbo de Tempo (TSA — Timestamp Authority)** para garantir a integridade temporal das evidências coletadas, em conformidade com o art. 158-B do CPP.

Em **produção**, a URL da TSA **deve** ser configurada explicitamente. A URL padrão (`https://freetsa.org/tsr`) é adequada apenas para desenvolvimento e testes.

---

## Resolução da URL da TSA

A URL é resolvida em dois níveis de prioridade pelo `VaultClient` em [`backend/src/core/vault.py`](../../backend/src/core/vault.py):

1. **HashiCorp Vault** (recomendado para produção): chave `act_url` no segredo localizado em `VAULT_TSA_PATH` (padrão: `osint/icp`).
2. **Variável de ambiente** `ACT_URL` (fallback quando o Vault está desabilitado ou inacessível).

---

## Variáveis de Ambiente

### Configuração do ACT

| Variável  | Obrigatório em produção | Padrão                    | Descrição                                     |
|-----------|------------------------|---------------------------|-----------------------------------------------|
| `ACT_URL` | **Sim**                | `https://freetsa.org/tsr` | URL do endpoint TSA (ex.: TSA interna da PCDF) |

### Configuração do Vault (`VAULT_*`)

Quando `VAULT_ENABLED=true`, os segredos são lidos diretamente do Vault e a variável `ACT_URL` é ignorada.

| Variável             | Padrão                  | Descrição                                             |
|----------------------|-------------------------|-------------------------------------------------------|
| `VAULT_ENABLED`      | `false`                 | Habilita a integração com o HashiCorp Vault           |
| `VAULT_ADDR`         | `http://localhost:8200` | Endereço do servidor Vault                            |
| `VAULT_TOKEN`        | *(vazio)*               | Token de autenticação do Vault                        |
| `VAULT_MOUNT_POINT`  | `secret`                | Ponto de montagem do KV-v2                            |
| `VAULT_TSA_PATH`     | `osint/icp`             | Caminho do segredo que contém `act_url` no Vault      |
| `VAULT_PROXY_PATH`   | `osint/proxy`           | Caminho do segredo de proxy no Vault                  |
| `VAULT_TIMEOUT`      | `5`                     | Timeout (segundos) para chamadas ao Vault             |

### Configuração de Proxy (fallback sem Vault)

Quando o Vault está desabilitado, as credenciais de proxy são lidas das variáveis abaixo:

| Variável         | Padrão    | Descrição                         |
|------------------|-----------|-----------------------------------|
| `PROXY_URL`      | *(vazio)* | URL do proxy HTTP/S               |
| `PROXY_USERNAME` | *(vazio)* | Usuário de autenticação do proxy  |
| `PROXY_PASSWORD` | *(vazio)* | Senha de autenticação do proxy    |

---

## Configuração em Produção

### Opção 1 — Variável de ambiente (mínimo exigido)

> ⚠️ A URL abaixo é apenas um **exemplo**. Substitua pelo endpoint real da TSA homologada para o ambiente de produção.

```env
ACT_URL=https://tsa.example.com/tsr
```

### Opção 2 — HashiCorp Vault (recomendado)

> ⚠️ Os valores de `VAULT_ADDR` e `act_url` abaixo são apenas **exemplos ilustrativos**. Substitua pelos endereços reais do seu ambiente.

```env
VAULT_ENABLED=true
VAULT_ADDR=https://vault.example.com
VAULT_TOKEN=<token-de-servico>
VAULT_MOUNT_POINT=secret
VAULT_TSA_PATH=osint/icp
```

Com o segredo no Vault configurado como:

```json
{
  "act_url": "https://tsa.example.com/tsr"
}
```

---

## Avisos de Segurança

- **Nunca** defina `ACT_URL` ou `VAULT_TOKEN` diretamente em arquivos versionados (`.env` commitado, `docker-compose.yml`, etc.). Utilize secrets do orquestrador (Docker Swarm secrets, Kubernetes Secrets, GitHub Actions secrets).
- A URL padrão `https://freetsa.org/tsr` é um serviço público externo e **não deve ser usada para evidências com valor legal** em produção.
- Verifique que a TSA configurada emite carimbos assinados por uma AC credenciada pelo ITI (ICP-Brasil) para conformidade com o CPP art. 158-B.

---

## Expiração do certificado da TSA — Re-assinatura de evidências

> **TODO(issue-#68):** Implementar mecanismo de re-timestamp em lote para evidências existentes antes da expiração do certificado da TSA em uso.

Todo certificado de TSA possui prazo de validade. Quando esse certificado expira, **todos os carimbos de tempo emitidos anteriormente com ele deixam de ter validade jurídica**, o que compromete retroativamente o valor probatório dos dossiês já gerados.

### Janelas conhecidas

| TSA                        | Validade do certificado atual | Observação                                  |
|----------------------------|-------------------------------|---------------------------------------------|
| FreeTSA (dev/teste)        | até fevereiro de 2040         | Apenas para desenvolvimento e testes        |
| ICP-Brasil (produção)      | a definir na homologação      | Depende do provedor homologado contratado   |

### Procedimento operacional (a ser implementado)

1. Registrar, junto a cada assinatura, a identificação da TSA e a data de vencimento do certificado utilizado.
2. Monitoramento automatizado (Celery beat) que dispara alerta quando o certificado em uso entra em **janela de 6 meses antes da expiração**.
3. Job de **re-timestamp em lote** aplicando novo carimbo de tempo sobre os carimbos existentes antes da expiração (RFC 3161 §5.1 — *timestamp over timestamp*), preservando a cadeia de custódia.
4. Validar junto ao provedor ICP-Brasil homologado que o serviço de re-timestamp é suportado.

Rastreado em [issue #68](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/68) como débito técnico bloqueante para entrada em produção com valor jurídico.
