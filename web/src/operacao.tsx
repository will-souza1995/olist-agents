// Operação: o que os agentes fazem sozinhos (Hoje) e as poucas decisões que pedem uma pessoa (Decisões).
// Pouco texto, linguagem de negócio, animação para mostrar o trabalho acontecendo. Os bastidores ficam a um clique.
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlarmClock, ArrowLeft, ArrowRightLeft, Bot, Check, ChevronDown, ChevronUp, CircleCheck, CircleX, Eye, Flame, Gavel, Hand, History,
  Inbox, Package, PartyPopper, Pencil, PenLine, PlayCircle, Send, ShieldAlert, Sparkles, Star, Store, ThumbsDown, ThumbsUp, Timer,
  Truck, UserRound, X, type LucideIcon,
} from "lucide-react";
import { get, post, type Caso, type DetalheCaso, type Evento } from "./api";
import { ir } from "./paginas";
import { BotaoPrevia, previaDoCaso } from "./previa";
import { assunto, FILA_CURTA, haQuanto, origem, PARTE, pedidoDe, primeiraFrase, REDATOR } from "./negocio";
import { Aviso, Estado, Etiqueta, fmtData, fmtInt, fmtNum, fmtPct, movimentoReduzido, useContagem, useDados } from "./ui";

function Estrelas({ nota }: { nota: number }) {
  return (
    <span className="estrelas" aria-label={`nota ${nota} de 5`}>
      {[1, 2, 3, 4, 5].map((i) => <Star key={i} size={13} className={i <= nota ? "cheia" : ""} />)}
    </span>
  );
}
function PontoPrioridade({ nivel }: { nivel?: string | null }) {
  if (!nivel) return null;
  return <span className={`ponto-prioridade ${nivel}`}>{nivel === "media" ? "média" : nivel}</span>;
}

// ---- Hoje ---------------------------------------------------------------------------------
type Resumo = { casos: number; resolvidos_sem_pessoa: number; com_pessoa: number; pendencias: number; custo_total_usd: number };
type Atividade = { caso_id: string; seq: number; em: string; ator: string; tipo: string; dados: Record<string, any>; titulo: string; caso_tipo: string; natureza: string | null };

const PERIODOS: [string, number | null][] = [["Hoje", 24], ["7 dias", 24 * 7], ["Tudo", null]];

export function Hoje({ pendentes }: { pendentes: number }) {
  const [periodo, setPeriodo] = useState(0);
  const horas = PERIODOS[periodo][1];
  const resumo = useDados(() => get<Resumo>(`/operacao/resumo${horas ? `?horas=${horas}` : ""}`), [horas]);
  const [atividade, setAtividade] = useState<Atividade[]>([]);
  const [rodando, setRodando] = useState<{ processados: number; limite: number } | null>(null);
  const vistos = useRef<Set<string> | null>(null);
  const [novos, setNovos] = useState<Set<string>>(new Set());

  useEffect(() => {
    let vivo = true;
    const carregar = async () => {
      try {
        const [a, r] = await Promise.all([
          get<Atividade[]>("/operacao/atividade?limite=30"),
          get<{ ativa: any }>("/reproducao/rodadas").catch(() => ({ ativa: null })),
        ]);
        if (!vivo) return;
        const chaves = a.map((e) => `${e.caso_id}:${e.seq}`);
        if (vistos.current) setNovos(new Set(chaves.filter((k) => !vistos.current!.has(k))));
        vistos.current = new Set(chaves);
        setAtividade(a);
        setRodando(r.ativa && r.ativa.status === "rodando" ? r.ativa : null);
      } catch {
        /* mantém o último estado */
      }
    };
    carregar();
    const t = setInterval(() => { carregar(); resumo.recarregar(); }, 5000);
    return () => { vivo = false; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [horas]);

  const r = resumo.dados;
  const fechados = r ? r.resolvidos_sem_pessoa + r.com_pessoa : 0;
  const autonomia = r && fechados ? r.resolvidos_sem_pessoa / fechados : 0;

  return (
    <div className="hoje">
      <header className="hoje-topo">
        <h1>Operação</h1>
        <div className="segmentos pequeno">
          {PERIODOS.map(([nome], i) => (
            <button key={nome} className={periodo === i ? "ativo" : ""} onClick={() => setPeriodo(i)}>{nome}</button>
          ))}
        </div>
      </header>

      <section className="palco-op">
        <FluxoOperacao chegaram={r?.casos ?? 0} sozinhos={r?.resolvidos_sem_pessoa ?? 0} pessoas={r?.com_pessoa ?? 0} autonomia={autonomia} ativo={!!rodando} />
        <div className="palco-numeros">
          <Numero valor={r?.casos} rotulo="casos tratados" />
          <Numero valor={r ? autonomia * 100 : null} rotulo="resolvidos pelos agentes" formato={(v) => fmtPct(v, 0)} destaque />
          <Numero valor={r?.pendencias} rotulo="esperando uma pessoa" />
        </div>
      </section>

      <div className="hoje-grade">
        <button className={`cta-decisoes${pendentes ? " tem" : ""}`} onClick={() => ir("/decisoes")}>
          <span className="cta-icone"><Gavel size={22} />{pendentes > 0 && <span className="cta-selo">{pendentes}</span>}</span>
          <span className="cta-texto">
            <strong>{pendentes ? `${pendentes} ${pendentes === 1 ? "decisão espera" : "decisões esperam"} você` : "Nenhuma decisão pendente"}</strong>
            <small>{pendentes ? "Leva segundos: os agentes já investigaram." : "Os agentes estão dando conta."}</small>
          </span>
        </button>
        <button className="cta-reproducao" onClick={() => ir("/simulador/dia")}>
          <PlayCircle size={20} />
          {rodando ? <span><b>Simulando um dia de trabalho</b><small>{rodando.processados} de {rodando.limite} casos</small></span>
            : <span><b>Simular um dia de trabalho</b><small>simulação com dados de 2016–2018</small></span>}
          {rodando && <span className="ao-vivo" aria-hidden />}
        </button>
      </div>

      <section className="feed">
        <h2>O que aconteceu</h2>
        {atividade.length === 0 && <div className="vazio"><Bot size={28} strokeWidth={1.4} /><span>Ainda não há atividade. Simule um dia de trabalho para ver os agentes em ação.</span></div>}
        <ul>
          {atividade.map((e) => {
            const k = `${e.caso_id}:${e.seq}`;
            const f = fraseAtividade(e);
            const Icone = f.icone;
            return (
              <li key={k} className={`feed-item${novos.has(k) ? " novo" : ""}`} onClick={() => ir(`/casos/${e.caso_id}`)}>
                <span className={`feed-icone ${f.tom}`}><Icone size={15} /></span>
                <span className="feed-texto">
                  <b>{f.texto}</b>
                  <small>{assunto(e.natureza, e.titulo)} · {origem(e.titulo)}</small>
                  {e.tipo === "contato.registrado" && (e.dados.parte === "cliente" || e.dados.parte === "seller") &&
                    <BotaoPrevia rotulo={e.dados.parte === "seller" ? "ver como o seller recebeu" : "ver o e-mail do cliente"} carregar={() => previaDoCaso(e.caso_id, e.dados.parte)} />}
                  {e.tipo === "caso.escalado" &&
                    <BotaoPrevia dados={{ parte: "equipe", responsavel: e.dados.responsavel, assunto: assunto(e.natureza, e.titulo), pedido: pedidoDe(e.titulo), mensagem: primeiraFrase(e.dados.motivo), em: e.em, casoId: e.caso_id }} />}
                </span>
                <time>{haQuanto(e.em)}</time>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

function fraseAtividade(e: Atividade): { texto: string; icone: LucideIcon; tom: string } {
  const pessoa = e.ator.startsWith("humano:") ? e.ator.slice(7) : null;
  const d = e.dados || {};
  switch (e.tipo) {
    case "caso.recebido": return { texto: e.caso_tipo === "pedido" ? "Pedido em risco detectado" : "Avaliação negativa recebida", icone: Inbox, tom: "neutro" };
    case "contato.registrado":
      return pessoa
        ? { texto: `${pessoa} aprovou a mensagem ao ${PARTE[d.parte] || d.parte}${d.editada ? " (editada)" : ""}`, icone: Send, tom: "humano" }
        : { texto: `Agente respondeu o ${PARTE[d.parte] || d.parte}`, icone: Send, tom: "agente" };
    case "caso.escalado": return { texto: `Pediu decisão de ${d.responsavel}`, icone: Hand, tom: "atencao" };
    case "humano.decidiu": return { texto: `${pessoa || "Pessoa"} ${d.decisao === "aprovada" ? "aprovou" : "rejeitou"}`, icone: Gavel, tom: "humano" };
    case "caso.atualizado": return { texto: "Caso resolvido", icone: CircleCheck, tom: "ok" };
    default: return { texto: e.tipo, icone: Bot, tom: "neutro" };
  }
}

function Numero({ valor, rotulo, formato = (v: number) => fmtInt(v), destaque }: {
  valor: number | null | undefined; rotulo: string; formato?: (v: number) => string; destaque?: boolean;
}) {
  const v = useContagem(valor ?? null);
  return (
    <div className={`numero${destaque ? " destaque" : ""}`}>
      <strong>{valor == null ? "—" : formato(v)}</strong>
      <span>{rotulo}</span>
    </div>
  );
}

// Ilustração animada: casos chegam, passam pelos agentes e a maioria sai resolvida;
// uma parte desvia para uma pessoa. A proporção de bolinhas segue os números reais.
function FluxoOperacao({ chegaram, sozinhos, pessoas, autonomia, ativo }: {
  chegaram: number; sozinhos: number; pessoas: number; autonomia: number; ativo: boolean;
}) {
  const parado = movimentoReduzido();
  const total = 10;
  const paraPessoa = chegaram ? Math.max(pessoas ? 1 : 0, Math.round(total * (1 - autonomia))) : 0;
  const passo = paraPessoa ? total / paraPessoa : Infinity;
  const caminhoA = "M70 110 C 170 110, 190 110, 300 110 C 410 110, 430 60, 540 60";
  const caminhoB = "M70 110 C 170 110, 190 110, 300 110 C 410 110, 430 160, 540 160";
  const dur = ativo ? 3.2 : 5;
  const bolinhas = Array.from({ length: total }, (_, i) => ({ i, pessoa: paraPessoa > 0 && Math.floor(i / passo) !== Math.floor((i + 1) / passo) }));
  return (
    <svg className={`fluxo-op${ativo ? " ativo" : ""}`} viewBox="0 0 620 220" role="img"
      aria-label={`${chegaram} casos chegaram, ${sozinhos} resolvidos pelos agentes, ${pessoas} com uma pessoa`}>
      <path d={caminhoA} className="trilha" />
      <path d={caminhoB} className="trilha" />
      {!parado && chegaram > 0 && bolinhas.map((b) => (
        <circle key={b.i} r="5" className={b.pessoa ? "bolinha pessoa" : "bolinha"}>
          <animateMotion dur={`${dur}s`} repeatCount="indefinite" begin={`${-(b.i * dur) / total}s`} path={b.pessoa ? caminhoB : caminhoA}
            keyPoints="0;0.45;0.55;1" keyTimes="0;0.4;0.6;1" calcMode="linear" />
        </circle>
      ))}
      <Estacao x={70} y={110} icone={Inbox} rotulo="Chegam" valor={chegaram} classe="entrada" />
      <Estacao x={300} y={110} icone={Bot} rotulo="Agentes investigam" valor={null} classe="agentes" grande />
      <Estacao x={540} y={60} icone={CircleCheck} rotulo="Resolvidos" valor={sozinhos} classe="ok" />
      <Estacao x={540} y={160} icone={UserRound} rotulo="Pessoa decide" valor={pessoas} classe="pessoa" />
    </svg>
  );
}

function Estacao({ x, y, icone: Icone, rotulo, valor, classe, grande }: {
  x: number; y: number; icone: LucideIcon; rotulo: string; valor: number | null; classe: string; grande?: boolean;
}) {
  const r = grande ? 34 : 24;
  return (
    <g className={`estacao ${classe}`} transform={`translate(${x} ${y})`}>
      {grande && <circle r={r + 10} className="aura" />}
      <circle r={r} className="disco" />
      <foreignObject x={-r} y={-r} width={r * 2} height={r * 2}>
        <div className="estacao-icone"><Icone size={grande ? 28 : 20} strokeWidth={1.8} /></div>
      </foreignObject>
      <text y={r + 20} className="estacao-rotulo">{rotulo}{valor != null ? ` · ${valor}` : ""}</text>
    </g>
  );
}

// ---- Decisões: kanban por prazo + gaveta com a decisão completa ---------------------------------
type Rascunho = { parte: string; mensagem: string; autor?: string };
type TipoDecisao = "enviar" | "confirmar" | "assumir";
type Decisao = {
  id: number; caso_id: string; responsavel: string; motivo: string; criada_em: string;
  caso: Pick<Caso, "id" | "tipo" | "titulo" | "prioridade" | "natureza" | "data_historica" | "origem">;
  fato: { nota?: number; comentario?: string; risco?: string; criterios?: string[]; limite_postagem?: string };
  recomendacao: string; rascunhos: Rascunho[];
  tipo_decisao: TipoDecisao; proposta_agente: string | null; parte_contato: "cliente" | "seller"; prazo_horas: number;
  falha: { agente: string | null; explicacao: string; tecnico: string[] } | null;
};
type Saida = "ok" | "nao" | "passou";
type Raia = "estourado" | "breve" | "prazo";

const TIPO: Record<TipoDecisao, { rotulo: string; icone: LucideIcon }> = {
  enviar: { rotulo: "Aprovar mensagem", icone: Send },
  confirmar: { rotulo: "Confirmar recomendação", icone: ThumbsUp },
  assumir: { rotulo: "Assumir o caso", icone: Hand },
};
const RAIAS: { id: Raia; titulo: string; dica: string; icone: LucideIcon }[] = [
  { id: "estourado", titulo: "Prazo estourado", dica: "decida primeiro", icone: Flame },
  { id: "breve", titulo: "Vence em breve", dica: "menos de ⅓ do prazo", icone: AlarmClock },
  { id: "prazo", titulo: "No prazo", dica: "alta 4h · média 24h · baixa 72h", icone: Timer },
];

function relogioDe(d: Decisao, agora: number) {
  const prazoMs = d.prazo_horas * 3600_000;
  const restante = new Date(d.criada_em).getTime() + prazoMs - agora;
  const raia: Raia = restante < 0 ? "estourado" : restante <= prazoMs / 3 ? "breve" : "prazo";
  return { restante, fracao: Math.max(0, Math.min(1, restante / prazoMs)), raia };
}
function duracao(ms: number) {
  const min = Math.round(Math.abs(ms) / 60000);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  return h < 48 ? `${h}h${min % 60 ? ` ${min % 60}min` : ""}` : `${Math.floor(h / 24)} dias`;
}
const prazoTexto = (restante: number) => (restante < 0 ? `estourou há ${duracao(restante)}` : `vence em ${duracao(restante)}`);

export function Decisoes({ aoMudar }: { aoMudar?: () => void }) {
  const lista = useDados(() => get<Decisao[]>("/operacao/decisoes"));
  const [fila, setFila] = useState("");
  const [saindo, setSaindo] = useState<Record<number, Saida>>({});
  const [feitas, setFeitas] = useState(0);
  const [removidas, setRemovidas] = useState<Set<number>>(new Set());
  const [aberta, setAberta] = useState<number | null>(null);
  const [agora, setAgora] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(lista.recarregar, 15000);
    const r = setInterval(() => setAgora(Date.now()), 30000); // os cartões mudam de coluna sozinhos com o tempo
    return () => { clearInterval(t); clearInterval(r); };
  }, [lista.recarregar]);

  const todas = useMemo(() => (lista.dados || []).filter((d) => !removidas.has(d.id)), [lista.dados, removidas]);
  const filas = Array.from(new Set(todas.map((d) => d.responsavel)));
  const visiveis = todas
    .filter((d) => !fila || d.responsavel === fila)
    .map((d) => ({ d, r: relogioDe(d, agora) }))
    .sort((a, b) => a.r.restante - b.r.restante);
  const ordem = visiveis.filter((v) => !saindo[v.d.id]).map((v) => v.d.id);
  const restantes = ordem.length;
  const atual = visiveis.find((v) => v.d.id === aberta);

  const concluir = (id: number, como: Saida) => {
    const i = ordem.indexOf(id);
    const proxima = ordem[i + 1] ?? ordem[i - 1] ?? null;
    setSaindo((s) => ({ ...s, [id]: como }));
    setFeitas((n) => n + 1);
    aoMudar?.();
    setTimeout(() => setAberta(proxima), 900);  // mostra o carimbo e já abre a próxima decisão
    setTimeout(() => setRemovidas((a) => new Set(a).add(id)), 1100);
  };
  const andar = (passo: number) => {
    const i = ordem.indexOf(aberta ?? -1);
    const alvo = ordem[i + passo];
    if (alvo != null) setAberta(alvo);
  };

  return (
    <div className="decisoes">
      <header className="hoje-topo">
        <h1>Decisões <span className="contador">{restantes}</span></h1>
        {filas.length > 1 && (
          <div className="segmentos pequeno">
            {["", ...filas].map((f) => <button key={f || "todas"} className={fila === f ? "ativo" : ""} onClick={() => setFila(f)}>{f ? FILA_CURTA[f] || f : "Todas"}</button>)}
          </div>
        )}
      </header>
      <Estado erro={lista.erro} carregando={lista.carregando && !lista.dados} linhas={5}>
        {visiveis.length === 0 ? (
          <TudoEmDia feitas={feitas} />
        ) : (
          <div className="quadro">
            {RAIAS.map((raia) => {
              const itens = visiveis.filter((v) => v.r.raia === raia.id);
              const Icone = raia.icone;
              return (
                <section key={raia.id} className={`raia ${raia.id}`} aria-label={raia.titulo}>
                  <header>
                    <span className="raia-icone"><Icone size={16} /></span>
                    <b>{raia.titulo}</b>
                    <span className="raia-conta">{itens.filter((v) => !saindo[v.d.id]).length}</span>
                    <small>{raia.dica}</small>
                  </header>
                  <div className="raia-cartoes">
                    {itens.length === 0 && <p className="raia-vazia">nada aqui</p>}
                    {itens.map((v, i) => (
                      <CartaoKanban key={v.d.id} d={v.d} r={v.r} i={i} saindo={saindo[v.d.id]} ativo={aberta === v.d.id} abrir={() => setAberta(v.d.id)} />
                    ))}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </Estado>
      {atual && (
        <Gaveta key={atual.d.id} d={atual.d} r={atual.r} fechar={() => setAberta(null)} concluir={concluir}
          posicao={`${ordem.indexOf(atual.d.id) + 1} de ${restantes}`} andar={andar} saiu={!!saindo[atual.d.id]} />
      )}
    </div>
  );
}

function CartaoKanban({ d, r, i, saindo, ativo, abrir }: {
  d: Decisao; r: ReturnType<typeof relogioDe>; i: number; saindo?: Saida; ativo: boolean; abrir: () => void;
}) {
  const T = TIPO[d.tipo_decisao];
  const Fim = saindo === "ok" ? Check : saindo === "nao" ? CircleX : ArrowRightLeft;
  return (
    <button className={`cartao-kanban ${d.tipo_decisao}${ativo ? " ativo" : ""}${saindo ? ` saindo ${saindo}` : ""}`} style={{ ["--i" as any]: i }} onClick={abrir} disabled={!!saindo}>
      {saindo && <span className="selo-fim pequeno"><span><Fim size={20} strokeWidth={2.6} /></span></span>}
      <span className="ck-topo">
        <span className={`ck-tipo ${d.tipo_decisao}`}><T.icone size={12} /> {T.rotulo}</span>
        <PontoPrioridade nivel={d.caso.prioridade} />
      </span>
      <b className="ck-titulo">{assunto(d.caso.natureza, d.caso.titulo)}</b>
      <small className="ck-meta">{d.caso.tipo === "pedido" ? <Truck size={12} /> : <Star size={12} />} {origem(d.caso.titulo)} · {FILA_CURTA[d.responsavel] || d.responsavel}</small>
      <span className={`pavio ${r.raia}`} style={{ ["--f" as any]: r.fracao }} aria-hidden><i /></span>
      <small className={`ck-prazo ${r.raia}`}>{r.raia === "estourado" ? <Flame size={12} /> : <Timer size={12} />} {prazoTexto(r.restante)}</small>
    </button>
  );
}

function Gaveta({ d, r, fechar, concluir, posicao, andar, saiu }: {
  d: Decisao; r: ReturnType<typeof relogioDe>; fechar: () => void; concluir: (id: number, como: Saida) => void;
  posicao: string; andar: (passo: number) => void; saiu: boolean;
}) {
  const [textos, setTextos] = useState<Record<string, string>>(() => Object.fromEntries(d.rascunhos.map((x) => [x.parte, x.mensagem])));
  const [editando, setEditando] = useState(false);
  const [modo, setModo] = useState<"" | "nao" | "repassar" | "escrever" | "encerrar">("");
  const [nota, setNota] = useState("");
  const [resposta, setResposta] = useState("");
  const outras = ["CX", "Gestor de contas", "Gestão de operações"].filter((f) => f !== d.responsavel);
  const [para, setPara] = useState(outras[0]);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const digitando = useRef(false);

  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      const alvo = e.target as HTMLElement;
      if (alvo.tagName === "TEXTAREA" || alvo.tagName === "INPUT" || alvo.tagName === "SELECT") return;
      if (e.key === "Escape") fechar();
      else if (e.key === "j" || e.key === "ArrowDown") andar(1);
      else if (e.key === "k" || e.key === "ArrowUp") andar(-1);
    };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, [fechar, andar]);

  const agir = async (f: () => Promise<unknown>, como: Saida) => {
    setOcupado(true);
    setErro(null);
    try {
      await f();
      concluir(d.id, como);
    } catch (e) {
      setErro((e as Error).message);
      setOcupado(false);
    }
  };
  const decidir = (aprovar: boolean, como: Saida, extra: Record<string, unknown> = {}) =>
    agir(() => post(`/aprovacoes/${d.id}`, { aprovar, ...extra }), como);
  const T = TIPO[d.tipo_decisao];
  const parte = PARTE[d.parte_contato] || d.parte_contato;
  const pedido = pedidoDe(d.caso.titulo);

  return createPortal(
    <div className="gaveta-fundo" onMouseDown={fechar}>
      <aside className={`gaveta ${d.tipo_decisao}`} role="dialog" aria-label={assunto(d.caso.natureza, d.caso.titulo)} onMouseDown={(e) => e.stopPropagation()}>
        <header className="gaveta-topo">
          <span className={`ck-tipo ${d.tipo_decisao}`}><T.icone size={12} /> {T.rotulo}</span>
          <span className="mudo">{posicao}</span>
          <span className="gaveta-nav">
            <button className="botao icone-so" onClick={() => andar(-1)} title="Anterior (K)" aria-label="Anterior"><ChevronUp size={16} /></button>
            <button className="botao icone-so" onClick={() => andar(1)} title="Próxima (J)" aria-label="Próxima"><ChevronDown size={16} /></button>
            <button className="botao icone-so" onClick={fechar} title="Fechar (Esc)" aria-label="Fechar"><X size={16} /></button>
          </span>
        </header>

        <div className="gaveta-corpo">
          <h2>{assunto(d.caso.natureza, d.caso.titulo)}</h2>
          <p className="gaveta-meta">
            <PontoPrioridade nivel={d.caso.prioridade} /> <span className="pilula">{d.responsavel}</span>
            <span className={`ck-prazo ${r.raia}`}>{r.raia === "estourado" ? <Flame size={12} /> : <Timer size={12} />} {prazoTexto(r.restante)}</span>
            <span className="mudo">{origem(d.caso.titulo)}{d.caso.data_historica ? ` · fato de ${fmtData(d.caso.data_historica)}` : ""}</span>
          </p>

          <section className="gv-bloco">
            <small className="gv-rotulo">O que aconteceu</small>
            {d.fato.comentario ? (
              <blockquote className="cd-fato">{d.fato.nota != null && <Estrelas nota={d.fato.nota} />}<span>“{d.fato.comentario}”</span></blockquote>
            ) : d.fato.risco ? (
              <p className="cd-fato pedido"><Truck size={14} /> Seller não postou até {fmtData(d.fato.limite_postagem)} · risco {d.fato.risco === "medio" ? "médio" : d.fato.risco}{d.fato.criterios?.length ? ` · ${d.fato.criterios.join(", ")}` : ""}</p>
            ) : <p className="mudo">—</p>}
          </section>

          {d.falha ? (
            <section className="gv-bloco gv-falha">
              <small className="gv-rotulo"><ShieldAlert size={12} /> Por que veio para você</small>
              <p><b>{d.falha.explicacao}</b></p>
              <p className="mudo">Tentou duas vezes e não passou. {d.falha.agente ? `Quem travou: ${d.falha.agente.replace(/ · .*/, "")}.` : ""} Nenhuma mensagem saiu.</p>
            </section>
          ) : (
            <section className="gv-bloco">
              <small className="gv-rotulo"><Bot size={12} /> O que o agente concluiu</small>
              <p>{primeiraFrase(d.recomendacao)}</p>
            </section>
          )}

          {d.proposta_agente && !d.falha && (
            <section className="gv-bloco gv-proposta">
              <small className="gv-rotulo"><Sparkles size={12} /> O agente propõe</small>
              <p><b>{d.proposta_agente}</b></p>
            </section>
          )}

          {d.rascunhos.map((x) => (
            <section key={x.parte} className="cd-mensagem">
              <div className="cd-mensagem-topo">
                <small><Send size={11} /> Mensagem para o {PARTE[x.parte] || x.parte}{textos[x.parte] !== x.mensagem && " · editada por você"}</small>
                <BotaoPrevia dados={{ parte: x.parte === "seller" ? "seller" : "cliente", mensagem: textos[x.parte], pedido, enviada: false,
                  redator: x.autor ? REDATOR[x.autor] : undefined, avaliacao: d.fato.comentario ? { nota: d.fato.nota, comentario: d.fato.comentario } : null,
                  limitePostagem: d.fato.limite_postagem, em: d.caso.data_historica }} />
              </div>
              {editando
                ? <textarea rows={5} maxLength={2000} value={textos[x.parte]} onChange={(e) => setTextos({ ...textos, [x.parte]: e.target.value })} />
                : <p>{textos[x.parte]}</p>}
            </section>
          ))}

          {modo === "escrever" && (
            <section className="cd-mensagem escrita">
              <div className="cd-mensagem-topo">
                <small><PenLine size={11} /> Sua mensagem para o {parte} · sai assinada por você</small>
                {resposta.trim().length > 10 && <BotaoPrevia dados={{ parte: d.parte_contato, mensagem: resposta, pedido, enviada: false, redator: "você",
                  avaliacao: d.fato.comentario ? { nota: d.fato.nota, comentario: d.fato.comentario } : null, limitePostagem: d.fato.limite_postagem, em: d.caso.data_historica }} />}
              </div>
              <textarea autoFocus rows={6} maxLength={2000} placeholder={`Escreva para o ${parte}…`} value={resposta}
                onFocus={() => { digitando.current = true; }} onChange={(e) => setResposta(e.target.value)} />
            </section>
          )}

          {(modo === "nao" || modo === "repassar" || modo === "encerrar") && (
            <div className="cd-extra">
              {modo === "repassar" && <select value={para} onChange={(e) => setPara(e.target.value)}>{outras.map((f) => <option key={f}>{f}</option>)}</select>}
              <input autoFocus maxLength={500} placeholder={modo === "repassar" ? "Recado (opcional)" : "Por quê? (obrigatório)"} value={nota} onChange={(e) => setNota(e.target.value)} />
            </div>
          )}
          {erro && <Aviso tom="erro">{erro}</Aviso>}
        </div>

        <footer className="gaveta-acoes">
          {saiu ? <p className="mudo">Decidido.</p> : !modo ? (
            <>
              <div className="botoes">
                {d.tipo_decisao === "enviar" && <>
                  <button className="botao" disabled={ocupado} onClick={() => decidir(true, "ok", { mensagens: textos })}><Check size={15} /> Aprovar e enviar</button>
                  <button className="botao fantasma" onClick={() => setEditando(!editando)}><Pencil size={14} /> {editando ? "Pronto" : "Editar"}</button>
                  <button className="botao fantasma" onClick={() => setModo("nao")}><CircleX size={14} /> Não enviar</button>
                </>}
                {d.tipo_decisao === "confirmar" && <>
                  <button className="botao" disabled={ocupado} onClick={() => decidir(true, "ok")}><ThumbsUp size={15} /> Concordo e encerro</button>
                  <button className="botao fantasma" onClick={() => setModo("nao")}><ThumbsDown size={14} /> Discordo</button>
                </>}
                {d.tipo_decisao === "assumir" && <>
                  <button className="botao" onClick={() => setModo("escrever")}><PenLine size={15} /> Escrever ao {parte}</button>
                  <button className="botao fantasma" onClick={() => setModo("encerrar")}><CircleCheck size={14} /> Encerrar sem contato</button>
                </>}
                <span className="cd-mais">
                  <button className="botao icone-so" onClick={() => setModo("repassar")} title="Repassar para outra fila" aria-label="Repassar"><ArrowRightLeft size={15} /></button>
                  <button className="botao icone-so" onClick={() => ir(`/casos/${d.caso_id}`)} title="Ver a história do caso" aria-label="Ver o caso"><Eye size={15} /></button>
                </span>
              </div>
              <p className="gv-consequencia">
                {d.tipo_decisao === "enviar" && <>Aprovar envia a mensagem ao {PARTE[d.rascunhos[0]?.parte] || parte} e encerra o caso. “Não enviar” descarta a mensagem e encerra com o seu motivo.</>}
                {d.tipo_decisao === "confirmar" && <>“Concordo” registra que você seguiu a recomendação e encerra o caso. “Discordo” encerra com o seu motivo, que fica no histórico.</>}
                {d.tipo_decisao === "assumir" && <>O agente não deixou mensagem pronta: o que você escrever sai assinado por você. Sem contato, o caso é encerrado com o seu motivo.</>}
              </p>
            </>
          ) : (
            <div className="botoes">
              {modo === "nao" && <button className="botao perigo" disabled={ocupado || !nota.trim()} onClick={() => decidir(false, "nao", { nota })}><CircleX size={15} /> {d.tipo_decisao === "enviar" ? "Não enviar" : "Discordo"}</button>}
              {modo === "encerrar" && <button className="botao" disabled={ocupado || !nota.trim()} onClick={() => decidir(true, "ok", { nota })}><CircleCheck size={15} /> Encerrar sem contato</button>}
              {modo === "escrever" && <button className="botao" disabled={ocupado || resposta.trim().length < 10} onClick={() => decidir(true, "ok", { mensagens: { [d.parte_contato]: resposta } })}><Send size={15} /> Enviar ao {parte}</button>}
              {modo === "repassar" && <button className="botao" disabled={ocupado} onClick={() => agir(() => post(`/aprovacoes/${d.id}/repassar`, { para, nota: nota || null }), "passou")}><ArrowRightLeft size={15} /> Repassar</button>}
              <button className="link" onClick={() => { setModo(""); setNota(""); }}>cancelar</button>
            </div>
          )}
        </footer>
      </aside>
    </div>,
    document.body,
  );
}

function TudoEmDia({ feitas }: { feitas: number }) {
  return (
    <div className="tudo-em-dia">
      <div className="ted-figura">
        <svg viewBox="0 0 120 120" width="120" height="120" aria-hidden>
          <circle cx="60" cy="60" r="50" className="ted-circulo" />
          <path d="M38 62 L54 77 L84 45" className="ted-check" />
        </svg>
        {!movimentoReduzido() && feitas > 0 && <div className="confete" aria-hidden>{Array.from({ length: 14 }, (_, i) => <i key={i} style={{ ["--k" as any]: i }} />)}</div>}
      </div>
      <h2>{feitas > 0 && <PartyPopper size={20} />} Tudo em dia</h2>
      <p className="mudo">{feitas ? `Você decidiu ${feitas} ${feitas === 1 ? "caso" : "casos"}. O resto os agentes resolvem.` : "Nenhuma decisão esperando por uma pessoa."}</p>
      <button className="botao fantasma" onClick={() => ir("/hoje")}>Ver a operação</button>
    </div>
  );
}

// ---- Detalhe do caso (aberto a partir de uma decisão) -------------------------------------
type Ficha = {
  pedido?: Record<string, any>;
  cliente?: { pedidos_anteriores: number; primeira_compra: boolean } | null;
  seller?: Record<string, any> | null;
  valor_itens?: number;
};
const STATUS_PEDIDO: Record<string, string> = { delivered: "entregue", shipped: "em transporte", em_transporte: "em transporte", aguardando_postagem: "aguardando postagem", canceled: "cancelado" };

export function DetalheDecisao({ id }: { id: string }) {
  const dados = useDados(async () => {
    const [detalhe, ficha, ev] = await Promise.all([
      get<DetalheCaso>(`/casos/${id}`),
      get<Ficha>(`/casos/${id}/ficha`).catch(() => ({}) as Ficha),
      get<{ eventos: Evento[] }>(`/casos/${id}/eventos?apos=0`),
    ]);
    return { detalhe, ficha, eventos: ev.eventos };
  }, [id]);
  if (!dados.dados) return <Estado erro={dados.erro} carregando linhas={6} />;
  const { detalhe, ficha, eventos } = dados.dados;
  const caso = detalhe.caso;
  const p = ficha.pedido || {};
  const notas = eventos.filter((e) => e.tipo === "humano.anotou" || e.tipo === "humano.repassou");
  return (
    <div className="detalhe-decisao">
      <div className="atendimento-topo">
        <button className="link" onClick={() => ir("/decisoes")}><ArrowLeft size={14} /> Decisões</button>
        <button className="botao fantasma" onClick={() => ir(`/casos/${id}`)}><Eye size={15} /> Bastidores</button>
      </div>
      <h1>{assunto(caso.natureza, caso.titulo)} <small className="mudo">{origem(caso.titulo)}</small></h1>
      {caso.data_historica && <p className="mudo"><History size={12} /> fato de {fmtData(caso.data_historica)}{caso.origem === "reproducao_historica" ? " · dia de trabalho simulado" : ""}</p>}
      <div className="detalhe-grade">
        <section className="cartao bloco">
          <h3><Package size={16} /> Pedido</h3>
          <dl className="fatos">
            <div className="fato"><dt>Situação</dt><dd>{STATUS_PEDIDO[p.status] || p.status || "—"}</dd></div>
            <div className="fato"><dt>Rota</dt><dd>{p.rota || "—"}</dd></div>
            <div className="fato"><dt>Comprado</dt><dd>{fmtData(p.comprado_em)}</dd></div>
            <div className="fato"><dt>Postado</dt><dd>{p.postado_em ? fmtData(p.postado_em) : "não"}</dd></div>
            <div className="fato"><dt>Prometido</dt><dd>{fmtData(p.prometido_para)}</dd></div>
            <div className="fato"><dt>Entregue</dt><dd>{p.entregue_em ? fmtData(p.entregue_em) : "não"}</dd></div>
            <div className="fato"><dt>Valor</dt><dd>{ficha.valor_itens != null ? `R$ ${fmtNum(ficha.valor_itens, 2)}` : "—"}</dd></div>
          </dl>
        </section>
        {ficha.seller && (
          <section className="cartao bloco">
            <h3><Store size={16} /> Seller</h3>
            <dl className="fatos">
              <div className="fato"><dt>Pedidos</dt><dd>{fmtInt(ficha.seller.pedidos_anteriores)}</dd></div>
              <div className="fato"><dt>Postagem atrasada</dt><dd>{fmtPct(ficha.seller.pct_postagem_fora_prazo)}</dd></div>
              <div className="fato"><dt>Entregas atrasadas</dt><dd>{fmtPct(ficha.seller.pct_entregas_atrasadas)}</dd></div>
            </dl>
          </section>
        )}
        {ficha.cliente && (
          <section className="cartao bloco">
            <h3><UserRound size={16} /> Cliente</h3>
            <p>{ficha.cliente.primeira_compra ? "Primeira compra" : `${ficha.cliente.pedidos_anteriores} compras antes`}</p>
          </section>
        )}
        <section className="cartao bloco">
          <h3><Gavel size={16} /> Histórico</h3>
          {detalhe.aprovacoes.map((a) => (
            <p key={a.id}><Etiqueta tom={a.status === "pendente" ? "atencao" : a.status === "aprovada" ? "ok" : "critico"}>{a.status}</Etiqueta> {a.responsavel}{a.decidida_por ? ` · ${a.decidida_por}` : ""}</p>
          ))}
          {notas.map((e) => (
            <p key={e.seq} className="mudo">{e.ator.replace(/^humano:/, "")}: {e.tipo === "humano.repassou" ? `repassou para ${e.dados.para}` : e.dados.texto}</p>
          ))}
          {detalhe.contatos.map((c) => <p key={c.id} className="mudo"><Send size={11} /> mensagem ao {c.parte}</p>)}
        </section>
      </div>
    </div>
  );
}
