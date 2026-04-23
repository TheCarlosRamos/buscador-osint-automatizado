
import { useState, useEffect } from 'react';
import ForceGraph2D from 'react-force-graph-2d';
import axios from 'axios';

const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';

const COLORS = {
  black: '#111111',
  darkGray: '#1c1c1c',
  gold: '#c8a84b',
  goldDark: '#a8893a',
  goldLight: '#f5e9c0',
  white: '#ffffff',
  lightGray: '#f4f4f4',
  midGray: '#cccccc',
  textDark: '#222222',
};

const SEARCH_TYPES = [
  { key: 'NAME',  label: 'Nome',      placeholder: 'Ex: João Silva',          hint: 'Nome completo ou parcial' },
  { key: 'CPF',   label: 'CPF',       placeholder: 'Ex: 000.000.000-00',      hint: 'CPF com ou sem pontuação' },
  { key: 'EMAIL', label: 'E-mail',    placeholder: 'Ex: joao@email.com',      hint: 'Endereço de e-mail completo' },
  { key: 'PHONE', label: 'Telefone',  placeholder: 'Ex: +5561999990000',      hint: 'Com código de país e DDD' },
];

const SOURCE_ICONS = {
  google: '🔍', instagram: '📸', jusbrasil: '⚖️',
  dou: '📰', dodf: '📋', wikipedia: '📖',
  tiktok: '🎵', kwai: '🎬', linkedin: '💼', facebook: '👤',
};

// ── Estilos ────────────────────────────────────────────────────────────────
const s = {
  page: { fontFamily: "'Segoe UI', Arial, sans-serif", minHeight: '100vh', backgroundColor: COLORS.lightGray, color: COLORS.textDark },

  topBar: { backgroundColor: COLORS.black, padding: '0 40px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', height: 80 },
  logoArea: { display: 'flex', alignItems: 'center', gap: 16 },
  logoText: { display: 'flex', flexDirection: 'column' },
  logoTitle: { color: COLORS.gold, fontSize: 18, fontWeight: 700, letterSpacing: 1, lineHeight: 1.2 },
  logoSub: { color: COLORS.midGray, fontSize: 11, letterSpacing: 2, textTransform: 'uppercase', marginTop: 2 },
  systemBadge: { backgroundColor: COLORS.gold, color: COLORS.black, padding: '6px 14px', borderRadius: 3, fontSize: 12, fontWeight: 700, letterSpacing: 1, textTransform: 'uppercase' },

  navBar: { backgroundColor: COLORS.gold, padding: '10px 40px', display: 'flex', alignItems: 'center', gap: 6 },
  navLabel: { color: COLORS.black, fontSize: 13, fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.5 },
  navSep: { color: COLORS.black, opacity: 0.5, margin: '0 4px' },
  navCurrent: { color: COLORS.black, fontSize: 13 },

  main: { maxWidth: 1100, margin: '0 auto', padding: '32px 20px' },

  // Card de busca
  searchCard: { backgroundColor: COLORS.white, borderRadius: 4, boxShadow: '0 2px 8px rgba(0,0,0,0.10)', padding: '28px 32px', marginBottom: 24, borderTop: `4px solid ${COLORS.gold}` },
  searchTitle: { fontSize: 15, fontWeight: 700, color: COLORS.black, marginBottom: 4, textTransform: 'uppercase', letterSpacing: 0.5 },
  searchDesc: { fontSize: 13, color: '#666', marginBottom: 20 },

  // Abas de tipo
  tabsRow: { display: 'flex', gap: 6, marginBottom: 16, flexWrap: 'wrap' },
  tab: { padding: '7px 18px', border: `1.5px solid ${COLORS.midGray}`, borderRadius: 3, fontSize: 13, fontWeight: 600, cursor: 'pointer', backgroundColor: COLORS.lightGray, color: '#555', transition: 'all 0.15s', letterSpacing: 0.3 },
  tabActive: { padding: '7px 18px', border: `1.5px solid ${COLORS.gold}`, borderRadius: 3, fontSize: 13, fontWeight: 700, cursor: 'pointer', backgroundColor: COLORS.gold, color: COLORS.black, letterSpacing: 0.3 },
  tabHint: { fontSize: 12, color: '#888', marginBottom: 12 },

  searchRow: { display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' },
  input: { flex: 1, minWidth: 260, padding: '11px 16px', border: `1px solid ${COLORS.midGray}`, borderRadius: 3, fontSize: 15, outline: 'none', color: COLORS.textDark, backgroundColor: COLORS.lightGray },
  btn: { padding: '11px 28px', backgroundColor: COLORS.gold, color: COLORS.black, border: 'none', borderRadius: 3, fontSize: 14, fontWeight: 700, cursor: 'pointer', letterSpacing: 0.5, textTransform: 'uppercase' },
  btnDisabled: { padding: '11px 28px', backgroundColor: COLORS.midGray, color: '#888', border: 'none', borderRadius: 3, fontSize: 14, fontWeight: 700, cursor: 'not-allowed', letterSpacing: 0.5, textTransform: 'uppercase' },
  tokenMsg: { fontSize: 12, color: '#888', marginTop: 8 },

  // Status
  statusBar: { display: 'flex', alignItems: 'center', gap: 10, padding: '12px 20px', backgroundColor: '#fff8e1', border: `1px solid ${COLORS.gold}`, borderRadius: 3, marginBottom: 20, fontSize: 14 },
  spinner: { width: 18, height: 18, border: `3px solid ${COLORS.gold}`, borderTop: '3px solid transparent', borderRadius: '50%', animation: 'spin 0.8s linear infinite', flexShrink: 0 },

  // Resultados
  resultsHeader: { display: 'flex', alignItems: 'center', gap: 12, marginBottom: 18 },
  resultsTitle: { fontSize: 15, fontWeight: 700, color: COLORS.black, textTransform: 'uppercase', letterSpacing: 0.5 },
  resultsBadge: { backgroundColor: COLORS.gold, color: COLORS.black, borderRadius: 12, padding: '2px 12px', fontSize: 13, fontWeight: 700 },

  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(330px, 1fr))', gap: 18, marginBottom: 28 },

  card: { backgroundColor: COLORS.white, borderRadius: 4, boxShadow: '0 1px 4px rgba(0,0,0,0.08)', overflow: 'hidden', borderTop: `3px solid ${COLORS.gold}` },
  cardHead: { backgroundColor: COLORS.black, padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 8 },
  cardTitle: { color: COLORS.gold, fontWeight: 700, fontSize: 13, textTransform: 'uppercase', letterSpacing: 0.8 },
  cardCount: { color: COLORS.midGray, fontSize: 12, marginLeft: 'auto' },
  cardBody: { padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 },

  item: { borderBottom: `1px solid ${COLORS.lightGray}`, paddingBottom: 10 },
  field: { fontSize: 13, color: COLORS.textDark, marginBottom: 2, lineHeight: 1.5 },
  label: { fontWeight: 600, color: '#555', marginRight: 4 },
  link: { color: COLORS.goldDark, textDecoration: 'none', wordBreak: 'break-all', fontSize: 12 },
  note: { fontSize: 11, color: '#999', fontStyle: 'italic', marginTop: 2 },

  // Evidência
  evidenceBox: { marginTop: 8, padding: '8px 10px', backgroundColor: COLORS.lightGray, borderRadius: 3, border: `1px solid ${COLORS.midGray}` },
  evidenceTitle: { fontSize: 11, fontWeight: 700, color: '#555', textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 },
  evidenceImg: { width: '100%', borderRadius: 2, border: `1px solid ${COLORS.midGray}`, cursor: 'pointer', display: 'block' },
  evidenceMeta: { fontSize: 10, color: '#888', marginTop: 4, wordBreak: 'break-all' },
  evidenceError: { fontSize: 11, color: '#c00' },

  // Grafo
  graphCard: { backgroundColor: COLORS.white, borderRadius: 4, boxShadow: '0 2px 8px rgba(0,0,0,0.10)', padding: '20px 24px', borderTop: `4px solid ${COLORS.gold}` },
  graphTitle: { fontSize: 14, fontWeight: 700, color: COLORS.black, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 14 },
  graphBox: { height: 340, border: `1px solid ${COLORS.midGray}`, borderRadius: 3, overflow: 'hidden', backgroundColor: '#fafafa' },
  graphMeta: { marginTop: 8, fontSize: 12, color: '#888' },

  empty: { textAlign: 'center', padding: '40px 20px', color: '#999' },

  footer: { backgroundColor: COLORS.black, padding: '18px 40px', textAlign: 'center', color: '#555', fontSize: 12, marginTop: 48, letterSpacing: 0.5 },
  footerGold: { color: COLORS.gold, fontWeight: 600 },
};

// ── Componente de evidência ────────────────────────────────────────────────
function EvidenceBlock({ evidence }) {
  if (!evidence) return null;
  if (evidence.error) return (
    <div style={s.evidenceBox}>
      <div style={s.evidenceTitle}>Evidencia</div>
      <div style={s.evidenceError}>Nao capturada: {evidence.error}</div>
    </div>
  );
  const imgUrl = `${API_URL}${evidence.evidence_url}`;
  return (
    <div style={s.evidenceBox}>
      <div style={s.evidenceTitle}>Evidencia Capturada</div>
      <a href={imgUrl} target="_blank" rel="noopener noreferrer">
        <img src={imgUrl} alt="Screenshot de evidencia" style={s.evidenceImg} />
      </a>
      <div style={s.evidenceMeta}>
        Hash SHA-256: {evidence.hash ? evidence.hash.slice(0, 32) + '...' : '-'}
      </div>
    </div>
  );
}

// ── App principal ──────────────────────────────────────────────────────────
export default function App() {
  const [searchType, setSearchType] = useState('NAME');
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadingMsg, setLoadingMsg] = useState('');
  const [graph, setGraph] = useState({ nodes: [{ id: 'Investigado' }], links: [] });
  const [token, setToken] = useState(null);

  useEffect(() => {
    axios.post(`${API_URL}/login`)
      .then(r => setToken(r.data.access_token))
      .catch(e => console.error('Erro ao obter token:', e));
  }, []);

  const handleSearch = async () => {
    if (!query || !token) return;
    setLoading(true);
    setResults(null);
    setLoadingMsg('Iniciando busca...');

    try {
      const response = await axios.post(
        `${API_URL}/search`,
        { query, search_type: searchType },
        { headers: { Authorization: `Bearer ${token}` } }
      );

      const taskId = response.data.task_id;
      let attempts = 0;
      const maxAttempts = 60;

      const poll = async () => {
        try {
          attempts++;
          setLoadingMsg(`Coletando dados em fontes abertas... (${attempts * 3}s)`);
          const { data } = await axios.get(`${API_URL}/task/${taskId}`);

          if (data.status === 'SUCCESS') {
            setResults(data.result);
            if (data.result?.graph) {
              setGraph({
                nodes: data.result.graph.nodes || [],
                links: (data.result.graph.edges || []).map(e => ({ source: e.source, target: e.target })),
              });
            }
            setLoading(false);
            setLoadingMsg('');
          } else if (data.status === 'ERROR') {
            setLoading(false);
            setLoadingMsg('');
          } else if (attempts < maxAttempts) {
            setTimeout(poll, 3000);
          } else {
            setLoading(false);
            setLoadingMsg('');
          }
        } catch {
          if (attempts < maxAttempts) setTimeout(poll, 3000);
          else { setLoading(false); setLoadingMsg(''); }
        }
      };

      poll();
    } catch (e) {
      console.error('Search error:', e);
      setLoading(false);
      setLoadingMsg('');
    }
  };

  const handleKeyDown = e => { if (e.key === 'Enter' && !loading && token) handleSearch(); };

  const currentType = SEARCH_TYPES.find(t => t.key === searchType);

  const renderResults = () => {
    if (!results?.results?.length) {
      return <div style={s.empty}><p style={{ fontSize: 16, fontWeight: 600 }}>Nenhum resultado encontrado</p><p style={{ fontSize: 13 }}>Tente outros termos ou verifique a consulta.</p></div>;
    }

    const bySource = {};
    results.results.forEach(item => {
      const src = item.source || 'desconhecido';
      if (!bySource[src]) bySource[src] = [];
      bySource[src].push(item);
    });

    return (
      <>
        <div style={s.resultsHeader}>
          <span style={s.resultsTitle}>Resultados da Pesquisa</span>
          <span style={s.resultsBadge}>{results.results.length} registros</span>
        </div>

        <div style={s.grid}>
          {Object.entries(bySource).map(([source, items]) => (
            <div key={source} style={s.card}>
              <div style={s.cardHead}>
                <span>{SOURCE_ICONS[source] || '📡'}</span>
                <span style={s.cardTitle}>{source}</span>
                <span style={s.cardCount}>{items.length} resultado(s)</span>
              </div>
              <div style={s.cardBody}>
                {items.map((item, idx) => (
                  <div key={idx} style={idx < items.length - 1 ? s.item : {}}>
                    {item.display_name && <div style={s.field}><span style={s.label}>Nome:</span>{item.display_name}</div>}
                    {item.title       && <div style={s.field}><span style={s.label}>Titulo:</span>{item.title}</div>}
                    {item.profile     && <div style={s.field}><span style={s.label}>Perfil:</span>{item.profile}</div>}
                    {item.bio         && <div style={s.field}><span style={s.label}>Bio:</span>{item.bio.length > 120 ? item.bio.slice(0, 120) + '...' : item.bio}</div>}
                    {item.headline    && <div style={s.field}><span style={s.label}>Cargo:</span>{item.headline}</div>}
                    {item.location    && <div style={s.field}><span style={s.label}>Local:</span>{item.location}</div>}
                    {typeof item.followers === 'number' && <div style={s.field}><span style={s.label}>Seguidores:</span>{item.followers.toLocaleString('pt-BR')}</div>}
                    {item.url         && <div style={s.field}><span style={s.label}>URL:</span><a href={item.url} target="_blank" rel="noopener noreferrer" style={s.link}>{item.url.length > 55 ? item.url.slice(0, 55) + '...' : item.url}</a></div>}
                    {item.note        && <div style={s.note}>{item.note}</div>}
                    <EvidenceBlock evidence={item.evidence} />
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div style={s.graphCard}>
          <div style={s.graphTitle}>Grafo de Vinculos</div>
          <div style={s.graphBox}>
            <ForceGraph2D graphData={graph} nodeColor={() => COLORS.gold} linkColor={() => '#ccc'} backgroundColor="#fafafa" />
          </div>
          <div style={s.graphMeta}>{graph.nodes.length} nos · {graph.links.length} conexoes</div>
        </div>
      </>
    );
  };

  return (
    <>
      <style>{`
        @keyframes spin { to { transform: rotate(360deg); } }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { margin: 0; }
        input:focus { border-color: #c8a84b !important; box-shadow: 0 0 0 2px rgba(200,168,75,0.18); }
      `}</style>

      <div style={s.page}>
        {/* Header */}
        <header style={s.topBar}>
          <div style={s.logoArea}>
            <svg width="54" height="54" viewBox="0 0 54 54" fill="none">
              <path d="M27 2L4 12v18c0 12 10 21 23 22 13-1 23-10 23-22V12L27 2z" fill="#c8a84b" stroke="#a8893a" strokeWidth="1.5"/>
              <path d="M27 8L10 16v14c0 9 7.5 16 17 17 9.5-1 17-8 17-17V16L27 8z" fill="#111"/>
              <text x="27" y="30" textAnchor="middle" fill="#c8a84b" fontSize="10" fontWeight="bold" fontFamily="Arial">PCDF</text>
            </svg>
            <div style={s.logoText}>
              <span style={s.logoTitle}>POLÍCIA CIVIL</span>
              <span style={s.logoTitle}>DO DISTRITO FEDERAL</span>
              <span style={s.logoSub}>Governo do Distrito Federal</span>
            </div>
          </div>
          <span style={s.systemBadge}>Sistema OSINT</span>
        </header>

        {/* Nav dourada */}
        <nav style={s.navBar}>
          <span style={s.navLabel}>Inicio</span>
          <span style={s.navSep}>/</span>
          <span style={s.navLabel}>Inteligencia</span>
          <span style={s.navSep}>/</span>
          <span style={s.navCurrent}>Buscador OSINT Automatizado</span>
        </nav>

        <main style={s.main}>
          {/* Card de busca */}
          <div style={s.searchCard}>
            <div style={s.searchTitle}>Consulta de Dados Abertos</div>
            <div style={s.searchDesc}>Selecione o tipo de busca e informe o dado a ser pesquisado em fontes abertas.</div>

            {/* Abas de tipo */}
            <div style={s.tabsRow}>
              {SEARCH_TYPES.map(t => (
                <button
                  key={t.key}
                  style={searchType === t.key ? s.tabActive : s.tab}
                  onClick={() => { setSearchType(t.key); setQuery(''); }}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div style={s.tabHint}>{currentType?.hint}</div>

            <div style={s.searchRow}>
              <input
                style={s.input}
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={currentType?.placeholder}
                disabled={loading}
              />
              <button
                style={loading || !token ? s.btnDisabled : s.btn}
                onClick={handleSearch}
                disabled={loading || !token}
              >
                {loading ? 'Buscando...' : 'Iniciar Busca'}
              </button>
            </div>
            {!token && <div style={s.tokenMsg}>Aguardando autenticacao...</div>}
          </div>

          {/* Loading */}
          {loading && (
            <div style={s.statusBar}>
              <div style={s.spinner} />
              <span>{loadingMsg}</span>
            </div>
          )}

          {/* Resultados */}
          {results && renderResults()}
        </main>

        <footer style={s.footer}>
          <span style={s.footerGold}>PCDF</span> · Policia Civil do Distrito Federal ·
          Sistema de Busca em Fontes Abertas (OSINT) · Uso restrito a agentes autorizados
        </footer>
      </div>
    </>
  );
}
