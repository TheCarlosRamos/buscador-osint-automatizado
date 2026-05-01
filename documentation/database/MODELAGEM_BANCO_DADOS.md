# Modelagem de Banco de Dados

## Entidades

- USUARIO
- BUSCA
- CRITERIO_BUSCA
- RESULTADO_COLETA_TEMPORARIA
- RESULTADO_COLETA
- EVIDENCIA
- AUDITORIA
- DOSSIE
- SESSAO
- INQUERITO
- FONTE
- PESSOA
- NOTIFICACAO
- EXPORTACAO_DADOS

## Atributos

### USUARIO

- idUsuario
- nome
- email
- senhaHash
- status
- papel (ENUM: INVESTIGADOR, SUPERVISOR, ADMINISTRADOR)
- ultimoLogin
- bloqueadoAte
- criadoEm
- atualizadoEm

### BUSCA

- idBusca
- idUsuario
- idInquerito
- status
- criadoEm
- concluidaEm

### CRITERIO_BUSCA

- idCriterio
- idBusca
- tipoCriterio
- valorCriterio

### RESULTADO_COLETA_TEMPORARIA

- idResultado
- idBusca
- idFonte
- status
- dadosBrutosJSON
- tamanhoBytes
- hashConteudo
- tentativas
- ultimoErro
- coletadoEm
- expiraEm

### RESULTADO_COLETA

- idResultado
- idBusca
- idFonte
- status
- dadosBrutosJSON
- tamanhoBytes
- hashConteudo
- tentativas
- ultimoErro
- coletadoEm

### EVIDENCIA

- idEvidencia
- idResultado
- idColetadoPor
- hashArquivo
- tokenTempo
- caminhoStorage
- coletadoEm
- somenteLeitura
- urlOrigem
- tipoConteudo
- tsaTokenRfc3161
- verificadoEm
- statusVerificacao

### DOSSIE

- idDossie
- idBusca
- idGeradoPor
- status
- classificacao
- tamanhoBytes
- tsaTokenRfc3161
- caminhoStorage
- hash
- criadoEm

### AUDITORIA

- idAuditoria
- idUsuario
- acao
- tabelaAlvo
- idTabelaAlvo
- detalhesJSON
- ipOrigem
- userAgent
- idEvidencia
- criadoEm

### SESSAO
- idSessao
- idUsuario
- refreshTokenHash
- expiraEm
- revogadaEm
- ip
- userAgent

### INQUERITO
- idInquerito
- numeroInquerito
- autoridadeRequisitante
- prazo
- classificacao
- idAgenteResponsavel
- status
- criadoEm

### FONTE
- idFonte
- nome
- tipo
- ativa
- prioridade
- statusSaude
- taxaSucesso
- tempoMedioMs
- ultimaVerificacao

### PESSOA
- idPessoa
- idBusca
- nomeNormalizado
- dedupKey
- aliasJSON
- telefonesJSON
- emailsJSON
- enderecosJSON
- scoreConfianca
- criadoEm
- atualizadoEm

### NOTIFICACAO
- idNotificacao
- idDestinatario
- tipo
- assunto
- corpo
- status
- enviadoEm
- erro
- criadoEm

### EXPORTACAO_DADOS
- idExportacao
- idSolicitante
- idTitular
- escopoJSON
- status
- hashArquivo
- caminhoStorage
- geradoEm

## Relacionamentos

### USUARIO - tem - SESSAO

Um usuário pode ter várias sessões ativas, mas cada sessão pertence a um único usuário.

Cardinalidade: 1:n

### USUARIO - cria - INQUERITO

Um usuário pode criar vários inquéritos, mas cada inquérito é criado por um único usuário.

Cardinalidade: 1:n

### USUARIO - realiza - BUSCA

Um usuário pode realizar várias buscas, mas cada busca é feita por um único usuário.

Cardinalidade: 1:n

### INQUERITO - agrupa - BUSCA

Um inquérito pode agrupar várias buscas, mas cada busca pertence a um único inquérito.

Cardinalidade: 1:n

### BUSCA - define - CRITERIO_BUSCA

Uma busca pode ter vários critérios, mas cada critério pertence a uma única busca.

Cardinalidade: 1:n

### BUSCA - gera - RESULTADO_COLETA_TEMPORARIA

Uma busca pode gerar vários resultados, mas cada resultado pertence a uma única busca.

Cardinalidade: 1:n

### RESULTADO_COLETA_TEMPORARIA - gera - RESULTADO_COLETA

Um resultado temporário pode gerar um resultado, e cada resultado está associado a um único resultado temporário.

Cardinalidade: 1:1

### RESULTADO_COLETA - referencia - FONTE

Vários resultados podem vir da mesma fonte, mas cada resultado referencia uma única fonte.

Cardinalidade: n:1

### RESULTADO_COLETA - origina - EVIDENCIA

Um resultado pode gerar várias evidências, mas cada evidência está associada a um único resultado.

Cardinalidade: 1:n

### BUSCA - identifica - PESSOA

Uma busca pode identificar várias pessoas, mas cada pessoa está associada a uma única busca.

Cardinalidade: 1:n

### BUSCA - consolida - DOSSIE

Uma busca consolida um dossiê final, e cada dossiê pertence a uma única busca.

Cardinalidade: 1:0..1

### USUARIO - registra - AUDITORIA

Um usuário pode gerar vários registros de auditoria, mas cada registro pertence a um único usuário.

Cardinalidade: 1:n

### USUARIO - recebe - NOTIFICACAO

Um usuário pode receber várias notificações, mas cada notificação tem um único destinatário.

Cardinalidade: 1:n

### USUARIO - solicita - EXPORTACAO_DADOS

Um usuário pode solicitar várias exportações de dados, mas cada exportação tem um único solicitante.

Cardinalidade: 1:n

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
    USUARIO ||--o{ SESSAO : tem
    USUARIO ||--o{ INQUERITO : cria
    USUARIO ||--o{ BUSCA : realiza
    USUARIO ||--o{ AUDITORIA : registra
    USUARIO ||--o{ NOTIFICACAO : recebe
    USUARIO ||--o{ EXPORTACAO_DADOS : solicita
    INQUERITO ||--o{ BUSCA : agrupa
    BUSCA ||--o{ CRITERIO_BUSCA : define
    BUSCA ||--o{ RESULTADO_COLETA_TEMPORARIA : gera
    BUSCA ||--o{ PESSOA : identifica
    BUSCA ||--o| DOSSIE : consolida
    RESULTADO_COLETA_TEMPORARIA ||--|| RESULTADO_COLETA : promove
    FONTE ||--o{ RESULTADO_COLETA : alimenta
    RESULTADO_COLETA ||--o{ EVIDENCIA : origina

    USUARIO {
        int idUsuario PK
        string email UK
        string nome
        string senhaHash
        string status
        string papel "INVESTIGADOR | SUPERVISOR | ADMINISTRADOR"
        timestamptz ultimoLogin
        timestamptz bloqueadoAte
        timestamptz criadoEm
        timestamptz atualizadoEm
    }
    SESSAO {
        int idSessao PK
        int idUsuario FK
        string refreshTokenHash UK
        timestamptz expiraEm
        timestamptz revogadaEm
        string ip
        string userAgent
    }
    INQUERITO {
        int idInquerito PK
        string numeroInquerito UK
        string autoridadeRequisitante
        date prazo
        string classificacao
        int idAgenteResponsavel FK
        string status
        timestamptz criadoEm
    }
    BUSCA {
        int idBusca PK
        int idUsuario FK
        int idInquerito FK
        string status
        timestamptz criadoEm
        timestamptz concluidaEm
    }
    CRITERIO_BUSCA {
        int idCriterio PK
        int idBusca FK
        string tipoCriterio
        string valorCriterio
    }
    RESULTADO_COLETA_TEMPORARIA {
        int idResultado PK
        int idBusca FK
        int idFonte FK
        string status
        json dadosBrutosJSON
        int tamanhoBytes
        string hashConteudo
        int tentativas
        text ultimoErro
        timestamptz coletadoEm
        timestamptz expiraEm
    }
    RESULTADO_COLETA {
        int idResultado PK
        int idBusca FK
        int idFonte FK
        string status
        json dadosBrutosJSON
        int tamanhoBytes
        string hashConteudo
        int tentativas
        text ultimoErro
        timestamptz coletadoEm
    }
    FONTE {
        int idFonte PK
        string nome UK
        string tipo
        bool ativa
        int prioridade
        string statusSaude
        decimal taxaSucesso
        int tempoMedioMs
        timestamptz ultimaVerificacao
    }
    EVIDENCIA {
        int idEvidencia PK
        int idResultado FK
        int idColetadoPor FK
        string hashArquivo
        string tokenTempo
        text caminhoStorage
        timestamptz coletadoEm
        bool somenteLeitura
        text urlOrigem
        string tipoConteudo
        text tsaTokenRfc3161
        timestamptz verificadoEm
        string statusVerificacao
    }
    DOSSIE {
        int idDossie PK
        int idBusca FK
        int idGeradoPor FK
        string status
        string classificacao
        int tamanhoBytes
        text tsaTokenRfc3161
        text caminhoStorage
        string hash
        timestamptz criadoEm
    }
    AUDITORIA {
        int idAuditoria PK
        int idUsuario FK
        string acao
        string tabelaAlvo
        int idTabelaAlvo
        json detalhesJSON
        string ipOrigem
        text userAgent
        int idEvidencia FK
        timestamptz criadoEm
    }
    PESSOA {
        int idPessoa PK
        int idBusca FK
        string nomeNormalizado
        string dedupKey
        json aliasJSON
        json telefonesJSON
        json emailsJSON
        json enderecosJSON
        decimal scoreConfianca
        timestamptz criadoEm
        timestamptz atualizadoEm
    }
    NOTIFICACAO {
        int idNotificacao PK
        int idDestinatario FK
        string tipo
        string assunto
        text corpo
        string status
        timestamptz enviadoEm
        text erro
        timestamptz criadoEm
    }
    EXPORTACAO_DADOS {
        int idExportacao PK
        int idSolicitante FK
        int idTitular FK
        json escopoJSON
        string status
        string hashArquivo
        text caminhoStorage
        timestamptz geradoEm
    }
```
