# Mock dossiers dynamic import handoff

Contexto: a issue pediu para voltar a carregar o catálogo de mock dossiers de forma lazy, para que o fixture ficasse fora do fluxo normal do bundle e só fosse carregado no caminho de mock.

## O que foi alterado

- [frontend/src/api/dossiers.ts](../src/api/dossiers.ts) voltou a expor `loadMockCatalog` como função assíncrona.
- `loadMockCatalog()` agora faz `await import('./mock-dossiers-data')` e retorna `MOCK_DOSSIER_DETAILS` apenas quando o branch de mock realmente precisa do catálogo.
- `listDossiers()` e `getDossierById()` voltaram a usar `await loadMockCatalog()`.
- O catálogo de mock continua respeitando `readMockEmptyDossiersFlag()` antes de importar o fixture.

## Validações feitas

- Vitest do fluxo de dossiers passou:
  - `npm run test:run -- src/api/dossiers.test.ts src/dossiers/DossiersListPage.test.tsx src/dossiers/DossierDetailPage.test.tsx`
- Build do frontend passou:
  - `npm run build`
- O build emitiu chunk separado para o fixture:
  - `dist/assets/mock-dossiers-data-*.js`
- O bundle principal não contém o texto do fixture:
  - busca por `Acme Ltda` em `dist/assets/index-*.js` retornou `0`

## Observação importante

- O build atual ainda mostra um aviso de `INEFFECTIVE_DYNAMIC_IMPORT` para `mock-search-events.ts`, mas isso é um caminho diferente do catálogo de dossiers e não impede o objetivo desta issue.

## Como revisar

1. Conferir [frontend/src/api/dossiers.ts](../src/api/dossiers.ts).
2. Conferir [frontend/docs/architecture-overview.md](architecture-overview.md) para o fluxo geral da camada de API.
3. Rodar `npm run build` e verificar `dist/assets/`.
4. Rodar os testes de Vitest e, se necessário, os testes e2e do frontend.
