# Revisão de Uso — Perspectiva PCDF (Dupla 01)

**Data:** 2026-06-19  
**Avaliadores:** Dupla 01 — Grupo 01  
**Sistema avaliado:** DIFRAUDES · CORF / PCDF — Buscador OSINT Automatizado

---

## Contexto

Avaliação realizada com investigadores da PCDF que utilizaram o sistema em casos reais onde havia certeza prévia de que o investigado possuía perfil em redes sociais (Instagram, TikTok) e histórico de prisão. O objetivo foi validar se o sistema entrega os resultados prometidos em seu escopo (DODF, DOU, Jusbrasil, LinkedIn, Wikipedia, Google, Facebook, Instagram e TikTok).

---

## Problemas Identificados

### 1. Busca não inicia mesmo com CPF válido

> **Correção rastreada em:** [issue #374](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/374)

A mensagem **"Não foi possível iniciar a busca"** aparece repetidamente mesmo quando o CPF informado pertence a um investigado real e cadastrado.

![Erro ao iniciar busca com CPF válido](assets/busca-erro-cpf.png)

**Impacto:** Bloqueio total do fluxo de investigação — o investigador não consegue sequer iniciar a coleta de dados.

**Feedback direto da PCDF (mensagem encaminhada):**

![Feedback PCDF sobre falha na busca](assets/feedback-pcdf.png)

> "Como nesse caso é referente a uma pesquisa de uma investigada, portanto o CPF existe, contudo, continuamente aparece a mensagem de que não é possível iniciar a busca."

---

### 2. Conectores de redes sociais não retornam resultados

> **Correção rastreada em:** [issue #375](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/375)

O sistema promete integração com **Instagram, TikTok, Facebook, LinkedIn, Google e Wikipedia**, porém nenhum resultado dessas fontes foi retornado nos casos testados, mesmo quando havia certeza prévia de que o investigado possui perfil ativo nessas plataformas.

**Fontes prometidas sem retorno confirmado:**
- Instagram
- TikTok
- Facebook
- LinkedIn
- Google
- Wikipedia

**Impacto:** A principal proposta de valor do sistema — busca federada em múltiplas fontes públicas — está inoperante para as fontes de redes sociais.

---

### 3. Formato do número do inquérito incompatível com o padrão PCDF

> **Correção rastreada em:** [issue #376](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/376)

O campo "Número do Inquérito" exige o formato `XXXX-YYYY.ZZZZ.WWWWW.UUUU`, que é longo, complexo e **não corresponde ao formato real dos inquéritos da PCDF**, que seguem o padrão `xxxx/20xx`.

![Campo de inquérito — formato atual 1](assets/formato-inquerito-1.png)
![Campo de inquérito — formato atual 2](assets/formato-inquerito-2.png)

> "Outra coisa o formato exigido para o preenchimento do inquérito, no modo de busca se assemelha ao número de processo. Assim exige o preenchimento de uma longa sequência numérica. Sugestão que altere esse formato para o que mais se assemelha a identificação de nossos inquéritos que é xxxx/20xx, por exemplo."

**Impacto:** Atrito desnecessário no preenchimento; risco de erros de digitação; o campo foi projetado para outro contexto (número de processo judicial, não inquérito policial).

**Sugestão de melhoria:** Adaptar o formato para `NNNN/AAAA` (ex.: `1234/2026`) ou aceitar ambos os formatos com validação flexível.

---

### 4. URLs retornadas pelo DODF/DOU não acessam o conteúdo referenciado

> **Correção rastreada em:** [issue #377](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/377)

Em buscas que retornam resultados do Diário Oficial (DODF/DOU), as URLs indicadas **não direcionam ao conteúdo vinculado ao CPF pesquisado** — em alguns casos abrem a página inicial do DODF em vez do documento específico.

![URL do DODF não acessa conteúdo correto](assets/dodf-url-invalida.png)

> "Em outros casos a pesquisa é realizada e apresenta alguns resultados referentes ao Diário Oficial, entretanto a URL indicada não acessa o conteúdo do DOU."

**Impacto:** O investigador recebe um resultado aparentemente válido, mas ao clicar não consegue acessar o documento — falso positivo que prejudica a confiança no sistema e a cadeia de custódia da evidência.

---

## Resumo dos Problemas

| # | Problema | Severidade | Fonte | Issue |
|---|----------|-----------|-------|-------|
| 1 | Busca não inicia com CPF válido | **Crítica** | Teste real PCDF | [#374](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/374) |
| 2 | Conectores de redes sociais sem retorno (Instagram, TikTok, FB, LinkedIn) | **Alta** | Teste real PCDF | [#375](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/375) |
| 3 | Formato do número do inquérito incompatível com padrão PCDF | **Média** | Feedback direto | [#376](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/376) |
| 4 | URLs do DODF/DOU não acessam o conteúdo correto | **Alta** | Teste real PCDF | [#377](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/377) |

---

## Melhorias Esperadas

1. **Correção do fluxo de início de busca** — garantir que buscas com CPF válido sejam enfileiradas corretamente, com mensagem de erro descritiva quando houver falha real (ex.: serviço indisponível vs. dado inválido).
2. **Validação e monitoramento dos conectores de redes sociais** — implementar health-checks e alertas para detectar quando scrapers/APIs de Instagram, TikTok, Facebook e LinkedIn estão falhando silenciosamente.
3. **Adequação do formato do inquérito ao padrão PCDF** — substituir o formato atual por `NNNN/AAAA` ou adicionar suporte ao formato `xxxx/20xx` com conversão automática.
4. **Validação das URLs geradas para DODF/DOU** — verificar se o link retornado aponta para o documento específico antes de exibir ao usuário; exibir aviso quando a URL for apenas a página raiz do diário.
