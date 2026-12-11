import { StrictMode, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity, Bot, ChevronDown, CircleDollarSign, CornerDownLeft, Database, FolderKanban, Gavel,
  PanelLeftClose, PanelLeftOpen, PlayCircle, Search, Sparkles, type LucideIcon,
} from "lucide-react";
import { get, type Aprovacao, type Caso, type Saude } from "./api";
import { Agentes, CasoDetalhe, Casos, Custos, Executivo, ir } from "./paginas";
import { Simulador } from "./simulador";
import { ATOR_DO_TIPO, Avatar, fmtUsd, TIPOS } from "./ui";
import { Decisoes, DetalheDecisao, Hoje } from "./operacao";
import "./style.css";

type ItemMenu = { rota: string; nome: string; sub: string; icone: LucideIcon };
// Operação: o trabalho do dia a dia. Bastidores: como o sistema agêntico funciona por dentro.
const GRUPOS: [string, ItemMenu[]][] = [
  ["Operação", [
    { rota: "/hoje", nome: "Operação", sub: "o que os agentes fizeram", icone: Activity },
    { rota: "/decisoes", nome: "Decisões", sub: "o que precisa de você", icone: Gavel },
    { rota: "/executivo", nome: "Perguntar ao Executivo", sub: "dúvidas sobre os dados", icone: Sparkles },
  ]],
  ["Bastidores", [
    { rota: "/simulador", nome: "Simulador", sub: "fatos de 2016–2018", icone: PlayCircle },
    { rota: "/casos", nome: "Casos", sub: "o raciocínio dos agentes", icone: FolderKanban },
    { rota: "/custos", nome: "Custos", sub: "tokens e orçamento", icone: CircleDollarSign },
    { rota: "/agentes", nome: "Agentes", sub: "fichas e prompts", icone: Bot },
  ]],
];
const ITENS = GRUPOS.flatMap(([, itens]) => itens);

function useRota() {
  const ler = () => window.location.hash.replace(/^#/, "") || "/hoje";
  const [rota, setRota] = useState(ler);
  useEffect(() => {
    const mudar = () => {
      setRota(ler());
      document.querySelector(".conteudo")?.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", mudar);
    return () => window.removeEventListener("hashchange", mudar);
  }, []);
  return rota;
}

function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" width="32" height="32" aria-hidden>
      <rect width="32" height="32" rx="8" className="logo-fundo" />
      <path d="M9 21 L16 11 L23 21" className="logo-traco" />
      <circle cx="9" cy="21" r="2.6" className="logo-no" />
      <circle cx="16" cy="11" r="2.6" className="logo-no centro" />
      <circle cx="23" cy="21" r="2.6" className="logo-no" />
    </svg>
  );
}

// ---- busca rápida (Ctrl+K) -------------------------------------------------------------
type Opcao = { id: string; titulo: string; sub: string; ir: () => void; icone?: LucideIcon; caso?: Caso };

function Paleta({ aberta, fechar }: { aberta: boolean; fechar: () => void }) {
  const [texto, setTexto] = useState("");
  const [indice, setIndice] = useState(0);
  const [casos, setCasos] = useState<Caso[]>([]);
  const campo = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!aberta) return;
    setTexto("");
    setIndice(0);
    get<Caso[]>("/casos").then(setCasos).catch(() => setCasos([]));
    setTimeout(() => campo.current?.focus(), 10);
  }, [aberta]);

  const opcoes = useMemo<Opcao[]>(() => {
    const t = texto.trim().toLowerCase();
    const paginas: Opcao[] = ITENS.map((i) => ({ id: i.rota, titulo: i.nome, sub: i.sub, icone: i.icone, ir: () => ir(i.rota) }));
    const deCasos: Opcao[] = casos.slice(0, 40).map((c) => ({
      id: c.id, titulo: c.titulo, sub: `${TIPOS[c.tipo]} · ${c.id}`, caso: c, ir: () => ir(`/casos/${c.id}`),
    }));
    const todas = [...paginas, ...deCasos];
    return (t ? todas.filter((o) => `${o.titulo} ${o.sub}`.toLowerCase().includes(t)) : todas).slice(0, 12);
  }, [texto, casos]);

  if (!aberta) return null;
  const escolher = (o?: Opcao) => {
    if (!o) return;
    o.ir();
    fechar();
  };
  return (
    <div className="paleta-fundo" onMouseDown={fechar}>
      <div className="paleta" role="dialog" aria-label="Busca rápida" onMouseDown={(e) => e.stopPropagation()}>
        <label className="paleta-campo">
          <Search size={18} />
          <input
            ref={campo}
            value={texto}
            placeholder="Ir para uma página ou caso…"
            onChange={(e) => { setTexto(e.target.value); setIndice(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setIndice((i) => Math.min(i + 1, opcoes.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setIndice((i) => Math.max(i - 1, 0)); }
              if (e.key === "Enter") escolher(opcoes[indice]);
              if (e.key === "Escape") fechar();
            }}
          />
          <kbd>Esc</kbd>
        </label>
        <ul>
          {opcoes.map((o, i) => {
            const Icone = o.icone;
            return (
              <li key={o.id}>
                <button className={i === indice ? "ativo" : ""} onMouseEnter={() => setIndice(i)} onClick={() => escolher(o)}>
                  {o.caso ? <Avatar ator={ATOR_DO_TIPO[o.caso.tipo]} tamanho={26} /> : Icone && <span className="paleta-icone"><Icone size={15} /></span>}
                  <span className="paleta-texto"><strong>{o.titulo}</strong><small>{o.sub}</small></span>
                  {i === indice && <CornerDownLeft size={14} className="mudo" />}
                </button>
              </li>
            );
          })}
          {opcoes.length === 0 && <li className="mudo paleta-vazio">Nada encontrado.</li>}
        </ul>
      </div>
    </div>
  );
}

// ---- aviso de versão nova --------------------------------------------------------------------
// A página nunca recarrega sozinha (a navegação é por #rota). A cada minuto compara o pacote
// servido com o que está rodando e, se mudou, oferece recarregar.
const PACOTE_ATUAL = (document.querySelector('script[type="module"][src*="/assets/"]') as HTMLScriptElement | null)?.src || "";
function useVersaoNova() {
  const [nova, setNova] = useState(false);
  useEffect(() => {
    if (!PACOTE_ATUAL) return;
    const verificar = () =>
      fetch("/", { cache: "no-store" })
        .then((r) => r.text())
        .then((html) => {
          const servido = html.match(/src="([^"]*\/assets\/[^"]+\.js)"/)?.[1];
          if (servido && !PACOTE_ATUAL.endsWith(servido)) setNova(true);
        })
        .catch(() => undefined);
    const t = setInterval(verificar, 60000);
    return () => clearInterval(t);
  }, []);
  return nova;
}

// ---- aplicação ---------------------------------------------------------------------------
function App() {
  const versaoNova = useVersaoNova();
  const rota = useRota();
  const [saude, setSaude] = useState<Saude | null>(null);
  const [aprovacoes, setAprovacoes] = useState<Aprovacao[]>([]);
  const pendentes = aprovacoes.length;
  const [bastidores, setBastidores] = useState(() => localStorage.getItem("bastidores") === "1");
  const alternarBastidores = () => setBastidores((b) => { localStorage.setItem("bastidores", b ? "0" : "1"); return !b; });
  const [recolhido, setRecolhido] = useState(() => localStorage.getItem("menu-recolhido") === "1");
  const [paleta, setPaleta] = useState(false);

  const atualizarPendentes = () => get<Aprovacao[]>("/aprovacoes").then(setAprovacoes).catch(() => undefined);
  useEffect(() => {
    const carregar = () => {
      get<Saude>("/saude").then(setSaude).catch(() => setSaude(null));
      atualizarPendentes();
    };
    carregar();
    const t = setInterval(carregar, 15000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaleta((p) => !p);
      }
    };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, []);

  const alternarMenu = () => {
    setRecolhido((r) => {
      localStorage.setItem("menu-recolhido", r ? "0" : "1");
      return !r;
    });
  };

  const llm = !!saude?.llm_configurado;
  const caso = rota.match(/^\/casos\/(.+)$/);
  const atendimento = rota.match(/^\/decisoes\/(.+)$/);
  // rotas antigas do simulador continuam funcionando
  const ANTIGAS: Record<string, string> = { "/caixa": "dia", "/avaliacoes": "avaliacao", "/pedidos": "pedido" };
  const simulador = rota.match(/^\/simulador(?:\/(\w+))?$/) || (ANTIGAS[rota] ? [rota, ANTIGAS[rota]] : null);
  const atual = caso ? ITENS.find((i) => i.rota === "/casos")! : atendimento ? ITENS[1] : simulador ? ITENS.find((i) => i.rota === "/simulador")! : ITENS.find((i) => i.rota === rota) || ITENS[0];

  let pagina: React.ReactNode;
  if (caso) pagina = <CasoDetalhe id={caso[1]} llm={llm} />;
  else if (atendimento) pagina = <DetalheDecisao id={atendimento[1]} />;
  else if (rota === "/decisoes") pagina = <Decisoes aoMudar={atualizarPendentes} />;
  else if (rota === "/hoje") pagina = <Hoje pendentes={pendentes} />;
  else if (simulador) pagina = <Simulador llm={llm} aba={simulador[1] || "dia"} />;
  else if (rota === "/executivo") pagina = <Executivo llm={llm} />;
  else if (rota === "/casos") pagina = <Casos />;
  else if (rota === "/agentes") pagina = <Agentes />;
  else if (rota === "/custos") pagina = <Custos />;
  else pagina = <Hoje pendentes={pendentes} />;

  const gasto = saude?.gasto_estimado_usd ?? 0;
  const fracao = saude ? Math.min(1, gasto / saude.orcamento_usd) : 0;

  return (
    <div className={`app${recolhido ? " recolhido" : ""}`}>
      <nav className="menu" aria-label="Menu principal">
        <div className="marca">
          <Logo />
          <div className="marca-texto">
            <strong>Olist Agents</strong>
            <span>FIAP · Fase 3</span>
          </div>
        </div>
        <button className="busca-menu" onClick={() => setPaleta(true)} title="Busca rápida (Ctrl+K)">
          <Search size={16} />
          <span>Buscar</span>
          <kbd>Ctrl K</kbd>
        </button>
        <div className="menu-grupos">
          {GRUPOS.map(([grupo, itens]) => (
            <div className="grupo" key={grupo}>
              {grupo === "Bastidores"
                ? <button className={`grupo-nome alternavel${bastidores || itens.includes(atual) ? " aberto" : ""}`} onClick={alternarBastidores}>{grupo} <ChevronDown size={12} /></button>
                : <span className="grupo-nome">{grupo}</span>}
              {itens.filter(() => grupo !== "Bastidores" || bastidores || itens.includes(atual)).map((i) => {
                const Icone = i.icone;
                const ativo = atual.rota === i.rota;
                return (
                  <a key={i.rota} href={`#${i.rota}`} className={ativo ? "ativo" : ""} aria-current={ativo ? "page" : undefined} title={recolhido ? i.nome : undefined}>
                    <Icone size={18} strokeWidth={1.9} />
                    <span className="item-texto">{i.nome}<small>{i.sub}</small></span>
                    {i.rota === "/decisoes" && pendentes > 0 && <span className="selo">{pendentes}</span>}
                  </a>
                );
              })}
            </div>
          ))}
        </div>
        <div className="rodape-menu">
          <div className="saude">
            <span className={`ponto ${saude?.status === "ok" ? "ok" : "critico"}`} />
            <Database size={14} />
            <span className="item-texto">{saude ? `banco ${saude.status}` : "API indisponível"}</span>
          </div>
          <div className="saude">
            <span className={`ponto ${llm ? "ok" : "atencao"}`} />
            <Bot size={14} />
            <span className="item-texto">{llm ? saude?.modelo : "LLM sem chave"}</span>
          </div>
          {saude && (
            <div className="orcamento" title={`${fmtUsd(gasto, 4)} de ${fmtUsd(saude.orcamento_usd, 2)}`}>
              <div className="orcamento-trilho"><span style={{ width: `${Math.max(2, fracao * 100)}%` }} /></div>
              <small className="item-texto">{fmtUsd(gasto, 3)} / {fmtUsd(saude.orcamento_usd, 2)}</small>
            </div>
          )}
          <button className="recolher" onClick={alternarMenu} aria-label={recolhido ? "Expandir menu" : "Recolher menu"}>
            {recolhido ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            <span className="item-texto">Recolher</span>
          </button>
        </div>
      </nav>
      <main className="conteudo">
        <header className="topo">
          <div className="migalhas">
            <span>{GRUPOS.find(([, itens]) => itens.includes(atual))?.[0]}</span>
            <span className="separador">/</span>
            <strong>{atual.nome}</strong>
            {(caso || atendimento) && <><span className="separador">/</span><code>{(caso || atendimento)![1]}</code></>}
          </div>
          <span className="pilula historico">dados históricos 2016–2018</span>
        </header>
        <div className="pagina" key={caso ? "caso" + caso[1] : rota}>{pagina}</div>
      </main>
      <Paleta aberta={paleta} fechar={() => setPaleta(false)} />
      {versaoNova && (
        <button className="versao-nova" onClick={() => window.location.reload()}>
          Nova versão disponível · <b>recarregar</b>
        </button>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
