# Casos de Teste de Usabilidade — DIFRAUDES (Buscador OSINT Automatizado)

**Etapa 3 — Entrega dos Casos de Teste de Usabilidade**
Avaliação Cruzada · Dupla 01 × Dupla 05 · Engenharia de Produto de Software (FGA0316) — 2026.1

| Campo | Valor |
|---|---|
| Produto avaliado | DIFRAUDES — Buscador OSINT Automatizado |
| Equipe avaliada | Dupla 01 — Grupo 1 (UnB/FCTE · PCDF/CORF) |
| Repositório | `FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1` |
| Executor previsto | Dupla 05 (Etapa 4 — prazo 15/06/2026) |
| Data de emissão | 04/06/2026 |

---

## 1. Acesso ao Ambiente de Homologação

| Item | Valor |
|---|---|
| URL | https://kiriland.unb.br/eps/grupo1/ |
| E-mail | `pcdf@gmail.com` |
| Senha | `TestUser123!` |
| Perfil | Acesso completo (cria buscas, gera/aprova dossiês, administra usuários e scrapers) |
| Vídeo de demonstração | https://www.youtube.com/watch?v=IhW_8QiLrMY |

> Recomenda-se assistir ao vídeo de demonstração antes de executar os casos para
> reconhecer o fluxo esperado da plataforma.

---

## 2. Limitações Conhecidas do Ambiente de Homologação

O kiriland.unb.br é um **servidor acadêmico compartilhado** (7,8 GB de RAM entre
todos os grupos). As condições abaixo são **esperadas** e **não devem ser
reportadas como defeito** — em produção dedicada elas não ocorrem:

- **Proxy residencial desabilitado:** scrapers de fontes com anti-bot
  (Google, LinkedIn, Facebook, Instagram, TikTok) podem retornar **0 resultados**
  ou status degradado. Para avaliar a coleta de evidências, prefira termos com
  presença em **DODF, DOU, Jusbrasil e Wikipedia**.
- **Geração de dossiê pode ter lentidão momentânea:** o worker do resumo por LLM
  (Ollama) pode reiniciar sob pressão de memória, atrasando a geração do PDF.
  Aguarde — a busca e a coleta de evidências não são afetadas.
- **Acesso somente via** `https://kiriland.unb.br/eps/grupo1/` (proxy reverso).

---

## 3. Como Usar Este Documento

Cada caso de teste de usabilidade contém:

- **ID** — identificador sequencial (UT-NN).
- **Critério de usabilidade** — aspecto avaliado (facilidade de navegação,
  clareza de feedback, prevenção de erros, eficiência da tarefa).
- **Pré-condição** — estado necessário antes de iniciar.
- **Passos** — ações a executar, na ordem.
- **Resultado esperado** — o que deve acontecer se a usabilidade estiver adequada.

Para cada caso, registre na Etapa 4: **Funciona / Não funciona**, evidência
(screenshot), e — quando não funcionar — severidade e sugestão de correção.

---

## 4. Casos de Teste

### UT-01 — Login com credenciais válidas

| | |
|---|---|
| **Critério de usabilidade** | Clareza do fluxo de entrada e feedback de autenticação |
| **Pré-condição** | Navegador aberto, usuário deslogado |

**Passos:**
1. Acessar `https://kiriland.unb.br/eps/grupo1/`.
2. Informar o e-mail `pcdf@gmail.com` no campo de e-mail.
3. Informar a senha `TestUser123!` no campo de senha.
4. Clicar no ícone de olho ao lado da senha para confirmar que o texto digitado
   pode ser exibido/ocultado.
5. Clicar no botão **Entrar**.

**Resultado esperado:** Durante o envio o botão exibe **"Entrando…"**; em seguida
o usuário é redirecionado para o painel inicial, com o menu lateral exibindo o
nome do usuário, o perfil e os itens de navegação. O recurso de mostrar/ocultar
senha funciona de forma intuitiva.

---

### UT-02 — Criar uma nova busca com geração automática de inquérito

| | |
|---|---|
| **Critério de usabilidade** | Eficiência da tarefa principal e prevenção de erros nos campos |
| **Pré-condição** | Usuário autenticado |

**Passos:**
1. No menu lateral, clicar em **Nova Busca**.
2. Clicar no botão de **gerar número de inquérito automaticamente** (ícone ao lado
   do campo "Número do inquérito").
3. Preencher **Nome completo** com um termo de teste (ex.: um nome com presença em
   DODF/Wikipedia).
4. Deixar o campo **CPF** com um valor inválido (ex.: `111`) e observar a validação.
5. Corrigir/limpar o CPF e clicar em **Iniciar busca**.

**Resultado esperado:** O número de inquérito é preenchido automaticamente em
formato válido; o CPF inválido exibe mensagem de erro clara e impede o envio; após
correção, a busca é iniciada e o usuário é levado à tela de progresso da busca.

---

### UT-03 — Acompanhar o progresso da busca em tempo real

| | |
|---|---|
| **Critério de usabilidade** | Visibilidade do estado do sistema (feedback em tempo real) |
| **Pré-condição** | Busca recém-iniciada (UT-02) |

**Passos:**
1. Permanecer na tela de progresso aberta após **Iniciar busca**.
2. Observar a lista de fontes/scrapers e seus status **sem atualizar a página
   manualmente** (atualização via Server-Sent Events).
3. Aguardar a conclusão da busca.

**Resultado esperado:** Os status de cada fonte mudam dinamicamente na própria tela
(ex.: pendente → em execução → concluído/sem resultado) sem necessidade de F5. Ao
final, a busca atinge um estado terminal e os resultados ficam acessíveis.
*(Lembrete: fontes com anti-bot podem ficar sem resultado — ver Seção 2.)*

---

### UT-04 — Listar e filtrar buscas em "Minhas Buscas"

| | |
|---|---|
| **Critério de usabilidade** | Facilidade de localização e legibilidade de status |
| **Pré-condição** | Pelo menos uma busca criada |

**Passos:**
1. No menu lateral, clicar em **Minhas Buscas**.
2. Selecionar um intervalo de datas nos filtros (os filtros aplicam-se ao
   selecionar; opcionalmente usar **Aplicar filtros** / **Limpar filtros**).
3. Observar os *badges* de status das buscas (ex.: "Concluída" em verde).
4. Clicar em uma busca da lista para abrir seus detalhes.

**Resultado esperado:** A lista é filtrada pelas datas escolhidas; os badges de
status são legíveis e com cores coerentes; ao clicar, a busca correspondente é
aberta.

---

### UT-05 — Gerar um dossiê a partir de uma busca concluída

| | |
|---|---|
| **Critério de usabilidade** | Clareza da ação e feedback de processamento |
| **Pré-condição** | Uma busca em estado concluído/parcial com evidências |

**Passos:**
1. Abrir uma busca concluída a partir de **Minhas Buscas**.
2. Localizar o painel de dossiê e clicar em **Gerar dossiê**.
3. Observar o indicador de processamento durante a geração.

**Resultado esperado:** A geração é iniciada com indicação visual clara de
progresso; ao concluir, o dossiê passa a exibir o hash **SHA-256** e a opção de
download. *(Pode haver lentidão momentânea — ver Seção 2.)*

---

### UT-06 — Visualizar o detalhe do dossiê

| | |
|---|---|
| **Critério de usabilidade** | Organização da informação e rastreabilidade |
| **Pré-condição** | Dossiê gerado (UT-05) |

**Passos:**
1. No menu lateral, clicar em **Dossiês** e abrir o dossiê gerado
   (ou abrir diretamente pelo painel da busca).
2. Conferir as seções: evidências coletadas, **resumo gerado por LLM**,
   metadados de coleta e **hash SHA-256**.

**Resultado esperado:** O dossiê apresenta as evidências de forma organizada, com
resumo automático legível e o hash de integridade visível, permitindo entender a
origem e a cadeia de custódia das informações.

---

### UT-07 — Baixar o PDF do dossiê

| | |
|---|---|
| **Critério de usabilidade** | Eficiência e previsibilidade da exportação |
| **Pré-condição** | Dossiê gerado, sem regeneração em andamento |

**Passos:**
1. Na tela de detalhe do dossiê, clicar em **Baixar PDF**.
2. Abrir o PDF baixado.

**Resultado esperado:** O PDF abre em nova aba/download com nome de arquivo
coerente, contendo capa, evidências, resumo e hash de integridade — refletindo o
conteúdo exibido na interface.

---

### UT-08 — Aprovar um dossiê (carimbo "APROVADO")

| | |
|---|---|
| **Critério de usabilidade** | Clareza da confirmação e feedback de bloqueio durante o processamento |
| **Pré-condição** | Dossiê gerado e não aprovado |

**Passos:**
1. Na tela de detalhe do dossiê, clicar em **Aprovar**.
2. Confirmar a aprovação na confirmação exibida em linha.
3. Observar o estado do botão de download enquanto o PDF é regenerado.
4. Após a regeneração, baixar o PDF novamente.

**Resultado esperado:** A confirmação é clara e exige uma ação explícita; durante a
regeneração o download fica **bloqueado** com indicação visual; ao final, o status
muda para aprovado e o novo PDF exibe o carimbo **"APROVADO"** (com hash
recalculado).

---

### UT-09 — Consultar a Saúde dos Scrapers (administração)

| | |
|---|---|
| **Critério de usabilidade** | Legibilidade do painel de monitoramento |
| **Pré-condição** | Usuário com acesso de administração |

**Passos:**
1. No menu lateral, clicar em **Saúde dos Scrapers**.
2. Observar, para cada fonte, o status (ativo/degradado/inativo/desconhecido),
   a taxa de sucesso, a latência e o total de amostras coletadas.

**Resultado esperado:** Cada scraper exibe seu estado de forma legível e
compreensível; estados degradados/sem amostras são distinguíveis claramente,
permitindo ao administrador identificar rapidamente fontes com problema.

---

### UT-10 — Consultar o Log de Auditoria (administração)

| | |
|---|---|
| **Critério de usabilidade** | Rastreabilidade e facilidade de consulta |
| **Pré-condição** | Usuário com acesso de administração; ações já executadas (UT-01 a UT-08) |

**Passos:**
1. No menu lateral, clicar em **Audit Log**.
2. Aplicar filtros disponíveis (ex.: por tipo de ação ou data).
3. Localizar registros das ações realizadas nos casos anteriores (login, criação
   de busca, geração/aprovação de dossiê, download).

**Resultado esperado:** As ações sensíveis aparecem registradas com ator,
timestamp e demais metadados; os filtros facilitam a localização; o avaliador
consegue reconstruir o que foi feito durante a sessão de teste.

---

## 5. Folha de Registro (preencher na Etapa 4)

| ID | Funciona? (Sim/Não) | Severidade (se Não) | Evidência | Observação / sugestão |
|---|---|---|---|---|
| UT-01 | | | | |
| UT-02 | | | | |
| UT-03 | | | | |
| UT-04 | | | | |
| UT-05 | | | | |
| UT-06 | | | | |
| UT-07 | | | | |
| UT-08 | | | | |
| UT-09 | | | | |
| UT-10 | | | | |

> **Severidade:** Crítica = impede a tarefa · Alta = compromete a experiência ·
> Média = incômodo contornável · Baixa = cosmético.
