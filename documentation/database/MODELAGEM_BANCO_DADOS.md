# Modelagem de Banco de Dados

## Entidades de Negócio (Core Domain)
Conceitos centrais do fluxo investigativo e controle de acesso.

### USUARIO (`users`)
*Conceito de Negócio: Indivíduo autenticado (investigador, supervisor, administrador) que opera o Buscador OSINT.*
- `id`: Identificador único do usuário (Primary Key).
- `name`: Nome completo do usuário.
- `email`: Endereço de e-mail corporativo (único, usado para login).
- `password_hash`: Hash criptográfico da senha de acesso.
- `status`: Situação do ciclo de vida da conta (ENUM: `active`, `inactive`, `suspended`).
- `role`: Papel do usuário para controle de acesso/RBAC (ENUM: `INVESTIGADOR`, `SUPERVISOR`, `ADMINISTRADOR`).
- `last_login_at`: Data e hora do último acesso bem-sucedido ao sistema.
- `locked_until`: Data e hora até quando a conta ficará bloqueada (aplicado após múltiplas falhas de autenticação).
- `failed_login_count`: Contador de tentativas de login inválidas consecutivas (usado para travar a conta temporariamente).
- `team_id`: Chave estrangeira (FK) vinculando o usuário à sua equipe ou unidade (`teams.id`).
- `created_at`: Data e hora de criação da conta.
- `updated_at`: Data e hora da última modificação nos dados da conta.

### EQUIPE (`teams`)
*Conceito de Negócio: Agrupamento lógico de usuários (delegacia, núcleo de inteligência, força-tarefa) para organização.*
- `id`: Identificador único da equipe (Primary Key).
- `name`: Nome descritivo da equipe ou unidade (único).
- `created_at`: Data e hora do cadastro da equipe no sistema.

### INQUERITO (`inquiries`)
*Conceito de Negócio: O procedimento formal (processo/caso policial) que age como "guarda-chuva" para as buscas e dossiês OSINT.*
- `id`: Identificador interno único do inquérito (Primary Key).
- `code`: Código interno exclusivo do sistema para referenciar o inquérito.
- `status`: Estado atual do ciclo de vida do inquérito (ex: `OPEN`, `SUSPENDED`, `CLOSED`, `ARCHIVED`).
- `minimization_profile`: Perfil de minimização de dados aplicado às coletas (relacionado ao rigor e conformidade com a LGPD).
- `responsible_agent_id`: Chave estrangeira (FK) apontando para o usuário/agente legalmente responsável pela investigação (`users.id`).
- `inquiry_number`: Número formal e real do inquérito policial, no padrão PCDF `NNNN/AAAA` (ex.: `1234/2026`).
- `requesting_authority`: Nome/cargo da autoridade (ex: juiz, delegado) que solicitou a abertura da investigação.
- `deadline`: Data estipulada para o prazo legal ou expiração do inquérito.
- `classification`: Nível de sigilo da investigação.
- `created_at`: Data e hora em que o inquérito foi registrado no sistema Buscador.

### BUSCA (`searches`)
*Conceito de Negócio: Uma execução individual de investigação (raspagem/OSINT) dentro de um inquérito, responsável por originar resultados e evidências forenses.*
- `id`: Identificador único da busca (Primary Key).
- `inquiry_id`: Chave estrangeira (FK) que agrupa esta busca sob um inquérito específico (`inquiries.id`).
- `query`: Representação textual consolidada da consulta executada, mantida para retrocompatibilidade, auditoria e reconstrução histórica da busca.
- `status`: Estado atual da execução da busca nos workers (padrão: `running`).
- `created_by`: Chave estrangeira (FK) apontando para o usuário/investigador que disparou a busca (`users.id`).
- `created_at`: Data e hora em que a busca foi iniciada no sistema.

### CRITERIO_BUSCA (`search_criteria`)
*Conceito de Negócio: Os parâmetros estruturados isolados (ex: CPF, e-mail, telefone) utilizados para guiar os scrapers de uma busca específica.*
- `id`: Identificador único do critério (Primary Key).
- `search_id`: Chave estrangeira (FK) que vincula este parâmetro à sua busca matriz (`searches.id`).
- `criterion_type`: O tipo de dado estruturado que está sendo buscado (ex: `cpf`, `email`, `phone`, `name`).
- `criterion_value`: O valor literal e exato do parâmetro que o investigador digitou.
- `created_at`: Data e hora em que o critério foi registrado.

### FONTE (`sources`)
*Conceito de Negócio: Catálogo e parametrização dos alvos de raspagem (OSINT).*
- `id`: Identificador único da fonte (Primary Key).
- `name`: Nome exclusivo da fonte (ex: "twitter", "receita_federal", "jusbrasil").
- `type`: Classificação/tipo da plataforma alvo.
- `is_active`: Flag booleana indicando se a fonte está disponível para execução.
- `priority`: Valor numérico para ordenação e prioridade na fila de execução das buscas.
- `health_status`: Status consolidado de saúde da fonte (ex: `UNKNOWN`, `ACTIVE`, `BROKEN`).
- `success_rate`: Média móvel da taxa de sucesso das coletas realizadas nesta fonte.
- `avg_latency_ms`: Tempo médio de resposta da fonte em milissegundos.
- `total_attempts`: Contador absoluto de tentativas (usado para cálculo estável de médias).
- `total_successes`: Contador absoluto de sucessos obtidos.
- `consecutive_failures`: Contador de falhas seguidas (gatilho literal para marcar a fonte como `BROKEN`).
- `last_check_at`: Data e hora da última verificação ou tentativa de execução.
- `last_failure_reason`: Texto descritivo contendo o motivo/erro da última falha registrada.
- `supports`: Lista em formato JSON contendo metadados das capacidades e filtros aceitos pelo plugin.
- `requires_role`: Nível de permissão RBAC mínimo exigido para o usuário operar esta fonte.
- `needs_browser`: Flag booleana indicando se o plugin requer emulação de navegador (Playwright/Chromium).
- `requires_residential_proxy`: Flag indicando se a fonte exige proxy residencial para contornar bloqueios de IP.
- `created_at`: Data e hora do cadastro da fonte no sistema.

### PESSOA (`persons`)
*Conceito de Negócio: Indivíduos normalizados e deduplicados extraídos das raspagens. O sistema tenta consolidar as menções de uma mesma pessoa em um único registro consolidado.*
- `id`: Identificador único da pessoa consolidada (Primary Key).
- `search_id`: Chave estrangeira (FK) apontando para a primeira busca responsável pela criação do registro consolidado da pessoa (`searches.id`).
- `full_name_normalized`: Nome completo da pessoa, limpo e padronizado (sem acentos/caracteres especiais) para facilitar comparações.
- `name_dedup_key`: Chave interna de deduplicação usada pelo algoritmo para evitar criar vários registros da mesma pessoa.
- `first_name`: Primeiro nome extraído estruturalmente.
- `middle_names`: Nomes do meio extraídos estruturalmente.
- `surname`: Sobrenome da pessoa, indexado para facilitar cruzamentos entre buscas diferentes.
- `suffix`: Sufixo do nome (ex: Filho, Neto, Júnior).
- `names_aliases`: Lista (JSON) contendo nomes alternativos, apelidos ou nomes de solteiro encontrados.
- `phones`: Lista (JSON) de telefones vinculados ao indivíduo.
- `emails`: Lista (JSON) de endereços de e-mail vinculados.
- `addresses`: Lista (JSON) de endereços físicos ou domicílios encontrados.
- `extras`: Objeto (JSON) genérico para armazenar outros dados não estruturados que a fonte possa ter fornecido (ex: filiação, estado civil).
- `confidence_score`: Pontuação de confiança de que este perfil estruturado representa uma pessoa real e única, e não um artefato de erro da raspagem.
- `created_at`: Data e hora em que a pessoa foi inserida no banco.
- `updated_at`: Data e hora da última vez que o sistema enriqueceu ou atualizou os dados deste indivíduo.

### EVIDENCIA (`evidences`)
*Conceito de Negócio: A mídia bruta (HTML, PDF, imagem) coletada do alvo e armazenada no cofre de objetos (MinIO). É a âncora forense e a base da cadeia de custódia do sistema.*
- `id`: Identificador único da evidência (Primary Key).
- `search_id`: Chave estrangeira (FK) vinculando a evidência à busca que a produziu (`searches.id`).
- `inquiry_id`: Chave estrangeira (FK) vinculando ao inquérito mãe (`inquiries.id`).
- `collected_by`: Chave estrangeira (FK) vinculando ao investigador/sistema que realizou a captura (`users.id`).
- `source`: Nome do raspador/fonte que originou o dado (ex: "twitter").
- `source_url`: URL exata de onde a evidência foi capturada na internet.
- `storage_path`: Caminho interno onde o arquivo bruto está salvo dentro do *Object Storage* (SeaweedFS/MinIO).
- `sha256`: Hash criptográfico SHA-256 do arquivo no momento exato em que ele foi salvo (garantia de imutabilidade).
- `content_type`: Tipo MIME do arquivo coletado (ex: `application/pdf`, `image/jpeg`).
- `tsa_token`: Token de Carimbo de Tempo (Time-Stamp Token RFC 3161) codificado/assinado, que prova quando a coleta foi feita.
- `tsa_cert_serial`: Número de série do certificado da Autoridade de Carimbo de Tempo (ACT) extraído do token.
- `tsa_cert_issuer`: Nome do emissor (ACT) do certificado do carimbo de tempo.
- `tsa_cert_not_after`: Data de expiração do certificado da ACT (usado pelo sistema para saber quando a evidência precisa de um re-carimbo).
- `tsa_url_used`: Endereço (URL) da entidade carimbadora do governo ou ICP-Brasil utilizada.
- `verification_status`: Veredito da verificação forense contínua (ex: `VALID`, `TAMPERED`, `UNVERIFIED`).
- `parent_evidence_id`: Auto-relacionamento (FK) apontando para uma evidência original, usado quando há uma emenda ou re-carimbo na cadeia de custódia (a evidência antiga não é apagada).
- `person_id`: Chave estrangeira (FK) vinculando a evidência diretamente ao indivíduo principal (`persons.id`) identificado pelo algoritmo na hora da extração.
- `read_only`: Trava de segurança no banco indicando que este registro é imutável forensemente.
- `created_at`: Data e hora em que a evidência foi registrada e selada no banco.

### RESULTADO_COLETA (`collection_results`) 
*Conceito de Negócio: Resultado de raspagem validado, normalizado (aprovado no ETL) e promovido a dado permanente. Faz parte da trilha da cadeia de custódia e nunca é apagado por rotinas de limpeza.*
- `id`: Identificador único do resultado consolidado (Primary Key).
- `search_id`: Chave estrangeira (FK) apontando para a busca correspondente (`searches.id`).
- `source_id`: Chave estrangeira (FK) apontando para a fonte de onde a informação originou (`sources.id`).
- `status`: Estado final validado do resultado da coleta.
- `raw_data`: Objeto JSON com os dados extraídos finais, limpos e estruturados de acordo com o esquema da fonte.
- `size_bytes`: Tamanho em bytes da carga JSON armazenada.
- `content_hash`: Hash criptográfico SHA-256 definitivo que garante que os dados JSON do banco não foram alterados.
- `attempts`: Registro de quantas tentativas o scraper precisou para obter este resultado na fase temporária.
- `last_error`: Registro de erros contornáveis que possam ter ocorrido antes do sucesso final.
- `collected_at`: Data e hora real do momento em que o dado foi extraído da internet.
- `created_at`: Data e hora em que este resultado foi promovido e persistido permanentemente no banco.

### RESULTADO_COLETA_TEMPORARIA (`temporary_collection_results`)
*Conceito de Negócio: Área de "staging" (triagem) para os dados brutos recém-raspados antes de passarem pela esteira de ETL (limpeza e normalização). Tabelas com dados aqui expiram e são expurgadas do sistema após certo tempo.*
- `id`: Identificador único do resultado temporário (Primary Key).
- `search_id`: Chave estrangeira (FK) apontando para a busca em andamento (`searches.id`).
- `source_id`: Chave estrangeira (FK) apontando para a fonte (alvo) de onde o dado foi extraído (`sources.id`).
- `status`: Estado atual do processamento deste dado (padrão: `pending`).
- `raw_data`: Objeto JSON contendo a carga útil (payload) bruta exata como foi retornada pelo alvo da raspagem.
- `size_bytes`: Tamanho em bytes da carga de dados brutos.
- `content_hash`: Hash criptográfico do conteúdo bruto para verificação de integridade preliminar.
- `attempts`: Número de tentativas de processamento/extração realizadas.
- `last_error`: Texto contendo o último erro registrado caso a extração ou parse do dado tenha falhado.
- `collected_at`: Data e hora em que a raspagem efetivamente ocorreu e os dados entraram no sistema.
- `expires_at`: Data e hora programada para o sistema descartar (pruning) este dado temporário.

### DOSSIE (`dossiers`)
*Conceito de Negócio: Relatório pericial final (PDF) gerado a partir de uma busca, consolidando as evidências, resultados e grafo de pessoas. Possui versionamento para permitir revisões sem ferir a imutabilidade forense da versão original.*
- `id`: Identificador único do registro do dossiê (Primary Key).
- `search_id`: Chave estrangeira (FK) apontando para a busca que originou este relatório (`searches.id`).
- `parent_dossier_id`: Auto-relacionamento (FK) apontando para a versão anterior do dossiê caso esta seja uma revisão/substituição (`dossiers.id`).
- `generated_by`: Chave estrangeira (FK) vinculando o dossiê ao usuário/investigador que solicitou sua geração (`users.id`).
- `status`: Estado atual da geração do PDF no worker (ex: `PENDING`, `FINAL`).
- `classification`: Nível de sigilo ou classificação do documento (ex: `CONFIDENCIAL`).
- `is_latest_version`: Flag booleana que indica qual é a versão ativa e mais recente do dossiê para a busca em questão.
- `revision_metadata`: Objeto JSON contendo a justificativa da revisão e a lista exata de itens (IDs de resultados/evidências) omitidos nesta versão.
- `size_bytes`: Tamanho físico em bytes do arquivo PDF gerado.
- `tsa_token`: Token de Carimbo de Tempo (Time-Stamp Token RFC 3161) que prova o momento exato em que o dossiê foi gerado e finalizado.
- `storage_path`: Caminho no cofre de objetos (SeaweedFS/MinIO) onde o arquivo PDF está armazenado.
- `sha256`: Hash criptográfico SHA-256 do arquivo PDF físico, usado para validar a cadeia de custódia judicialmente.
- `created_at`: Data e hora em que a geração do dossiê foi iniciada/registrada.

## Entidades de Sistema e Telemetria (Infraestrutura)
Tabelas de suporte operacional, auditoria e rastreabilidade.

### SESSAO (`user_sessions`)
*Conceito de Negócio: Registro de uma conexão ativa de um usuário, permitindo manter o login contínuo (via refresh tokens), rastrear acessos e forçar a desconexão remota por motivos de segurança.*
- `id`: Identificador único da sessão (Primary Key).
- `user_id`: Chave estrangeira (FK) apontando para o usuário titular do acesso (`users.id`).
- `refresh_token_hash`: Hash criptográfico do token de atualização (*refresh token*), garantindo que o token real não vaze se o banco for comprometido.
- `expires_at`: Data e hora máxima de validade da sessão.
- `revoked_at`: Data e hora em que a sessão foi invalidada manualmente (ex: usuário clicou em "Sair" ou o administrador derrubou o acesso).
- `ip`: Endereço IP do dispositivo/rede onde o login ocorreu.
- `user_agent`: Identificador do navegador ou cliente (ex: *Chrome on Windows*) utilizado no momento da autenticação.
- `created_at`: Data e hora exata de quando a sessão foi estabelecida.

### AUDITORIA (`audit_logs`)
*Conceito de Negócio: Trilha de auditoria imutável (em conformidade com a LGPD e regras de Cadeia de Custódia). Registra qualquer ação sensível no sistema, como acessos a dossiês, falhas de login e deleção de dados. É protegida por uma corrente de hashes criptográficos para provar judicialmente que os logs nunca foram adulterados.*
- `id`: Identificador único do registro de auditoria (Primary Key).
- `search_id`: Chave estrangeira (FK) opcional que vincula o log a eventos de uma busca específica (`searches.id`).
- `evidence_id`: Chave estrangeira (FK) opcional que vincula o log à trilha de custódia de uma evidência (`evidences.id`).
- `user_id`: Chave estrangeira (FK) apontando para o usuário que realizou a ação (nulo caso seja uma ação automatizada do sistema).
- `actor`: Descritivo de quem realizou a ação (o padrão é `system` para rotinas em background/ETL).
- `action`: Nome do evento ou ação executada (ex: `USER_LOGIN`, `DOSSIER_DOWNLOADED`, `EVIDENCE_VERIFIED`).
- `entity_type`: Tipo lógico da entidade de domínio afetada pela ação auditada.
- `entity_id`: Identificador textual da entidade afetada, permitindo compatibilidade com IDs heterogêneos ou compostos.
- `target_table`: Nome físico da tabela do banco de dados que sofreu alterações.
- `source_ip`: Endereço IP de origem da requisição que gerou o log.
- `user_agent`: Identificador do navegador/cliente que originou a ação.
- `payload`: Objeto JSON com metadados do evento (frequentemente o "antes e depois" de uma alteração no banco).
- `prev_hash`: Hash SHA-256 do registro de auditoria imediatamente anterior, criando uma corrente criptográfica inquebrável.
- `row_hash`: Hash SHA-256 computado a partir do payload da linha atual em conjunto com o `prev_hash`. 
- `created_at`: Data e hora em que a ação ocorreu e foi logada.

### SAUDE_FONTE_HISTORICO (`scraper_health_history`)
*Tabela de Suporte: Amostragem temporal (série temporal) para alimentar gráficos de latência e estabilidade das fontes.*
- `id`: Identificador único do registro histórico (Primary Key).
- `source_id`: Chave estrangeira (FK) que aponta para a fonte correspondente (`sources.id`).
- `sampled_at`: Data e hora exata em que o snapshot de telemetria foi capturado pelo job do Celery Beat.
- `health_status`: Cópia do estado de saúde da fonte no momento da amostragem.
- `success_rate`: Cópia da taxa de sucesso no momento da amostragem.
- `avg_latency_ms`: Cópia da latência média no momento da amostragem.
- `last_failure_reason`: Registro do erro caso a fonte estivesse falhando no momento da amostragem.

### SAUDE_SCRAPER (`scraper_health`)
*Tabela de Suporte: Monitoramento operacional dos scripts/plugins de raspagem ativos no cluster.*
- `id`: Identificador único do status do scraper (Primary Key).
- `scraper_name`: Nome identificador do plugin/script registrado nos workers.
- `status`: Estado atual do script (padrão: `ACTIVE`).
- `last_check_at`: Data e hora do último batimento cardíaco (*heartbeat*) enviado pelo worker para este script.
- `message`: Campo de texto para registrar logs ou mensagens de erro caso o plugin falhe ao carregar no boot.
- `created_at`: Data e hora do primeiro registro do scraper.
- `updated_at`: Data e hora da última atualização de status enviada pela malha de workers.

### NOTIFICACAO (`notifications`)
*Conceito de Negócio: Mensagem transacional de saída despachada pelo sistema (e-mail, webhook ou alerta in-app) para informar o usuário sobre eventos relevantes (ex: "Dossiê Concluído" ou "Alerta de Segurança").*
- `id`: Identificador único da notificação (Primary Key).
- `recipient_user_id`: Chave estrangeira (FK) apontando para o usuário destinatário (`users.id`).
- `notification_type`: O canal ou tipo da notificação (ex: e-mail, webhook). *Nota técnica: mapeado como `notification_type` para não conflitar com a palavra reservada `type` do Python.*
- `subject`: Título ou assunto da notificação.
- `body`: Conteúdo estruturado ou texto da mensagem.
- `status`: Estado atual da fila/disparo da notificação (ex: pendente, enviada, erro).
- `sent_at`: Data e hora exata em que o disparo ocorreu com sucesso para o destinatário.
- `error`: Texto descritivo do erro capturado caso o envio falhe na camada de rede ou provedor SMTP.
- `created_at`: Data e hora em que a notificação foi criada e enfileirada no sistema.

### EXPORTACAO_DADOS (`data_exports`)
*Conceito de Negócio: Pacote de dados estruturado gerado sob demanda para cumprimento de requisitos legais e LGPD (ex: Direito de Acesso ou Portabilidade do Titular). O arquivo final fica armazenado no cofre de objetos.*
- `id`: Identificador único da solicitação de exportação (Primary Key).
- `requested_by`: Chave estrangeira (FK) apontando para o usuário, DPO ou operador logado que requisitou o pacote (`users.id`).
- `subject_id`: Chave estrangeira (FK) opcional apontando para a entidade/pessoa específica da qual os dados estão sendo exportados (`persons.id`).
- `scope`: Objeto JSON com as regras, filtros ou o escopo de tempo utilizado para compilar o pacote de dados.
- `status`: Situação atual do processamento do pacote nos workers do Celery (padrão: `pending`).
- `file_hash`: Hash criptográfico SHA-256 do pacote (ZIP/JSON) para garantir a integridade do arquivo entregue ao titular.
- `storage_path`: Caminho interno indicando onde o arquivo físico está salvo dentro do *Object Storage* (MinIO/SeaweedFS).
- `error`: Registro de falha ou erro, caso o processamento do pacote sofra um *timeout* ou interrupção.
- `generated_at`: Data e hora da conclusão e geração efetiva do pacote (usado para aplicar regras de retenção/descarte temporal do arquivo).

## Tabelas Associativas (Resolução Física N:N)

### EVIDENCIA_PESSOA (`evidence_persons`)
*Resolução Física: Tabela associativa que resolve o relacionamento Muitos-para-Muitos (N:N) entre as entidades Evidência e Pessoa. Ela registra todas as pessoas identificadas em uma mesma raspagem/mídia, permitindo ponderar a relevância de cada vínculo.*
- `evidence_id`: Chave Primária Composta e Chave Estrangeira (FK) apontando para a evidência correspondente (`evidences.id`). Possui deleção em cascata (`ON DELETE CASCADE`).
- `person_id`: Chave Primária Composta e Chave Estrangeira (FK) apontando para a pessoa vinculada (`persons.id`). Possui deleção em cascata (`ON DELETE CASCADE`).
- `weight`: Valor numérico que armazena um snapshot do peso/confiança da relação no momento em que o vínculo foi gerado (útil para o renderizador ordenar as evidências mais importantes de uma pessoa sem precisar reprocessar algoritmos pesados).
- `created_at`: Data e hora em que a associação entre a evidência e a pessoa foi estabelecida pela esteira de ETL.

### VINCULO_PESSOA (`person_links`)
*Resolução Física: Tabela associativa que materializa as arestas do grafo de resolução de identidade entre registros da entidade Pessoa. Quando dois registros oriundos de buscas relacionadas representam potencialmente o mesmo indivíduo físico, o motor de correlação cria um vínculo ordenado entre eles para permitir deduplicação, consolidação e resolução canônica de identidade dentro do contexto investigativo.*
- `id`: Identificador único da aresta no grafo (Primary Key).
- `person_a_id`: Chave Estrangeira (FK) apontando para o primeiro registro de pessoa (`persons.id`). Possui deleção em cascata (`ON DELETE CASCADE`) e indexação física para otimização de travessias e consultas no grafo.
- `person_b_id`: Chave Estrangeira (FK) apontando para o segundo registro de pessoa (`persons.id`). O sistema impõe a regra física ordenada (`person_a_id < person_b_id`) combinada a uma restrição de unicidade (`UniqueConstraint`) para impedir duplicidade lógica da mesma aresta em sentidos opostos.
- `inquiry_id`: Chave Estrangeira (FK) opcional apontando para o inquérito (`inquiries.id`) que contextualiza o vínculo e permite isolar componentes do grafo por investigação.
- `similarity_score`: Valor numérico (*Numeric 4,3*) representando o grau matemático de similaridade e confiança de que os registros conectados representam o mesmo indivíduo.
- `algorithm`: Nome do algoritmo, heurística ou modelo utilizado pelo motor de correlação para calcular a similaridade (ex: `Jaro-Winkler`, `Cosine`, `Levenshtein`).
- `created_at`: Data e hora em que o mecanismo de resolução de identidade consolidou a aresta no grafo investigativo. 

## Relacionamentos e Resoluções Físicas

### Controles de Acesso e Conta
* **EQUIPE - possui - USUARIO:** Uma equipe tem vários usuários. *(Cardinalidade: 1:n)*
* **USUARIO - tem - SESSAO:** Um usuário tem várias sessões ativas. *(Cardinalidade: 1:n)*

### Fluxo Investigativo (Inquérito e Busca)
* **USUARIO - gerencia - INQUERITO:** Um usuário (`responsible_agent_id`) gerencia vários inquéritos. *(Cardinalidade: 1:n)*
* **INQUERITO - agrupa - BUSCA:** Um inquérito contém várias buscas. *(Cardinalidade: 1:n)*
* **USUARIO - realiza - BUSCA:** O usuário (`created_by`) dispara múltiplas buscas. *(Cardinalidade: 1:n)*
* **BUSCA - define - CRITERIO_BUSCA:** Uma busca é composta por vários parâmetros. *(Cardinalidade: 1:n)*

### Coleta e Evidências
* **BUSCA - gera - RESULTADO_COLETA_TEMPORARIA:** A busca produz dados temporários. *(Cardinalidade: 1:n)*
* **FONTE - provê - RESULTADO_COLETA_TEMPORARIA:** A fonte origina dados temporários (triagem). *(Cardinalidade: 1:n)*
* **BUSCA - consolida - RESULTADO_COLETA:** A busca retém os dados permanentes validados. *(Cardinalidade: 1:n)*
* **FONTE - provê - RESULTADO_COLETA:** A fonte é a origem dos resultados permanentes. *(Cardinalidade: 1:n)*
* **BUSCA - gera - EVIDENCIA:** A busca ancora as evidências físicas. *(Cardinalidade: 1:n)*
* **INQUERITO - agrupa - EVIDENCIA:** Atalho relacional (`inquiry_id`) para buscar todas as evidências de um caso. *(Cardinalidade: 1:n)*
* **USUARIO - coleta - EVIDENCIA:** Registro do usuário (`collected_by`) que fez a captura forense. *(Cardinalidade: 1:n)*
* **EVIDENCIA - substitui - EVIDENCIA:** Auto-relacionamento (`parent_evidence_id`) da cadeia de emendas do arquivo. *(Cardinalidade Lógica: 1:1)*

### Entidades e Grafos
* **BUSCA - identifica - PESSOA:** Uma busca extrai indivíduos normalizados. *(Cardinalidade: 1:n)*
* **PESSOA - ancora - EVIDENCIA:** Denormalização (`person_id` na Evidência) que aponta para o titular principal descoberto na raspagem. *(Cardinalidade: 1:n)*
* **EVIDENCIA - vincula - PESSOA:** Uma evidência pode citar múltiplas pessoas, e uma pessoa pode aparecer em várias evidências.
  * *Resolução Física: Tabela associativa `evidence_persons` (N:N).*
* **PESSOA - conecta - PESSOA:** Grafos de conexão (similaridade) entre indivíduos.
  * *Resolução Física: Tabela associativa `person_links` (N:N).*
* **INQUERITO - agrupa - VINCULO_PESSOA:** Atalho relacional (`inquiry_id`) para isolar o grafo por processo policial. *(Cardinalidade: 1:n)*

### Cadeia de Custódia e Dossiê
* **BUSCA - consolida - DOSSIE:** Uma busca gera dossiês em PDF (Múltiplas versões permitidas). *(Cardinalidade: 1:n)*
* **USUARIO - gera - DOSSIE:** Registro do usuário (`generated_by`) que solicitou o PDF. *(Cardinalidade: 1:n)*
* **DOSSIE - substitui - DOSSIE:** Auto-relacionamento (`parent_dossier_id`) criando a árvore de versões revisadas. *(Cardinalidade Lógica: 1:1)*

### Log, Telemetria e LGPD
* **FONTE - registra - SAUDE_FONTE_HISTORICO:** Snapshot periódico de latência e estabilidade. *(Cardinalidade: 1:n)*
* **USUARIO - registra - AUDITORIA:** Ações do usuário alimentam a trilha. *(Cardinalidade: 1:n)*
* **BUSCA - registra - AUDITORIA:** Atalho opcional (`search_id`) vinculando o log a uma busca. *(Cardinalidade: 1:n)*
* **EVIDENCIA - registra - AUDITORIA:** Atalho opcional (`evidence_id`) vinculando o log a uma evidência. *(Cardinalidade: 1:n)*
* **USUARIO - recebe - NOTIFICACAO:** Disparos de comunicação do sistema. *(Cardinalidade: 1:n)*
* **USUARIO - solicita - EXPORTACAO_DADOS:** Titulares ou operadores requisitando pacotes de dados. *(Cardinalidade: 1:n)*
* **PESSOA - alvo - EXPORTACAO_DADOS:** Atalho (`subject_id`) apontando de qual alvo os dados foram extraídos. *(Cardinalidade: 1:n)*

## Modelo Entidade-Relacionamento

![Diagrama Entidade-Relacionamento](../diagrams/Diagrama_Entidade_Relacionamento.png)

## Diagrama Lógico de Dados

![Diagrama Lógico de Dados](../diagrams/Diagrama_Logico_Dados.png)

## Fonte canônica para regeneração dos diagramas (#81)

Os dois PNGs acima são renderizados a partir do bloco `erDiagram` abaixo
usando `mermaid-cli`. O passo-a-passo de regeneração está em
`documentation/diagrams/REGENERATING_DIAGRAMS.md`.

```mermaid
erDiagram
    teams ||--o{ users : "possui"
    users ||--o{ user_sessions : "tem"
    users ||--o{ inquiries : "gerencia"
    users ||--o{ searches : "realiza"

    inquiries ||--o{ searches : "agrupa"
    searches ||--o{ search_criteria : "define"

    searches ||--o{ temporary_collection_results : "gera"
    sources ||--o{ temporary_collection_results : "prove"

    searches ||--o{ collection_results : "consolida"
    sources ||--o{ collection_results : "prove"

    searches ||--o{ persons : "extrai"

    persons ||--o{ evidences : "vincula_titular"
    searches ||--o{ evidences : "ancora"
    inquiries ||--o{ evidences : "agrupa"
    users ||--o{ evidences : "coleta"

    evidences ||--o{ evidences : "versiona"

    evidences ||--o{ evidence_persons : "tem"
    persons ||--o{ evidence_persons : "tem"

    persons ||--o{ person_links : "origem"
    persons ||--o{ person_links : "destino"
    inquiries ||--o{ person_links : "agrupa"

    searches ||--o{ dossiers : "gera"
    users ||--o{ dossiers : "solicita"
    dossiers ||--o{ dossiers : "versiona"

    sources ||--o{ scraper_health_history : "registra"

    searches ||--o{ audit_logs : "rastreia"
    evidences ||--o{ audit_logs : "rastreia"
    users ||--o{ audit_logs : "executa"

    users ||--o{ notifications : "recebe"

    users ||--o{ data_exports : "solicita"
    persons ||--o{ data_exports : "alvo"

    %% person_links:
    %% Ordered pair constraint: person_a_id < person_b_id
    %% UNIQUE(person_a_id, person_b_id)
    %% Append-only graph edges for forensic consistency

    users {
        int id PK
        string name
        string email
        string password_hash
        string status
        string role
        timestamptz last_login_at
        timestamptz locked_until
        int failed_login_count
        int team_id FK
        timestamptz created_at
        timestamptz updated_at
    }

    teams {
        int id PK
        string name
        timestamptz created_at
    }

    user_sessions {
        int id PK
        int user_id FK
        string refresh_token_hash
        timestamptz expires_at
        timestamptz revoked_at
        string ip
        string user_agent
        timestamptz created_at
    }

    inquiries {
        int id PK
        string code
        string status
        string minimization_profile
        int responsible_agent_id FK
        string inquiry_number
        string requesting_authority
        date deadline
        string classification
        timestamptz created_at
    }

    searches {
        int id PK
        int inquiry_id FK
        text query
        string status
        int created_by FK
        timestamptz created_at
    }

    search_criteria {
        int id PK
        int search_id FK
        string criterion_type
        text criterion_value
        timestamptz created_at
    }

    temporary_collection_results {
        int id PK
        int search_id FK
        int source_id FK
        string status
        json raw_data
        int size_bytes
        string content_hash
        int attempts
        text last_error
        timestamptz collected_at
        timestamptz expires_at
    }

    collection_results {
        int id PK
        int search_id FK
        int source_id FK
        string status
        json raw_data
        int size_bytes
        string content_hash
        int attempts
        text last_error
        timestamptz collected_at
        timestamptz created_at
    }

    evidences {
        int id PK
        int search_id FK
        int inquiry_id FK
        int collected_by FK
        string source
        text source_url
        text storage_path
        string sha256
        string content_type
        text tsa_token
        string tsa_cert_serial
        text tsa_cert_issuer
        timestamptz tsa_cert_not_after
        text tsa_url_used
        string verification_status
        int parent_evidence_id FK
        int person_id FK
        bool read_only
        timestamptz created_at
    }

    persons {
        int id PK
        int search_id FK
        string full_name_normalized
        string name_dedup_key
        string first_name
        string middle_names
        string surname
        string suffix
        json names_aliases
        json phones
        json emails
        json addresses
        json extras
        float confidence_score
        timestamptz created_at
        timestamptz updated_at
    }

    person_links {
        int id PK
        int person_a_id FK
        int person_b_id FK
        int inquiry_id FK
        numeric_4_3 similarity_score
        string algorithm
        timestamptz created_at
    }

    evidence_persons {
        int evidence_id PK,FK
        int person_id PK,FK
        float weight
        timestamptz created_at
    }

    dossiers {
        int id PK
        int search_id FK
        int parent_dossier_id FK
        int generated_by FK
        string status
        string classification
        bool is_latest_version
        json revision_metadata
        int size_bytes
        text tsa_token
        text storage_path
        string sha256
        timestamptz created_at
    }

    audit_logs {
        int id PK
        int search_id FK
        int evidence_id FK
        int user_id FK
        string actor
        string action
        string entity_type
        string entity_id
        string target_table
        string source_ip
        text user_agent
        json payload
        string prev_hash
        string row_hash
        timestamptz created_at
    }

    sources {
        int id PK
        string name
        string type
        bool is_active
        int priority
        string health_status
        float success_rate
        int avg_latency_ms
        int total_attempts
        int total_successes
        int consecutive_failures
        timestamptz last_check_at
        text last_failure_reason
        json supports
        string requires_role
        bool needs_browser
        bool requires_residential_proxy
        timestamptz created_at
    }

    scraper_health_history {
        int id PK
        int source_id FK
        timestamptz sampled_at
        string health_status
        float success_rate
        int avg_latency_ms
        text last_failure_reason
    }

    scraper_health {
        int id PK
        string scraper_name
        string status
        timestamptz last_check_at
        text message
        timestamptz created_at
        timestamptz updated_at
    }

    notifications {
        int id PK
        int recipient_user_id FK
        string notification_type
        string subject
        text body
        string status
        timestamptz sent_at
        text error
        timestamptz created_at
    }

    data_exports {
        int id PK
        int requested_by FK
        int subject_id FK
        json scope
        string status
        string file_hash
        text storage_path
        text error
        timestamptz generated_at
    }
```
