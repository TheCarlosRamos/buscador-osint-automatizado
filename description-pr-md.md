# PR — Identidade visual Difraudes / CORF / PCDF (frontend)

## Contexto

Esta alteração alinha a interface do frontend à identidade solicitada para o sistema **Difraudes / CORF / PCDF**: nome institucional unificado, uso do brasão da PCDF na barra lateral e na tela de login, e paleta visual centrada em **preto, branco e dourado**, substituindo o destaque azul anterior.

## O que mudou

### Nome e título da aplicação

- Título da aba do navegador em `frontend/index.html`: **Difraudes — CORF / PCDF**.
- Login: subtítulo institucional **CORF / PCDF** e título principal **Difraudes**; demais páginas passam a usar o eyebrow **Difraudes · CORF / PCDF** onde antes aparecia “PCDF · OSINT”.

### Logo (brasão PCDF)

- **Sidebar** (`Sidebar.tsx` + `layout.css`): inclusão da imagem `frontend/src/design-system/assets/20-brasao_PCDF.png` com tamanho e alinhamento adequados ao bloco de marca.
- **Login** (`LoginPage.tsx` + `auth-pages.css`): mesma imagem como elemento central de branding acima do formulário.

### Paleta e tokens

- **`frontend/src/index.css`**: variáveis CSS de fundo, marca, texto, bordas e estados informativos recalibradas para tons de preto/cinza, texto claro e **dourado** (`#c9a14a` e hover coerente); fundo da página com realce dourado suave em gradiente radial.
- **`components.css`**: botão secundário, foco de inputs e cartão elevado ajustados ao anel e bordas douradas.
- **`layout.css`**: sidebar e link ativo com acabamento preto/dourado; topbar com separador alinhado à nova paleta.
- **`dossiers-pages.css`**: links de navegação, foco de selects e cor da linha do sparkline alinhados ao dourado da marca.

## Como testar

1. Na raiz do frontend: `npm install` (se necessário) e `npm run dev`.
2. Abrir `/login` e confirmar brasão, títulos e contraste do cartão.
3. Autenticar e verificar sidebar (logo, texto “Difraudes · CORF / PCDF”, item ativo em dourado).
4. Percorrer algumas rotas (buscas, dossiês, admin se aplicável) e conferir eyebrows e legibilidade geral.

## Checklist

- [ ] Nenhum segredo ou credencial incluído no diff.
- [ ] Imagens e textos institucionais condizentes com o uso acordado do brasão PCDF.

## Referência de asset

- `frontend/src/design-system/assets/20-brasao_PCDF.png`
