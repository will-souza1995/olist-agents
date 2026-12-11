// Simulador: três jeitos de trazer fatos reais de 2016–2018 para a operação.
//  · Simular um dia de trabalho — os fatos do histórico chegam sozinhos, em ordem, num relógio simulado;
//  · Avaliações de clientes — escolher uma avaliação negativa específica;
//  · Etiquetas de envio — escolher um pedido que passou do prazo de postagem.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight, Bot, Briefcase, CircleCheck, CircleX, Hand, HeartHandshake, Hourglass, Inbox, MapPin, Package, Pause, Play, Search, Square, Star,
  Truck, Workflow, type LucideIcon,
} from "lucide-react";
import { get, post, type Caso, type Evento, type Rodada } from "./api";
import { assunto } from "./negocio";
import { ir, SemChave, useAcao, useLancar, type ListaRodadas } from "./paginas";
import { Aviso, Estado, fmtData, semSublinhado, useDados } from "./ui";

const MODOS = [
  { id: "dia", nome: "Simular um dia de trabalho", sub: "os casos chegam sozinhos, em ordem", Arte: ArteRelogio },
  { id: "avaliacao", nome: "Avaliações de clientes", sub: "escolha uma avaliação negativa", Arte: ArteNotas },
  { id: "pedido", nome: "Etiquetas de envio", sub: "escolha um pedido atrasado", Arte: ArteCaixa },
];

export function Simulador({ llm, aba }: { llm: boolean; aba: string }) {
  const atual = MODOS.some((m) => m.id === aba) ? aba : "dia";
  return (
    <div className="simulador">
      <header className="sim-cabeca">
        <div>
          <h1>Simulador</h1>
          <p className="sub">Fatos reais de 2016–2018 entram na operação. Nada acontece em tempo real.</p>
        </div>
      </header>
      <nav className="sim-modos" role="tablist">
        {MODOS.map(({ id, nome, sub, Arte }) => (
          <button key={id} role="tab" aria-selected={atual === id} className={`sim-modo${atual === id ? " ativo" : ""}`} onClick={() => ir(`/simulador/${id}`)}>
            <span className="sim-arte"><Arte /></span>
            <span className="sim-modo-texto"><b>{nome}</b><small>{sub}</small></span>
          </button>
        ))}
      </nav>
      <SemChave llm={llm} />
      {atual === "dia" && <MaquinaDoTempo llm={llm} />}
      {atual === "avaliacao" && <Mural llm={llm} />}
      {atual === "pedido" && <Etiquetas llm={llm} />}
    </div>
  );
}

// ---- pequenas ilustrações animadas dos modos -------------------------------------------------
function ArteRelogio() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden>
      <circle cx="24" cy="24" r="17" className="arte-contorno" />
      {[0, 90, 180, 270].map((a) => <line key={a} x1="24" y1="9" x2="24" y2="12" className="arte-traco" transform={`rotate(${a} 24 24)`} />)}
      <line x1="24" y1="24" x2="24" y2="14" className="arte-ponteiro lento" />
      <line x1="24" y1="24" x2="31" y2="24" className="arte-ponteiro rapido" />
      <circle cx="24" cy="24" r="2" className="arte-centro" />
    </svg>
  );
}
function ArteNotas() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden>
      <rect x="9" y="13" width="22" height="22" rx="2" className="arte-nota n3" transform="rotate(-10 20 24)" />
      <rect x="17" y="11" width="22" height="22" rx="2" className="arte-nota n1" transform="rotate(7 28 22)" />
      <path d="M28 17 l1.6 3.3 3.6.5-2.6 2.5.6 3.6-3.2-1.7-3.2 1.7.6-3.6-2.6-2.5 3.6-.5z" className="arte-estrela" />
    </svg>
  );
}
function ArteCaixa() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden className="arte-caixa">
      <g className="arte-caixa-pulo">
        <path d="M10 18 L24 11 L38 18 L38 34 L24 41 L10 34 Z" className="arte-contorno" />
        <path d="M10 18 L24 25 L38 18 M24 25 L24 41" className="arte-contorno" />
        <rect x="27" y="27" width="8" height="5" rx="1" className="arte-etiqueta" transform="skewY(-26) translate(0 14)" />
      </g>
    </svg>
  );
}

// ---- Simular um dia de trabalho ------------------------------------------------------------------------
const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const LINHA: { ano: number; mes: number }[] = [];
for (let a = 2016, m = 8; a < 2018 || (a === 2018 && m <= 9); m === 11 ? (a++, (m = 0)) : m++) LINHA.push({ ano: a, mes: m });
const QUANTOS = [3, 5, 10, 20];
const RITMOS: [string, number][] = [["todos juntos", 0], ["rápida", 1], ["normal", 4], ["espaçada", 8]];

type EstadoFila = { trabalhadores: number; trabalhando: number; sem_orcamento: boolean };
const PRIO: Record<string, number> = { alta: 0, media: 1, baixa: 2 };
const TRABALHANDO = ["em_triagem", "delegado", "em_investigacao", "em_avaliacao"];
// grupo na lista: trabalhando agora → fila de investigação (prioridade do Executivo) → esperando triagem → encerrados
function grupo(c: Caso) {
  if (c.status === "recebido") return 2;
  if (c.status === "delegado" && c.etapa === "na_fila") return 1;
  if (TRABALHANDO.includes(c.status)) return 0;
  return 3;
}

function Virar({ valor, largo }: { valor: string; largo?: boolean }) {
  return <span className={`virar${largo ? " largo" : ""}`}><span key={valor} className="virar-face">{valor}</span></span>;
}

function Painel({ quando, rodando }: { quando: Date; rodando: boolean }) {
  const dd = String(quando.getDate()).padStart(2, "0");
  const hh = String(quando.getHours()).padStart(2, "0");
  const mm = String(quando.getMinutes()).padStart(2, "0");
  return (
    <div className={`painel-tempo${rodando ? " rodando" : ""}`} aria-label={`relógio simulado: ${quando.toLocaleString("pt-BR")}`}>
      <div className="painel-data">
        <Virar valor={dd} />
        <Virar valor={MESES[quando.getMonth()]} largo />
        <Virar valor={String(quando.getFullYear())} largo />
      </div>
      <div className="painel-hora"><Virar valor={hh} /><span className="dois-pontos">:</span><Virar valor={mm} /></div>
      <small>{rodando ? "relógio simulado · em andamento" : "o dia começa em"}</small>
    </div>
  );
}

function MaquinaDoTempo({ llm }: { llm: boolean }) {
  const lista = useDados(() => get<ListaRodadas>("/reproducao/rodadas"));
  const [selecionada, setSelecionada] = useState<string | null>(null);
  const rodadaId = selecionada || lista.dados?.ativa?.id || lista.dados?.rodadas[0]?.id || null;
  const detalhe = useDados(
    () => (rodadaId ? get<{ rodada: Rodada; casos: Caso[] }>(`/reproducao/rodadas/${rodadaId}`) : Promise.resolve(null)),
    [rodadaId],
  );
  const [inicio, setInicio] = useState("2018-03-01");
  const [limite, setLimite] = useState(5);
  const [ritmo, setRitmo] = useState(4);
  const acao = useAcao();
  const ativa = lista.dados?.ativa || null;
  const rodada = detalhe.dados?.rodada || null;
  const viva = ativa?.status === "rodando";

  useEffect(() => {
    if (!ativa) return;
    const t = setInterval(() => { lista.recarregar(); detalhe.recarregar(); }, 2000);
    return () => clearInterval(t);
  }, [ativa?.id, lista.recarregar, detalhe.recarregar]);

  const controlar = (caminho: string, corpo?: unknown) =>
    acao.executar(async () => {
      const r = await post<Rodada>(caminho, corpo);
      if (r?.id) setSelecionada(r.id);
      lista.recarregar();
      detalhe.recarregar();
    });

  const emCurso = ativa && rodada && rodada.id === ativa.id ? rodada : ativa;
  const quando = emCurso ? new Date(emCurso.relogio) : new Date(`${inicio}T00:00:00`);
  const marcador = `${quando.getFullYear()}-${quando.getMonth()}`;
  const casos = useMemo(() => [...(detalhe.dados?.casos || [])].sort((a, b) =>
    grupo(a) - grupo(b)
    || (grupo(a) === 1 ? (PRIO[a.prioridade || ""] ?? 3) - (PRIO[b.prioridade || ""] ?? 3) : 0)
    || String(a.criado_em).localeCompare(String(b.criado_em))), [detalhe.dados]);
  const pendentes = casos.some((c) => grupo(c) < 3);
  const fila = useDados(() => get<EstadoFila>("/fila").catch(() => null));
  useEffect(() => {
    if (ativa || !pendentes) return;  // a rodada já terminou de chegar, mas a fila ainda está andando
    const t = setInterval(() => { detalhe.recarregar(); fila.recarregar(); }, 2000);
    return () => clearInterval(t);
  }, [ativa, pendentes, detalhe.recarregar, fila.recarregar]);
  useEffect(() => {
    if (!ativa) return;
    const t = setInterval(fila.recarregar, 2000);
    return () => clearInterval(t);
  }, [ativa?.id, fila.recarregar]);
  const conta = (f: (c: Caso) => boolean) => casos.filter(f).length;
  const placar = {
    fila: conta((c) => grupo(c) === 1 || grupo(c) === 2),
    trabalhando: conta((c) => grupo(c) === 0),
    resolvidos: conta((c) => c.status === "concluido" || c.status === "em_andamento"),
    pessoa: conta((c) => c.status === "aguardando_humano"),
  };
  const naFila = casos.filter((c) => grupo(c) === 1);
  const flip = useFlip(casos.map((c) => c.id).join("|"));
  const progresso = emCurso ? Math.min(1, emCurso.processados / emCurso.limite) : 0;

  return (
    <div className="maquina">
      {acao.erro && <Aviso tom="erro">{acao.erro}</Aviso>}
      <section className="maquina-console">
        <Painel quando={quando} rodando={!!viva} />

        <div className="maquina-controles">
          <div className="regua" role="listbox" aria-label="Mês de partida">
            {LINHA.map(({ ano, mes }) => {
              const k = `${ano}-${mes}`;
              return (
                <button key={k} role="option" aria-selected={k === marcador} disabled={!!ativa} title={`${MESES[mes]} ${ano}`}
                  className={`regua-mes${k === marcador ? " marcado" : ""}${mes === 0 ? " ano" : ""}`}
                  onClick={() => setInicio(`${ano}-${String(mes + 1).padStart(2, "0")}-01`)}>
                  {(mes === 0 || (ano === 2016 && mes === 8)) && <span className="regua-ano">{ano}</span>}
                </button>
              );
            })}
          </div>
          {!ativa && (
            <div className="maquina-opcoes">
              <div className="opcao">
                <small>Casos</small>
                <div className="segmentos pequeno">{QUANTOS.map((q) => <button key={q} className={limite === q ? "ativo" : ""} onClick={() => setLimite(q)}>{q}</button>)}</div>
              </div>
              <div className="opcao">
                <small>Chegada</small>
                <div className="segmentos pequeno">{RITMOS.map(([n, s]) => <button key={n} className={ritmo === s ? "ativo" : ""} onClick={() => setRitmo(s)}>{n}</button>)}</div>
              </div>
              <div className="opcao">
                <small>Ajuste fino</small>
                <input type="date" min="2016-09-01" max="2018-10-31" value={inicio} onChange={(e) => setInicio(e.target.value)} />
              </div>
            </div>
          )}
        </div>

        <div className="maquina-acao">
          {!ativa ? (
            <button className="alavanca" disabled={!llm || acao.ocupado}
              onClick={() => controlar("/reproducao/rodadas", { inicio_simulado: `${inicio}T00:00:00`, limite, intervalo_s: ritmo })}>
              <span className="alavanca-anel" />
              <Play size={30} fill="currentColor" />
            </button>
          ) : (
            <div className="alavanca ligada" style={{ ["--p" as any]: progresso }}>
              <svg viewBox="0 0 100 100" className="alavanca-progresso" aria-hidden><circle cx="50" cy="50" r="46" /><circle cx="50" cy="50" r="46" className="feito" /></svg>
              <b>{emCurso!.processados}<small>/{emCurso!.limite}</small></b>
            </div>
          )}
          {!ativa ? <small className="mudo">Iniciar · ≈ US$ {(limite * 0.01).toFixed(2).replace(".", ",")}</small> : (
            <div className="botoes">
              {viva
                ? <button className="botao fantasma pequeno" disabled={acao.ocupado} onClick={() => controlar(`/reproducao/rodadas/${ativa.id}/pausar`)}><Pause size={14} /> Pausar</button>
                : <button className="botao pequeno" disabled={!llm || acao.ocupado} onClick={() => controlar(`/reproducao/rodadas/${ativa.id}/retomar`)}><Play size={14} /> Retomar</button>}
              <button className="botao perigo pequeno" disabled={acao.ocupado} onClick={() => controlar(`/reproducao/rodadas/${ativa.id}/parar`)}><Square size={13} /> Parar</button>
            </div>
          )}
        </div>
      </section>

      <section className={`esteira${viva ? " andando" : ""}`}>
        <header>
          <h2>Chegadas</h2>
          {rodada?.motivo_fim && <span className="mudo">{rodada.motivo_fim}</span>}
          {(lista.dados?.rodadas.length || 0) > 1 && (
            <div className="viagens">
              {lista.dados!.rodadas.slice(0, 5).map((r) => (
                <button key={r.id} className={r.id === rodadaId ? "ativo" : ""} onClick={() => setSelecionada(r.id)} title={`${r.processados}/${r.limite} casos`}>
                  {fmtData(r.inicio_simulado)}
                </button>
              ))}
            </div>
          )}
        </header>
        {casos.length > 0 && (
          <div className="placar" aria-live="polite">
            <span className="placar-item fila"><Hourglass size={16} /><b>{placar.fila}</b> na fila</span>
            <span className={`placar-item trabalhando${placar.trabalhando ? " ativo" : ""}`}><Bot size={16} /><b>{placar.trabalhando}</b> sendo atendidos</span>
            <span className="placar-item ok"><CircleCheck size={16} /><b>{placar.resolvidos}</b> resolvidos</span>
            <span className="placar-item pessoa"><Hand size={16} /><b>{placar.pessoa}</b> com uma pessoa</span>
            {fila.dados && <span className="placar-nota">até {fila.dados.trabalhadores} casos atendidos ao mesmo tempo · a fila segue a prioridade dada pelo Executivo</span>}
            {fila.dados?.sem_orcamento && <span className="placar-nota alerta">fila parada: o orçamento reservado chegou ao limite</span>}
          </div>
        )}
        <div className="chegadas-lista">
          {casos.length === 0 && <p className="esteira-vazia">{ativa ? "Esperando o primeiro fato do histórico…" : "Escolha o mês, aperte o play e veja os casos chegando ao longo do dia."}</p>}
          {casos.map((c, i) => (
            <div key={c.id} ref={flip(c.id)} className={`chegada-linha g${grupo(c)}`} style={{ ["--i" as any]: i }}>
              <button className={`pacote ${c.tipo}`} onClick={() => ir(`/casos/${c.id}`)} title="Abrir o caso">
                <span className="pacote-topo">{c.tipo === "pedido" ? <Truck size={15} /> : <Star size={15} />}<time>{fmtData(c.data_historica)}</time></span>
                <b>{assunto(c.natureza, c.titulo)}</b>
                <small>{c.titulo.replace(/^Avaliação |^Pedido /, "")}</small>
                <span className="pacote-rodape">
                  <span className={`pacote-status ${c.status}${grupo(c) === 1 || grupo(c) === 2 ? " fila" : ""}`}>{rotuloStatus(c, naFila.indexOf(c) + 1)}</span>
                  {c.prioridade && <span className={`pacote-prio ${c.prioridade}`}>{c.prioridade === "media" ? "média" : c.prioridade}</span>}
                </span>
              </button>
              <LinhaDeAgentes caso={c} />
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

// ---- linha de agentes: quem já atuou, quem está atuando agora e o que falta -----------------------
const FINAIS = ["concluido", "aguardando_humano", "falhou", "bloqueado", "em_andamento"];
type Passo = { chave: string; icone: LucideIcon; rotulo: string; cor: string; feito: boolean; espera?: boolean; dica?: string };
const ESPEC: Record<string, { icone: LucideIcon; rotulo: string; cor: string }> = {
  jornada: { icone: HeartHandshake, rotulo: "Atendimento", cor: "jornada" },
  logistico: { icone: Truck, rotulo: "Logística", cor: "logistico" },
};
const CURTO: Record<string, string> = { CX: "CX", "Gestor de contas": "Contas", "Gestão de operações": "Gestão" };

function montarPassos(eventos: Evento[], status: string, etapa: string | null): { passos: Passo[]; agora: number } {
  const passos: Passo[] = [{ chave: "chegou", icone: Inbox, rotulo: "Chegou", cor: "regra", feito: true }];
  const pessoas: string[] = [];
  for (const e of eventos) {
    const d = e.dados || {};
    if (e.tipo === "executivo.triagem" && !passos.some((p) => p.chave === "triagem")) {
      passos.push({ chave: "triagem", icone: Briefcase, rotulo: "Executivo", cor: "executivo", feito: true });
    } else if (e.tipo === "fila.entrou") {
      passos.push({ chave: `fila-${e.seq}`, icone: Hourglass, rotulo: "Fila", cor: "fila", feito: false, espera: true,
        dica: `esperando um agente livre · prioridade ${d.prioridade === "media" ? "média" : d.prioridade}` });
    } else if (e.tipo === "fila.saiu") {
      const f = [...passos].reverse().find((p) => p.chave.startsWith("fila-"));
      if (f) { f.feito = true; f.espera = false; f.dica = d.espera_s != null ? `esperou ${Math.round(d.espera_s)} s na fila` : f.dica; }
    } else if (e.tipo === "delegacao.enviada") {
      const esp = ESPEC[d.destinatario] || ESPEC.logistico;
      passos.push({ chave: `esp-${d.ordem}-${e.seq}`, icone: esp.icone, rotulo: esp.rotulo, cor: esp.cor, feito: false });
    } else if (e.tipo === "especialista.respondeu") {
      const aberto = [...passos].reverse().find((p) => p.chave.startsWith("esp-") && !p.feito);
      if (aberto) aberto.feito = true;
    } else if (e.tipo === "executivo.avaliacao") {
      passos.push({ chave: `avaliou-${e.seq}`, icone: Briefcase, rotulo: "Executivo decide", cor: "executivo", feito: true });
    } else if (e.tipo === "caso.escalado" && d.responsavel) {
      pessoas.push(CURTO[d.responsavel] || d.responsavel);
    }
  }
  const final = FINAIS.includes(status);
  if (final) {
    // delegação que não chegou a rodar (o caso foi encerrado ou escalado antes) não entra no desenho
    for (let k = passos.length - 1; k >= 0; k--) if (!passos[k].feito) passos.splice(k, 1);
    if (!passos.some((p) => p.chave === "triagem")) passos.push({ chave: "regra", icone: Workflow, rotulo: "Regra", cor: "regra", feito: true });
    if (status === "aguardando_humano" || pessoas.length) passos.push({ chave: "pessoa", icone: Hand, rotulo: pessoas.length ? pessoas.join(" + ") : "Pessoa", cor: "pessoa", feito: true });
    else if (status === "falhou" || status === "bloqueado") passos.push({ chave: "fim", icone: CircleX, rotulo: "Falhou", cor: "falhou", feito: true });
    else passos.push({ chave: "fim", icone: CircleCheck, rotulo: "Resolvido", cor: "ok", feito: true });
    return { passos, agora: -1 };
  }
  // ainda não triado: espera o Executivo na fila de chegada
  if (status === "recebido") {
    passos.push({ chave: "fila-chegada", icone: Hourglass, rotulo: "Fila", cor: "fila", feito: false, espera: true, dica: "esperando o Executivo triar" });
    passos.push({ chave: "exec-futuro", icone: Briefcase, rotulo: "Executivo", cor: "executivo", feito: false });
  }
  // triado e na fila: mostra quem vai investigar quando chegar a vez
  const entrou = [...eventos].reverse().find((e) => e.tipo === "fila.entrou");
  if (status === "delegado" && etapa === "na_fila" && entrou) {
    const esp = ESPEC[entrou.dados?.destinatario] || ESPEC.logistico;
    passos.push({ chave: "esp-futuro", icone: esp.icone, rotulo: esp.rotulo, cor: esp.cor, feito: false });
  }
  // em andamento: descobre quem está trabalhando agora
  let agora = passos.findIndex((p) => !p.feito);
  if (agora < 0) {
    const ultimo = passos[passos.length - 1];
    const rotulo = !passos.some((p) => p.chave === "triagem") ? "Executivo" : ultimo.chave.startsWith("esp-") ? "Executivo decide" : "…";
    passos.push({ chave: `pensando-${passos.length}`, icone: rotulo === "…" ? Workflow : Briefcase, rotulo, cor: rotulo === "…" ? "regra" : "executivo", feito: false });
    agora = passos.length - 1;
  }
  passos.push({ chave: "desfecho", icone: CircleCheck, rotulo: "Desfecho", cor: "futuro", feito: false });
  return { passos, agora };
}

function LinhaDeAgentes({ caso }: { caso: Caso }) {
  const [eventos, setEventos] = useState<Evento[]>([]);
  const proximo = useRef(0);
  const final = FINAIS.includes(caso.status);
  useEffect(() => {
    let vivo = true;
    const buscar = () =>
      get<{ eventos: Evento[]; proximo: number }>(`/casos/${caso.id}/eventos?apos=${proximo.current}`)
        .then((r) => {
          if (!vivo || !r.eventos.length) return;
          proximo.current = r.proximo;
          setEventos((a) => [...a, ...r.eventos]);
        })
        .catch(() => undefined);
    buscar();
    if (final) return () => { vivo = false; };
    const t = setInterval(buscar, 1500);
    return () => { vivo = false; clearInterval(t); };
  }, [caso.id, final]);

  const { passos, agora } = montarPassos(eventos, caso.status, caso.etapa);
  return (
    <ol className="linha-agentes" aria-label="Agentes que atuaram no caso">
      {passos.map((p, i) => {
        const Icone = p.icone;
        const estado = i === agora ? (p.espera ? "espera" : "agora") : p.feito ? "feito" : "futuro";
        return (
          <li key={p.chave} className={`no-agente ${p.cor} ${estado}`}>
            {i > 0 && <span className={`liga ${estado}`} aria-hidden />}
            <span className="no-circulo" title={p.dica || p.rotulo}><Icone size={17} strokeWidth={2} /></span>
            <small>{p.rotulo}</small>
          </li>
        );
      })}
    </ol>
  );
}

// FLIP: quando a fila se reorganiza, cada linha desliza da posição antiga para a nova
function useFlip(ordem: string) {
  const elementos = useRef(new Map<string, HTMLElement>());
  const antes = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const calmo = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const agora = new Map<string, number>();
    elementos.current.forEach((el, k) => {
      agora.set(k, el.offsetTop);
      const y = antes.current.get(k);
      if (!calmo && y != null && Math.abs(y - el.offsetTop) > 2) {
        el.animate([{ transform: `translateY(${y - el.offsetTop}px)` }, { transform: "none" }],
          { duration: 650, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" });
      }
    });
    antes.current = agora;
  }, [ordem]);
  return (k: string) => (el: HTMLElement | null) => { if (el) elementos.current.set(k, el); else elementos.current.delete(k); };
}

function rotuloStatus(c: Caso, posicao = 0) {
  if (c.status === "recebido") return "esperando o Executivo";
  if (c.status === "em_triagem") return "Executivo triando";
  if (c.status === "delegado" && c.etapa === "na_fila") return posicao ? `na fila · ${posicao}º` : "na fila";
  if (c.status === "concluido") return "resolvido";
  if (c.status === "aguardando_humano") return "com uma pessoa";
  if (c.status === "falhou" || c.status === "bloqueado") return "falhou";
  if (c.status === "em_andamento") return "em andamento";
  return "agentes trabalhando…";
}

// ---- Avaliações de clientes ----------------------------------------------------------------------
function Mural({ llm }: { llm: boolean }) {
  const [filtro, setFiltro] = useState({ uf: "", busca: "", nota_max: "3" });
  const [aplicado, setAplicado] = useState(filtro);
  const [pagina, setPagina] = useState(0);
  const lista = useDados(() => {
    const q = new URLSearchParams({ nota_max: aplicado.nota_max, pagina: String(pagina) });
    if (aplicado.uf) q.set("uf", aplicado.uf.toUpperCase());
    if (aplicado.busca) q.set("busca", aplicado.busca);
    return get<any[]>(`/avaliacoes?${q}`);
  }, [aplicado, pagina]);
  const voo = useLancar();
  return (
    <section>
      {voo.sobreposicao}
      {voo.erro && <Aviso tom="erro">{voo.erro}</Aviso>}
      <form className="mural-filtros" onSubmit={(e) => { e.preventDefault(); setPagina(0); setAplicado(filtro); }}>
        <label className="campo-busca"><Search size={16} /><input placeholder="Procurar nas avaliações (ex.: não recebi)" value={filtro.busca} onChange={(e) => setFiltro({ ...filtro, busca: e.target.value })} /></label>
        <label className="campo-curto"><MapPin size={16} /><input placeholder="UF" maxLength={2} value={filtro.uf} onChange={(e) => setFiltro({ ...filtro, uf: e.target.value })} /></label>
        <div className="segmentos pequeno">
          {["1", "2", "3"].map((n) => (
            <button type="button" key={n} className={filtro.nota_max === n ? "ativo" : ""} onClick={() => setFiltro({ ...filtro, nota_max: n })}>
              {"★".repeat(Number(n))}{n !== "1" && " ou menos"}
            </button>
          ))}
        </div>
        <button className="botao secundario">Procurar</button>
      </form>
      <Estado erro={lista.erro} carregando={lista.carregando} vazio={lista.dados?.length === 0 && "Nenhuma avaliação com esse filtro."}>
        <div className="mural">
          {(lista.dados || []).map((a, i) => (
            <article key={a.review_id} className={`postit n${a.nota}${a.caso_id ? " tratado" : ""}`} style={{ ["--i" as any]: i, ["--giro" as any]: `${((i * 37) % 7) - 3}deg` }}>
              <span className="fita" aria-hidden />
              <header>
                <span className="postit-estrelas" aria-label={`nota ${a.nota}`}>{"★".repeat(a.nota)}<i>{"★".repeat(5 - a.nota)}</i></span>
                <span>{a.uf_cliente} · {fmtData(a.criada_em)}</span>
              </header>
              <p>{a.comentario}</p>
              <footer>
                {a.caso_id
                  ? <button className="postit-botao" onClick={() => ir(`/casos/${a.caso_id}`)}>já está com os agentes <ArrowRight size={13} /></button>
                  : <button className="postit-botao forte" disabled={!llm || voo.ocupado}
                      onClick={() => voo.lancar("executivo", "Entregando a avaliação ao Executivo", () => post<{ caso: Caso }>("/casos/avaliacao", { review_id: a.review_id }))}>
                      entregar aos agentes <ArrowRight size={13} />
                    </button>}
              </footer>
              {a.caso_id && <span className="carimbo verde" aria-hidden>em tratamento</span>}
            </article>
          ))}
        </div>
        <div className="paginacao">
          <button className="botao secundario" disabled={pagina === 0} onClick={() => setPagina(pagina - 1)}>Anterior</button>
          <span>página {pagina + 1}</span>
          <button className="botao secundario" disabled={(lista.dados?.length || 0) < 30} onClick={() => setPagina(pagina + 1)}>Próxima</button>
        </div>
      </Estado>
    </section>
  );
}

// ---- Etiquetas de envio ------------------------------------------------------------------------
function Codigo({ texto }: { texto: string }) {
  // código de barras decorativo, derivado do id do pedido (sempre o mesmo para o mesmo pedido)
  const barras = Array.from(texto.slice(0, 24)).map((ch, i) => (parseInt(ch, 16) % 3) + 1 + (i % 2));
  return <span className="codigo-barras" aria-hidden>{barras.map((b, i) => <i key={i} style={{ width: b }} />)}</span>;
}

function Etiquetas({ llm }: { llm: boolean }) {
  const lista = useDados(() => get<any[]>("/pedidos/em-risco"));
  const voo = useLancar();
  return (
    <section>
      {voo.sobreposicao}
      {voo.erro && <Aviso tom="erro">{voo.erro}</Aviso>}
      <Estado erro={lista.erro} carregando={lista.carregando} vazio={lista.dados?.length === 0 && "Nenhum pedido atrasado."}>
        <div className="etiquetas">
          {(lista.dados || []).map((p, i) => (
            <article key={p.order_id} className={`etiqueta-envio${p.caso_id ? " tratado" : ""}`} style={{ ["--i" as any]: i }}>
              <header><Package size={15} /> <span>PEDIDO</span><code>{p.order_id.slice(0, 8)}</code></header>
              <div className="etiqueta-rota">
                <div><small>de</small><b>{p.uf_seller}</b></div>
                <span className="etiqueta-seta"><Truck size={16} /></span>
                <div><small>para</small><b>{p.uf_cliente}</b></div>
              </div>
              <dl>
                <div><dt>Categoria</dt><dd>{p.categoria ? semSublinhado(p.categoria) : "—"}</dd></div>
                <div><dt>Compra</dt><dd>{String(p.mes).slice(0, 7)}</dd></div>
                <div><dt>Rota</dt><dd>{semSublinhado(p.rota)}</dd></div>
              </dl>
              <Codigo texto={p.order_id} />
              <footer>
                {p.caso_id
                  ? <button className="etiqueta-botao" onClick={() => ir(`/casos/${p.caso_id}`)}>ver o caso <ArrowRight size={13} /></button>
                  : <button className="etiqueta-botao forte" disabled={!llm || voo.ocupado}
                      onClick={() => voo.lancar("executivo", "Entregando o pedido ao Executivo", () => post<{ caso: Caso }>("/casos/pedido", { order_id: p.order_id }))}>
                      entregar aos agentes <ArrowRight size={13} />
                    </button>}
              </footer>
              <span className={`carimbo${p.caso_id ? " verde" : ""}`} aria-hidden>{p.caso_id ? "em tratamento" : "prazo vencido"}</span>
            </article>
          ))}
        </div>
      </Estado>
    </section>
  );
}
