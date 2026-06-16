# Análise de Usabilidade e Casos de Teste — Analisador Semântico de Documentos

**Etapa 3 — Casos de Teste de Usabilidade · Avaliação Cruzada entre Equipes**
Engenharia de Produto de Software (FGA0316) — 2026.1
Documento elaborado pela **Dupla 01** com base em análise independente do produto da **Dupla 05**.

| Campo                        | Valor                                                                                                                                                                  |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Equipe avaliadora (autora)   | **Dupla 01 — Buscador OSINT Automatizado**                                                                                                                             |
| Integrantes                  | Maurício Machado (@MauricioMachadoFF) · Lucas Macedo Barboza (@Luckx98)                                                                                                |
| Produto avaliado             | **Analisador Semântico de Documentos** (Projeto 04)                                                                                                                    |
| Equipe avaliada              | Dupla 05 — Victor Hugo Lima Schmidt (@moonshinerd) · Gabriel Reis Scheidt (@Gxaite)                                                                                    |
| Repositório                  | `FCTE-UNB-EPS5/eps5-analisador-semantico-documentos`                                                                                                                   |
| Issues abertas no repo deles | [#61–#67](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues?q=is%3Aissue) — uma por caso (UT-01…UT-07), atribuídas a @moonshinerd e @Gxaite |
| Execução prevista            | Etapa 4 — prazo 15/06/2026                                                                                                                                             |
| Data de emissão              | 13/06/2026                                                                                                                                                             |

---

## 1. Metodologia da Análise (Dupla 01)

Estes casos foram derivados de uma análise independente do produto da Dupla 05 pela Dupla 01, cruzando três fontes:

1. **Código-fonte do repositório** — mapeamento de rotas e telas do frontend (`frontend/app/`: `/login`, `/cadastro`, `/dashboard`, `/resumo`, `/timeline`, `/analise`, `/dashboard/report`) e dos hooks que gerenciam a comunicação com o backend FastAPI.
2. **Vídeo de demonstração** — para compreender o fluxo esperado de processamento de documentos e geração de relatórios.
3. **Ambiente de homologação** — para validar a estabilidade e a experiência de uso.

Cada caso foi estruturado sob as **heurísticas de usabilidade de Nielsen**, focando nos caminhos felizes (_happy paths_) da jornada do investigador e nos pontos de maior fricção. Optamos por **7 casos focados e de alto valor**, mapeados diretamente para as issues de usabilidade #61 a #67 abertas no repositório da Dupla 05.

---

## 2. Acesso ao Ambiente de Homologação

| Item           | Valor                                                                                                                     |
| -------------- | ------------------------------------------------------------------------------------------------------------------------- |
| URL            | https://kiriland.unb.br/eps/pcdf/                                                                                         |
| E-mail / Senha | Utilizar o fluxo de **Cadastro/Register** para criar um novo usuário de teste.                                            |
| Perfil         | Acesso completo (upload de documentos, análise de contradições, cronologia, geração de resumo executivo e exportação PDF) |

---

## 3. Limitações de Ambiente Consideradas na Análise

O `kiriland.unb.br` é um **servidor acadêmico compartilhado** com recursos de memória e processamento limitados. Para garantir uma execução de testes tranquila, as condições abaixo são **esperadas** e não devem ser reportadas como defeitos:

- **Tempo de processamento de IA:** O pipeline semântico (OCR, extração de entidades, resolução de correferências, etc.) é processado em segundo plano e pode levar de 30 segundos a 2 minutos dependendo da carga do servidor. O status do documento na tabela mudará de _Pendente_ para _Completo_ (READY).
- **Processamento de LLM:** O worker do resumo executivo e de detecção de contradições pode apresentar lentidão momentânea caso o serviço de LLM local esteja sob alta concorrência.
- **Formato dos Arquivos:** Utilize preferencialmente arquivos de depoimentos/documentos pequenos em formato **PDF** ou **DOCX** (dois arquivos de depoimentos de exemplo estão localizados na raiz do repositório em `/depoimentos_exemplo` para facilitar os testes).

---

## 4. Como Ler Cada Caso

- **ID** — identificador sequencial (UT-NN) e link da issue correspondente no repositório da Dupla 05.
- **Heurística** — heurística de Nielsen avaliada.
- **Objetivo da Dupla 01** — o que queremos observar na interface.
- **Pré-condição** · **Passos** · **Resultado esperado**.

Na Etapa 4, o avaliador deve preencher a planilha da Seção 6 indicando se o caso funciona ou não, anexando screenshots de evidência e severidade quando necessário.

---

## 5. Casos de Teste

### UT-01 — Cadastro e Login com visibilidade de senha · [#61](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/61)

|                          |                                                                                                  |
| ------------------------ | ------------------------------------------------------------------------------------------------ |
| **Heurística**           | Prevenção de erros · Visibilidade do estado do sistema                                           |
| **Objetivo da Dupla 01** | Verificar a clareza no fluxo de criação de conta e o controle da visibilidade da senha no login. |
| **Pré-condição**         | Navegador aberto, usuário deslogado.                                                             |

**Passos:**

1. Acessar `https://kiriland.unb.br/eps/pcdf/`.
2. Clicar em **Cadastre-se** na parte inferior esquerda.
3. Preencher nome completo, e-mail, senha e confirmação de senha, e clicar em **Cadastrar**.
4. Na tela de login, inserir o e-mail e a senha cadastrados.
5. Clicar no ícone de "olho" para alternar a exibição da senha e clicar em **Entrar**.

**Resultado esperado:** A conta é cadastrada com validações adequadas. Na tela de login, o botão de visualização da senha funciona corretamente e, ao clicar em "Entrar", o botão muda para "Entrando..." até o redirecionamento completo ao Dashboard.

---

### UT-02 — Ingestão/Upload de documentos e prevenção de erros · [#62](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/62)

|                          |                                                                                                                       |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| **Heurística**           | Prevenção de erros · Correspondência com o mundo real                                                                 |
| **Objetivo da Dupla 01** | Avaliar o comportamento do sistema ao fazer upload de arquivos aceitos (PDF/DOCX) e o bloqueio de formatos inválidos. |
| **Pré-condição**         | Usuário autenticado no dashboard.                                                                                     |

**Passos:**

1. No dashboard, clicar em **Novo Upload** no canto superior direito.
2. Selecionar um arquivo de depoimento válido (PDF ou DOCX).
3. Selecionar e tentar fazer upload de um arquivo com formato não suportado (ex.: `.txt` ou `.jpg`).
4. Confirmar o envio do arquivo válido.

**Resultado esperado:** O sistema rejeita o arquivo inválido imediatamente e exibe uma mensagem de erro clara (toast de erro). O arquivo válido é enviado e entra na lista com o status _Pendente_.

---

### UT-03 — Extração e visualização do Resumo Executivo Individual · [#63](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/63)

|                          |                                                                                                                 |
| ------------------------ | --------------------------------------------------------------------------------------------------------------- |
| **Heurística**           | Reconhecimento em vez de memorização · Correspondência com o mundo real                                         |
| **Objetivo da Dupla 01** | Validar a renderização do resumo executivo de um documento e a estruturação visual das entidades identificadas. |
| **Pré-condição**         | Pelo menos um documento no status **Completo** (READY) na listagem.                                             |

**Passos:**

1. No dashboard, localizar o documento processado.
2. Clicar no botão **Resumir** (ou no ícone de texto à direita da linha do documento).
3. Verificar a exibição do resumo em Markdown, indicação do modelo LLM e a listagem de entidades.

**Resultado esperado:** O usuário é levado à rota `/resumo`. O resumo em Markdown é renderizado de forma legível. No topo, exibe-se o modelo de LLM utilizado e, na base, as entidades extraídas (Pessoas, Organizações, Locais, Datas) aparecem organizadas em blocos como tags visuais coloridas.

---

### UT-04 — Geração e navegação na Cronologia/Linha do Tempo Visual · [#64](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/64)

|                          |                                                                                                           |
| ------------------------ | --------------------------------------------------------------------------------------------------------- |
| **Heurística**           | Correspondência entre o sistema e o mundo real · Estética e design minimalista                            |
| **Objetivo da Dupla 01** | Avaliar a visualização temporal dos fatos narrados no documento e o link direto com os trechos de origem. |
| **Pré-condição**         | Pelo menos um documento no status **Completo** (READY) no dashboard.                                      |

**Passos:**

1. No dashboard, clicar no ícone de calendário (**Ver cronologia**) do documento desejado.
2. Caso seja o primeiro acesso, clicar em **Gerar Cronologia Visual**.
3. Navegar pela linha do tempo vertical após o término do processamento.

**Resultado esperado:** O sistema redireciona para `/timeline`. Após gerar, a linha do tempo exibe as datas absolutas normalizadas, a descrição do fato, as entidades associadas e o link/indicação do trecho no documento original.

---

### UT-05 — Comparação Pareada de Depoimentos (Side-by-Side) · [#65](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/65)

|                          |                                                                                                            |
| ------------------------ | ---------------------------------------------------------------------------------------------------------- |
| **Heurística**           | Flexibilidade e eficiência de uso · Ajuda no diagnóstico de discrepâncias                                  |
| **Objetivo da Dupla 01** | Verificar a exibição lado a lado de depoimentos e a resposta dos filtros de discrepâncias no visualizador. |
| **Pré-condição**         | Pelo menos dois documentos no status **Completo** (READY) no dashboard.                                    |

**Passos:**

1. No dashboard, selecionar 2 documentos marcando a caixa **Sel.**.
2. Clicar no botão **Comparar** habilitado no topo.
3. No painel de filtros lateral, selecionar um tipo de veredito (ex.: marcar apenas _Contraditório_).
4. Clicar em uma contradição listada e observar a rolagem sincronizada.

**Resultado esperado:** O usuário acessa a tela `/analise`. O sistema apresenta os textos dos depoimentos em colunas paralelas com destaques de cores nos trechos conflitantes. O filtro lateral funciona em tempo real. O clique em uma discrepância aciona o scroll sincronizado dos dois visualizadores até as linhas exatas do conflito.

---

### UT-06 — Comparação Multi-Documental (Matriz N×N) · [#66](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/66)

|                          |                                                                                              |
| ------------------------ | -------------------------------------------------------------------------------------------- |
| **Heurística**           | Visibilidade do estado do sistema · Eficiência e flexibilidade de uso                        |
| **Objetivo da Dupla 01** | Validar a matriz de calor para visualização cruzada de múltiplos documentos simultaneamente. |
| **Pré-condição**         | Pelo menos três documentos no status **Completo** (READY) no dashboard.                      |

**Passos:**

1. No dashboard, selecionar de 3 a 5 documentos e clicar em **Comparar**.
2. Analisar a matriz N×N no topo da tela `/analise` com os cruzamentos e totalizadores.
3. Clicar em uma célula da matriz correspondente ao cruzamento de dois documentos específicos.

**Resultado esperado:** A página exibe a matriz contendo o cruzamento de todos os pares selecionados e o indicador numérico de contradições detectadas. Ao clicar em uma célula, o visualizador pareado e a listagem de discrepâncias abaixo são atualizados dinamicamente para o par clicado.

---

### UT-07 — Relatório Consolidado de Análise e Exportação PDF · [#67](https://github.com/FCTE-UNB-EPS5/eps5-analisador-semantico-documentos/issues/67)

|                          |                                                                                                       |
| ------------------------ | ----------------------------------------------------------------------------------------------------- |
| **Heurística**           | Consistência e padrões · Estética e design minimalista (print)                                        |
| **Objetivo da Dupla 01** | Gerar o relatório consolidado com hash de integridade e verificar a folha de estilo de impressão PDF. |
| **Pré-condição**         | Pelo menos dois documentos no status **Completo** (READY) no dashboard.                               |

**Passos:**

1. No dashboard, selecionar os documentos desejados e clicar no botão **Relatório PDF**.
2. Clicar em **Gerar Resumo Executivo** (se necessário) na página `/dashboard/report`.
3. Validar a exibição da tabela de integridade (SHA-256, modelo LLM, data).
4. Clicar em **Exportar como PDF** (ou usar `Ctrl+P`) e observar a visualização de impressão.

**Resultado esperado:** O relatório é gerado exibindo os metadados de integridade no topo. Ao acionar a impressão, a folha de estilos (`print.css`) oculta elementos da interface de navegação, botões e barras laterais, gerando um layout limpo de página A4, fundo branco e sem quebras indesejadas de seções no meio da página.

---

## 6. Folha de Registro (preencher na Etapa 4)

| ID        | Issue | Funciona? (Sim/Não) | Severidade (se Não) | Evidência                                                                                                                                                                     | Observação / sugestão                                                                                                                                                                                                                                             |
| --------- | ----- | ------------------- | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **UT-01** | #61   | Sim                 |                     | https://drive.google.com/file/d/1NXYixCqwVyPtw6H22g8sMlTdtAT5IoDL/view?usp=drive_link                                                                                         |                                                                                                                                                                                                                                                                   |
| **UT-02** | #62   | Sim                 |                     | https://drive.google.com/file/d/15-8EfqeUKsFAuIUhClz-4D2CewiP_zH0/view?usp=drive_link                                                                                         |                                                                                                                                                                                                                                                                   |
| **UT-03** | #63   | Sim                 |                     | https://drive.google.com/file/d/11ytDF2wKi1t_5xxqn-RNQpngpl-nPCqw/view?usp=drive_link                                                                                         | Adicionar um tooltip ao passar o mouse, poise não da para saber qual icone é de olho                                                                                                                                                                              |
| **UT-04** | #64   | Sim                 |                     | https://drive.google.com/file/d/1KiLdb9nfs60MfMcWMM2QDodY1olNAhht/view?usp=drive_link                                                                                         | Adicionar um tooltip ao passar o mouse, poise não da para saber qual icone é de olho                                                                                                                                                                              |
| **UT-05** | #65   | Não                 | Alta                | https://drive.google.com/file/d/1bjfUyNIPYspdU5mQ8wSgPvQ4GQT6_5YH/view?usp=drive_link ; https://drive.google.com/file/d/1ltzag8oVHpxySGEmFhHIZXp3gyB2sjjq/view?usp=drive_link | Na primeira tentativa, peguei dois documentos com dados diferentes, porém, não apresentou nenhuma contradição em tela. Da segunda vez ao testar, funcionou a comparação. Não sei se na primeira chegou a dar erro ou não, pois não tem retorno visual ao usuário. |
| **UT-06** | #66   | Sim                 |                     | https://drive.google.com/file/d/190pWG-gR9KE8m_HfNIBV1zCKohQt9dkW/view?usp=drive_link                                                                                         | Comparação de 3 funcionou perfeitamente                                                                                                                                                                                                                           |
| **UT-07** | #67   | Sim                 |                     | https://drive.google.com/file/d/1S3iZRXfggPepkDIPZQihHFDI2qa_RNYo/view?usp=drive_link                                                                                         |                                                                                                                                                                                                                                                                   |

> **Critérios de Severidade:**
>
> - **Crítica:** Impede a realização da tarefa (ex: erro 500 sem retorno, travamento completo).
> - **Alta:** Compromete seriamente a usabilidade ou exige contornos complexos para concluir a tarefa.
> - **Média:** Incômodo contornável que não impede a tarefa, mas quebra a expectativa visual ou fluxo intuitivo.
> - **Baixa:** Problema estético leve, erro de digitação ou desalinhamento visual simples.

---

## 7. Relato e Conclusões da Etapa 4

A execução dos sete casos de teste de usabilidade (UT-01 a UT-07) no ambiente de homologação `kiriland.unb.br` permitiu validar a jornada principal do **Analisador Semântico de Documentos** da Dupla 05, desde o cadastro até a exportação do relatório consolidado em PDF.

### Resultado geral

Dos **7 casos executados**, **6 foram aprovados** e **1 falhou**, com taxa de sucesso de aproximadamente **86%**. Nenhum defeito foi classificado como crítico (bloqueio total da tarefa), porém o único caso reprovado recebeu severidade **Alta**, por comprometer a confiabilidade de uma funcionalidade central do produto.

| Resultado | Quantidade | Casos                                    |
| --------- | ---------- | ---------------------------------------- |
| Aprovado  | 6          | UT-01, UT-02, UT-03, UT-04, UT-06, UT-07 |
| Reprovado | 1          | UT-05                                    |

### O que funcionou bem

A base da aplicação se mostrou **madura e coerente** com os fluxos descritos no documento de casos:

- **Autenticação (UT-01):** cadastro, login, visibilidade de senha e feedback do botão "Entrando..." funcionaram conforme esperado.
- **Upload (UT-02):** validação de formatos inválidos e ingestão de PDF/DOCX operaram corretamente, com mensagens de erro adequadas.
- **Resumo executivo (UT-03):** renderização em Markdown, indicação do modelo LLM e tags de entidades atenderam ao objetivo do caso.
- **Cronologia (UT-04):** geração e navegação na linha do tempo visual corresponderam ao comportamento esperado.
- **Comparação multi-documental (UT-06):** a matriz N×N com três documentos funcionou **perfeitamente**, incluindo seleção de pares e atualização dinâmica do visualizador.
- **Relatório PDF (UT-07):** metadados de integridade (SHA-256, modelo, data) e layout de impressão atenderam aos critérios definidos.

Em síntese, a Dupla 05 entregou um produto **utilizável de ponta a ponta**, com boa correspondência entre sistema e mundo real nas etapas de ingestão, extração semântica, visualização temporal e consolidação em relatório.

### Pontos de melhoria identificados

Dois padrões de fricção apareceram nos testes, em intensidades diferentes:

**1. Reconhecimento de ícones no dashboard (UT-03 e UT-04) — severidade estimada Baixa/Média**

Os ícones de ação na listagem de documentos (resumo, cronologia etc.) **não possuem tooltip** ou rótulo visível ao passar o mouse. O usuário precisa memorizar ou tentar adivinhar a função de cada ícone, o que viola parcialmente a heurística de _reconhecimento em vez de memorização_. A correção sugerida é simples: adicionar tooltips descritivos nos botões de ação.

**2. Comparação pareada side-by-side (UT-05) — severidade Alta**

Este foi o **único caso reprovado** e o mais relevante do ponto de vista investigativo. Na primeira tentativa, dois depoimentos com conteúdos claramente divergentes **não exibiram contradições** na tela `/analise`, sem qualquer mensagem de erro, loading ou estado vazio explicado. Na segunda tentativa, o mesmo fluxo **funcionou corretamente**.

Concluímos que o problema não é apenas funcional, mas de **confiabilidade percebida**:

- O comportamento é **intermitente**, o que impede o usuário de confiar no resultado "zero contradições".
- A interface **não comunica o estado do sistema** durante ou após a análise — não fica claro se houve falha, se o processamento ainda está em andamento ou se realmente não há conflitos.
- Para um investigador, concluir erroneamente que dois depoimentos são compatíveis é **mais grave** do que uma lentidão tolerável no servidor acadêmico.

Curiosamente, a comparação com **três ou mais documentos (UT-06)** funcionou sem ressalvas, o que sugere que a falha pode estar restrita ao fluxo de **par pareado** ou a condições de corrida no carregamento inicial de `/analise`, e não a uma incapacidade geral do motor de detecção de contradições.

### Conclusão final

O **Analisador Semântico de Documentos** da Dupla 05 demonstra **alta maturidade** na maior parte da jornada do usuário investigador. Os fluxos de autenticação, upload, resumo, cronologia, matriz multi-documental e exportação PDF estão **prontos para uso** no ambiente de homologação, dentro das limitações esperadas de um servidor acadêmico compartilhado.

A principal recomendação para a Dupla 05 é **priorizar a correção do UT-05 (issue #65)**, garantindo:

1. **Consistência** na exibição de contradições entre pares de documentos READY;
2. **Feedback visual explícito** (carregando, sucesso, erro, nenhum resultado);
3. **Distinção clara** entre "análise concluída sem conflitos" e "falha silenciosa ou processamento incompleto".

Como melhoria complementar de baixo esforço, recomendamos tooltips nos ícones de ação do dashboard (UT-03/UT-04).

Considerando o escopo da avaliação cruzada, **recomendamos a aprovação condicional do produto**, condicionada ao tratamento do defeito de severidade Alta na comparação pareada. Os demais achados são incrementos de usabilidade que não impedem o uso do sistema, mas elevam a qualidade da experiência do investigador.

---


*Documento autoral da Dupla 01 (Lucas Macedo Barboza, Maurício Machado), produzido para guiar a validação de usabilidade cruzada pela  Dupla 05.*