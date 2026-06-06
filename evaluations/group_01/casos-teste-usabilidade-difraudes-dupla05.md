# Análise de Usabilidade e Casos de Teste — DIFRAUDES (Buscador OSINT Automatizado)

**Etapa 3 — Casos de Teste de Usabilidade · Avaliação Cruzada entre Equipes**
Engenharia de Produto de Software (FGA0316) — 2026.1
Documento elaborado pela **Dupla 05** com base em análise independente do produto da **Dupla 01**.

| Campo | Valor |
|---|---|
| Equipe avaliadora (autora) | **Dupla 05 — Analisador Semântico de Documentos** |
| Integrantes | Victor Hugo Lima Schmidt (@moonshinerd) · Gabriel Reis Scheidt (@Gxaite) |
| Produto avaliado | **DIFRAUDES — Buscador OSINT Automatizado** (Projeto 03) |
| Equipe avaliada | Dupla 01 — Maurício Machado (@MauricioMachadoFF) · Lucas Macedo (@Luckx98) |
| Repositório | `FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1` |
| Issues abertas no repo deles | [#329–#338](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues?q=is%3Aissue) — uma por caso (UT-01…UT-10), atribuídas a @MauricioMachadoFF e @Luckx98 |
| Execução prevista | Etapa 4 — prazo 15/06/2026 |
| Data de emissão | 05/06/2026 |

---

## 1. Metodologia da Análise (Dupla 05)

Estes casos **não foram copiados** de nenhum roteiro fornecido pela equipe avaliada:
foram derivados de uma análise própria da Dupla 05, cruzando três fontes:

1. **Código-fonte do repositório** — mapeamos as rotas e telas reais do frontend
   (`frontend/src`): autenticação com sessão protegida, formulário de busca com
   *stream* de progresso (Server-Sent Events), listagem "Minhas Buscas", catálogo
   e detalhe de dossiês, painel de saúde dos scrapers e log de auditoria. Também
   confirmamos no backend os recursos que sustentam esses fluxos (renderizador de
   dossiê em `backend/src/dossier/pdf_renderer.py`, cadeia de hash SHA-256 do audit
   log, RBAC e fluxo de aprovação de dossiê).
2. **Vídeo de demonstração** — para reconhecer o fluxo esperado e a nomenclatura
   da interface.
3. **Ambiente de homologação** — para validar a jornada real do investigador.

Cada caso foi escrito sob a ótica de **heurísticas de usabilidade de Nielsen**
(indicadas em cada UT), priorizando os *happy paths* da jornada principal do
investigador e os pontos de maior risco de fricção. Optamos por **10 casos
enxutos e de alto valor**, sem inflar com variações redundantes.

---

## 2. Acesso ao Ambiente de Homologação

| Item | Valor |
|---|---|
| URL | https://kiriland.unb.br/eps/grupo1/ |
| E-mail | `pcdf@gmail.com` |
| Senha | `TestUser123!` |
| Perfil | Acesso completo (cria buscas, gera/aprova dossiês, administra usuários e scrapers) |
| Vídeo de demonstração | https://www.youtube.com/watch?v=IhW_8QiLrMY |

> Sugerimos assistir ao vídeo antes da execução, para reconhecer o fluxo esperado.

---

## 3. Limitações de Ambiente Consideradas na Análise

O `kiriland.unb.br` é um **servidor acadêmico compartilhado** com recursos
limitados. As condições abaixo são **esperadas** e **não devem ser tratadas como
defeito de usabilidade** — registramos aqui para que a execução da Etapa 4 não as
confunda com falhas do produto:

- **Proxy residencial desabilitado:** scrapers de fontes com anti-bot (Google,
  LinkedIn, Facebook, Instagram, TikTok) podem retornar **0 resultados** ou status
  degradado. Para exercitar a coleta de evidências, preferir termos presentes em
  **DODF, DOU, Jusbrasil e Wikipedia**.
- **Lentidão pontual na geração do dossiê:** o worker de resumo por LLM (Ollama)
  pode reiniciar sob pressão de memória. A busca e a coleta não são afetadas.
- **Acesso somente via** `https://kiriland.unb.br/eps/grupo1/` (proxy reverso).

---

## 4. Como Ler Cada Caso

- **ID** — identificador sequencial (UT-NN) e a issue correspondente no repo da Dupla 01.
- **Heurística** — heurística de Nielsen avaliada.
- **Objetivo da Dupla 05** — o que queremos observar (nossa lente analítica).
- **Pré-condição** · **Passos** · **Resultado esperado**.

Na Etapa 4, registramos por caso: **Funciona / Não funciona**, evidência
(screenshot), severidade e sugestão de correção.

---

## 5. Casos de Teste

### UT-01 — Entrada no sistema e feedback de autenticação · [#329](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/329)

| | |
|---|---|
| **Heurística** | Visibilidade do estado do sistema |
| **Objetivo da Dupla 05** | Verificar se o login comunica claramente o que está acontecendo e oferece controle sobre a visibilidade da senha |
| **Pré-condição** | Navegador aberto, usuário deslogado |

**Passos:**
1. Acessar `https://kiriland.unb.br/eps/grupo1/`.
2. Preencher e-mail e senha de teste.
3. Alternar o ícone de exibir/ocultar senha e confirmar o comportamento.
4. Clicar em **Entrar**.

**Resultado esperado:** o botão sinaliza o envio (estado "Entrando…"), o login é
concluído e o investigador chega ao painel inicial com o menu lateral identificando
usuário, perfil e navegação. O controle de mostrar/ocultar senha é previsível.

---

### UT-02 — Abertura de busca com prevenção de erro nos campos · [#330](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/330)

| | |
|---|---|
| **Heurística** | Prevenção de erros · Eficiência de uso |
| **Objetivo da Dupla 05** | Avaliar se a tarefa principal (iniciar uma busca) é eficiente e se o sistema barra dados inválidos antes do envio |
| **Pré-condição** | Usuário autenticado |

**Passos:**
1. Abrir **Nova Busca** no menu lateral.
2. Usar o gerador automático de número de inquérito.
3. Informar um **Nome completo** com presença em DODF/Wikipedia.
4. Inserir um **CPF inválido** (ex.: `111`) e observar a validação.
5. Corrigir/limpar o CPF e clicar em **Iniciar busca**.

**Resultado esperado:** o inquérito é gerado em formato válido; o CPF inválido
produz mensagem de erro clara e **impede** o envio; após a correção, a busca inicia
e o usuário é levado à tela de progresso.

---

### UT-03 — Acompanhamento da busca em tempo real (SSE) · [#331](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/331)

| | |
|---|---|
| **Heurística** | Visibilidade do estado do sistema |
| **Objetivo da Dupla 05** | Confirmar que o progresso por fonte é atualizado automaticamente, sem recarregar a página (ponto técnico que validamos no código — Server-Sent Events) |
| **Pré-condição** | Busca recém-iniciada (UT-02) |

**Passos:**
1. Permanecer na tela de progresso após **Iniciar busca**.
2. Observar a atualização dos status das fontes **sem apertar F5**.
3. Aguardar o estado terminal da busca.

**Resultado esperado:** os status evoluem dinamicamente na tela (ex.: pendente →
em execução → concluído/sem resultado) e a busca atinge um estado final com
resultados acessíveis. *(Fontes com anti-bot podem ficar sem resultado — ver Seção 3.)*

---

### UT-04 — Localização e leitura de buscas em "Minhas Buscas" · [#332](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/332)

| | |
|---|---|
| **Heurística** | Reconhecimento em vez de memorização |
| **Objetivo da Dupla 05** | Avaliar se o usuário localiza buscas anteriores por filtro e interpreta o status com facilidade |
| **Pré-condição** | Pelo menos uma busca criada |

**Passos:**
1. Abrir **Minhas Buscas**.
2. Aplicar um intervalo de datas nos filtros (e testar **Limpar filtros**).
3. Observar os *badges* de status (cor/legibilidade).
4. Abrir uma busca da lista.

**Resultado esperado:** a lista responde aos filtros; os badges são legíveis e com
cores coerentes ao significado; o clique abre a busca correta.

---

### UT-05 — Geração de dossiê e feedback de processamento · [#333](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/333)

| | |
|---|---|
| **Heurística** | Visibilidade do estado do sistema |
| **Objetivo da Dupla 05** | Verificar se a geração do dossiê dá feedback de progresso e entrega o artefato com hash de integridade |
| **Pré-condição** | Busca concluída/parcial com evidências |

**Passos:**
1. Abrir uma busca concluída.
2. Acionar **Gerar dossiê** no painel correspondente.
3. Observar o indicador de processamento.

**Resultado esperado:** a geração mostra progresso claro; ao concluir, o dossiê
exibe o **hash SHA-256** e a opção de download. *(Pode haver lentidão momentânea —
ver Seção 3.)*

---

### UT-06 — Leitura do detalhe do dossiê e rastreabilidade · [#334](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/334)

| | |
|---|---|
| **Heurística** | Correspondência entre sistema e mundo real · Estética e design minimalista |
| **Objetivo da Dupla 05** | Avaliar se o detalhe organiza evidências, resumo e metadados de forma compreensível para uso investigativo |
| **Pré-condição** | Dossiê gerado (UT-05) |

**Passos:**
1. Abrir **Dossiês** e selecionar o dossiê gerado.
2. Conferir evidências coletadas, **resumo por LLM**, metadados e **hash SHA-256**.

**Resultado esperado:** a informação é apresentada de forma organizada e legível,
permitindo entender a origem e a cadeia de custódia das evidências.

---

### UT-07 — Exportação do dossiê em PDF · [#335](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/335)

| | |
|---|---|
| **Heurística** | Consistência e padrões |
| **Objetivo da Dupla 05** | Confirmar que o PDF exportado corresponde ao que a interface mostra (sem surpresas) |
| **Pré-condição** | Dossiê gerado, sem regeneração em andamento |

**Passos:**
1. Clicar em **Baixar PDF** na tela de detalhe.
2. Abrir o arquivo baixado.

**Resultado esperado:** o PDF abre com nome de arquivo coerente e contém capa,
evidências, resumo e hash — refletindo fielmente o conteúdo exibido na tela.

---

### UT-08 — Aprovação do dossiê e bloqueio durante a regeneração · [#336](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/336)

| | |
|---|---|
| **Heurística** | Prevenção de erros · Visibilidade do estado do sistema |
| **Objetivo da Dupla 05** | Verificar se a aprovação exige confirmação explícita e se a interface impede ações conflitantes durante a regeneração |
| **Pré-condição** | Dossiê gerado e não aprovado |

**Passos:**
1. Clicar em **Aprovar** na tela de detalhe.
2. Confirmar a aprovação.
3. Observar o botão de download enquanto o PDF é regenerado.
4. Após a regeneração, baixar o PDF novamente.

**Resultado esperado:** a confirmação é clara e deliberada; durante a regeneração o
download fica **bloqueado** com indicação visual; ao final, o status muda para
aprovado e o novo PDF traz o carimbo **"APROVADO"** com hash recalculado.

---

### UT-09 — Painel de Saúde dos Scrapers (administração) · [#337](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/337)

| | |
|---|---|
| **Heurística** | Visibilidade do estado do sistema · Reconhecimento de problemas |
| **Objetivo da Dupla 05** | Avaliar se o administrador identifica rapidamente fontes degradadas/inativas |
| **Pré-condição** | Usuário com perfil de administração |

**Passos:**
1. Abrir **Saúde dos Scrapers**.
2. Observar, por fonte, o status (ativo/degradado/inativo/desconhecido), taxa de
   sucesso, latência e total de amostras.

**Resultado esperado:** o estado de cada scraper é legível e distinguível;
fontes com problema (degradadas/sem amostras) saltam à vista, apoiando a decisão
operacional.

---

### UT-10 — Consulta ao Log de Auditoria (administração) · [#338](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/338)

| | |
|---|---|
| **Heurística** | Ajuda no diagnóstico · Rastreabilidade |
| **Objetivo da Dupla 05** | Confirmar que ações sensíveis são auditáveis e localizáveis por filtro (relevante para validade probatória) |
| **Pré-condição** | Perfil de administração; ações já executadas (UT-01 a UT-08) |

**Passos:**
1. Abrir **Audit Log**.
2. Aplicar filtros (tipo de ação, data).
3. Localizar os registros das ações dos casos anteriores (login, busca, dossiê,
   aprovação, download).

**Resultado esperado:** cada ação aparece com ator, *timestamp* e metadados; os
filtros facilitam a localização; é possível reconstruir a sessão de teste.

---

## 6. Folha de Registro (preencher na Etapa 4)

| ID | Issue | Funciona? (Sim/Não) | Severidade (se Não) | Evidência | Observação / sugestão |
|---|---|---|---|---|---|
| UT-01 | #329 | | | | |
| UT-02 | #330 | | | | |
| UT-03 | #331 | | | | |
| UT-04 | #332 | | | | |
| UT-05 | #333 | | | | |
| UT-06 | #334 | | | | |
| UT-07 | #335 | | | | |
| UT-08 | #336 | | | | |
| UT-09 | #337 | | | | |
| UT-10 | #338 | | | | |

> **Severidade:** Crítica = impede a tarefa · Alta = compromete a experiência ·
> Média = incômodo contornável · Baixa = cosmético.

---

*Documento autoral da Dupla 05 (Victor Hugo Lima Schmidt · Gabriel Reis Scheidt),
produzido a partir de análise independente do repositório, do vídeo de demonstração
e do ambiente de homologação do produto da Dupla 01.*
