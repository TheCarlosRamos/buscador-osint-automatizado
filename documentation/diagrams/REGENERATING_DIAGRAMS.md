# Regenerating the architecture and data-model diagrams

The PNGs under this directory are rendered from mermaid sources kept in two markdown files:

| PNG | Source markdown | Source block |
|---|---|---|
| `Diagrama_01_Infraestrutura.png` | `Diagramas_Buscador_OSINT.md` | first ` ```mermaid ` block |
| `Diagrama_02_Arquitetura.png` | `Diagramas_Buscador_OSINT.md` | second ` ```mermaid ` block |
| `Diagrama_03_Ciclo_Desenvolvimento.png` | `Diagramas_Buscador_OSINT.md` | third ` ```mermaid ` block |
| `Diagrama_Logico_Dados.png` | `database/MODELAGEM_BANCO_DADOS.md` | the `erDiagram` block |
| `Diagrama_Entidade_Relacionamento.png` | `database/MODELAGEM_BANCO_DADOS.md` | the `erDiagram` block (rendered with the default theme) |

`Diagrama_Logico_Dados` and `Diagrama_Entidade_Relacionamento` share the same `erDiagram` source — the two PNGs differ only in the mermaid theme. Mermaid is the canonical source going forward; the BRModelo `.brm` files that produced the original logical/ER diagrams are not checked in and the team agreed to standardise on mermaid in #81.

## Prerequisites

- Node.js 20+ recommended (mermaid-cli 11.x requires it; 18.x emits warnings but still runs).
- No global install needed — `npx` pulls `@mermaid-js/mermaid-cli` on demand.
- Either Chrome or Chromium installed locally so puppeteer (used by mmdc) can launch a headless browser. macOS / most Linux distros already have one.

## Quick re-render (all four diagrams)

From the repository root:

```bash
mkdir -p /tmp/mermaid_render

# 1. Architecture diagrams (mermaid blocks 1 and 2 inside Diagramas_Buscador_OSINT.md).
sed -n '12,94p'   documentation/diagrams/Diagramas_Buscador_OSINT.md > /tmp/mermaid_render/diagrama_01.mmd
sed -n '104,221p' documentation/diagrams/Diagramas_Buscador_OSINT.md > /tmp/mermaid_render/diagrama_02.mmd

# 2. Data-model diagram (the erDiagram block at the bottom of MODELAGEM_BANCO_DADOS.md).
#    The exact line range may shift if the doc grows; use `grep -n '^```' ...` to confirm.
sed -n '285,454p' documentation/database/MODELAGEM_BANCO_DADOS.md > /tmp/mermaid_render/erdiagram.mmd

# 3. Render with mermaid-cli (npx auto-installs the CLI).
cd /tmp/mermaid_render
npx -y -p @mermaid-js/mermaid-cli mmdc -i diagrama_01.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_01_Infraestrutura.png"        -s 2 -t default
npx -y -p @mermaid-js/mermaid-cli mmdc -i diagrama_02.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_02_Arquitetura.png"           -s 2 -t default
npx -y -p @mermaid-js/mermaid-cli mmdc -i erdiagram.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_Entidade_Relacionamento.png"  -s 2 -t default
npx -y -p @mermaid-js/mermaid-cli mmdc -i erdiagram.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_Logico_Dados.png"             -s 2 -t neutral
cd "$OLDPWD"
```

The `-s 2` flag doubles the output resolution (the renderer downscales the SVG to a 2× PNG). Drop it if the output is too large for your viewer.

## Verifying the regen (acceptance from #81)

```bash
for png in documentation/diagrams/Diagrama_01_Infraestrutura.png \
           documentation/diagrams/Diagrama_02_Arquitetura.png \
           documentation/diagrams/Diagrama_Logico_Dados.png \
           documentation/diagrams/Diagrama_Entidade_Relacionamento.png; do
    echo "=== $png ==="
    strings "$png" | grep -iE "MFA|TOTP|totpSegredo" || echo "  clean"
done
```

Every PNG should print `clean`. Any match means a stale render or an upstream source still referencing the dropped MFA flow — open a follow-up issue.

## When to regenerate

- The `.md` mermaid source changed.
- A new entity / relationship was added to `MODELAGEM_BANCO_DADOS.md`.
- An existing source attribute / connection was renamed.

Plain prose changes to the surrounding markdown do **not** require a regen — only the mermaid-block contents do.
