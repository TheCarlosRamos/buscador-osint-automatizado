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

## Quick re-render (all five diagrams)

From the repository root. Block extraction is **delimiter-based** (not by line numbers) so adding prose around the mermaid blocks doesn't break the regen — every block bounded by ` ```mermaid ` ... ` ``` ` is addressable by its index in the file:

```bash
mkdir -p /tmp/mermaid_render

# extract_block <markdown-file> <1-based-block-index>
extract_block() {
    awk -v target="$2" '
        /^```mermaid[[:space:]]*$/ { n++; if (n == target) { inside = 1; next } }
        /^```[[:space:]]*$/ { if (inside) { exit } }
        inside { print }
    ' "$1"
}

# 1. Architecture diagrams (3 mermaid blocks inside Diagramas_Buscador_OSINT.md).
extract_block documentation/diagrams/Diagramas_Buscador_OSINT.md 1 > /tmp/mermaid_render/diagrama_01.mmd
extract_block documentation/diagrams/Diagramas_Buscador_OSINT.md 2 > /tmp/mermaid_render/diagrama_02.mmd
extract_block documentation/diagrams/Diagramas_Buscador_OSINT.md 3 > /tmp/mermaid_render/diagrama_03.mmd

# 2. Data-model diagram (the erDiagram block at the bottom of MODELAGEM_BANCO_DADOS.md).
extract_block documentation/database/MODELAGEM_BANCO_DADOS.md 1 > /tmp/mermaid_render/erdiagram.mmd

# 3. Render with mermaid-cli (npx auto-installs the CLI).
cd /tmp/mermaid_render
npx -y -p @mermaid-js/mermaid-cli mmdc -i diagrama_01.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_01_Infraestrutura.png"        -s 2 -t default
npx -y -p @mermaid-js/mermaid-cli mmdc -i diagrama_02.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_02_Arquitetura.png"           -s 2 -t default
npx -y -p @mermaid-js/mermaid-cli mmdc -i diagrama_03.mmd \
    -o "$OLDPWD/documentation/diagrams/Diagrama_03_Ciclo_Desenvolvimento.png" -s 2 -t default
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
           documentation/diagrams/Diagrama_03_Ciclo_Desenvolvimento.png \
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
