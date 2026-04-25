# Modelagem de Banco de Dados

## Entidades

- USUARIO
- BUSCA
- CRITERIO_BUSCA
- RESULTADO_COLETA_TEMPORARIA
- RESULTADO_COLETA
- EVIDENCIA
- AUDITORIA
- DOSSIER

## Atributos

### USUARIO

- idUsuario
- nome
- email
- senhaHash
- status
- criadoEm

### BUSCA

- idBusca
- idUsuario
- criadoEm

### CRITERIO_BUSCA

- idCriterio
- idBusca
- tipoCriterio
- valorCriterio

### RESULTADO_COLETA_TEMPORARIA

- idResultado
- idBusca
- fonte
- status
- dadosBrutosJSON
- coletadoEm

### RESULTADO_COLETA

- idResultado
- idBusca
- fonte
- status
- dadosBrutosJSON
- coletadoEm

### EVIDENCIA

- idEvidencia
- idResultado
- hashArquivo
- tokenTempo
- caminhoStorage
- coletadoEm
- somenteLeitura

### DOSSIER

- idDossier
- idBusca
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
- criadoEm

## Relacionamentos

### USUARIO - realiza - BUSCA

Um usuário pode realizar várias buscas, mas cada busca é feita por um único usuário.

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

### RESULTADO_COLETA - origina - EVIDENCIA

Um resultado pode gerar várias evidências, mas cada evidência está associada a um único resultado.

Cardinalidade: 1:n

### BUSCA - consolida - DOSSIER

Uma busca consolida um dossiê final, e cada dossiê pertence a uma única busca.

Cardinalidade: 1:1

### USUARIO - registra - AUDITORIA

Um usuário pode gerar vários registros de auditoria, mas cada registro pertence a um único usuário.

Cardinalidade: 1:n

## Modelo Entidade-Relacionamento

![Diagrama Entidade-Relacionamento](../diagrams/Diagrama_Entidade_Relacionamento.png)

## Diagrama Lógico de Dados

![Diagrama Lógico de Dados](../diagrams/Diagrama_Logico_Dados.png)
