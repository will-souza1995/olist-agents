// Pré-visualização do que cada lado recebe: o e-mail do cliente, o aviso no portal do seller
// e o alerta da equipe. Marca neutra e selo de simulação: nada disto é enviado de verdade,
// e o dataset não tem nome nem e-mail de ninguém (o endereço aparece mascarado).
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { AtSign, Bell, CalendarDays, Eye, Hash, Mail, MessageSquare, MoreHorizontal, Package, Paperclip, SendHorizontal, Smile, Star, Store, Users, X } from "lucide-react";
import { get, type DetalheCaso } from "./api";
import { ir } from "./paginas";
import { fmtData } from "./ui";

export type Parte = "cliente" | "seller" | "equipe";

export type DadosPrevia = {
  parte: Parte;
  mensagem: string;
  pedido?: string;            // id curto do pedido
  em?: string | null;          // quando foi (ou seria) enviada
  redator?: string;           // quem escreveu
  aprovador?: string | null;   // quem aprovou o envio (ou regra automática)
  enviada?: boolean;          // false = ainda é rascunho
  avaliacao?: { nota?: number; comentario?: string } | null;
  limitePostagem?: string | null;
  // alerta da equipe
  responsavel?: string;
  assunto?: string;
  prioridade?: string | null;
  casoId?: string;
};

const curto = (t: string) => t.replace(/\b([0-9a-f]{8})[0-9a-f]{12,24}\b/g, "$1"); // ids longos ficam curtos
const SAUDACAO = /^\s*(ol[aá]|oi|prezad|bom dia|boa tarde|boa noite|caro|cara)(?![a-zà-ú])/i; // sem \b: "á" não conta como letra para o \b

const CANAL: Record<string, string> = { CX: "cx-decisoes", "Gestor de contas": "contas-sellers", "Gestão de operações": "gestao-operacoes" };

function Estrelas({ nota }: { nota: number }) {
  return <span className="estrelas">{[1, 2, 3, 4, 5].map((i) => <Star key={i} size={13} className={i <= nota ? "cheia" : ""} />)}</span>;
}

export function JanelaPrevia({ d, fechar }: { d: DadosPrevia; fechar: () => void }) {
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => e.key === "Escape" && fechar();
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, [fechar]);
  const titulo = d.parte === "cliente" ? "Como o cliente recebe" : d.parte === "seller" ? "Como o seller recebe" : "Como a equipe é avisada";
  return createPortal(
    <div className="previa-fundo" onMouseDown={fechar}>
      <div className={`previa previa-${d.parte}`} role="dialog" aria-label={titulo} onMouseDown={(e) => e.stopPropagation()}>
        <header className="previa-topo">
          <span>{titulo}</span>
          <span className="selo-simulacao">simulação · nada foi enviado</span>
          <button className="botao icone-so" onClick={fechar} aria-label="Fechar"><X size={16} /></button>
        </header>
        <div className={`previa-corpo${d.parte === "cliente" && d.avaliacao?.comentario ? " lado-a-lado" : ""}`}>
          {d.parte === "cliente" && d.avaliacao?.comentario && (
            <div className="previa-coluna">
              <small className="previa-rotulo">O que o cliente escreveu</small>
              <div className="review-cartao">
                {d.avaliacao.nota != null && <Estrelas nota={d.avaliacao.nota} />}
                <p>“{d.avaliacao.comentario}”</p>
              </div>
            </div>
          )}
          <div className="previa-coluna">
            {d.parte === "cliente" && d.avaliacao?.comentario && <small className="previa-rotulo">O que ele recebeu</small>}
            {d.parte === "cliente" && <Email d={d} />}
            {d.parte === "seller" && <Portal d={d} />}
            {d.parte === "equipe" && <Chat d={d} fechar={fechar} />}
          </div>
        </div>
        {d.parte !== "equipe" && (
          <footer className="previa-rodape">
            Redigido por <b>{d.redator || "agente especialista"}</b> · {d.enviada === false
              ? <>ainda é rascunho: só sai depois da aprovação</>
              : <>enviado {d.aprovador ? <>após aprovação de <b>{d.aprovador}</b></> : "automaticamente após a decisão do Executivo"}</>}
            {" "}· o agente escreve, quem envia é o Backend
          </footer>
        )}
      </div>
    </div>,
    document.body,
  );
}

function Email({ d }: { d: DadosPrevia }) {
  return (
    <div className="email">
      <div className="email-barra"><span /><span /><span /></div>
      <div className="email-cabeca">
        <div className="email-remetente">
          <span className="email-avatar"><Mail size={16} /></span>
          <div><b>Marketplace · Atendimento</b><small>atendimento@marketplace.exemplo</small></div>
          <time>{d.em ? fmtData(d.em, true) : "agora"}</time>
        </div>
        <div className="email-linha"><span>Para</span> cliente•••@email.com</div>
        <div className="email-assunto">Sobre o seu pedido{d.pedido ? ` ${d.pedido}` : ""}</div>
      </div>
      <div className="email-texto">
        {!SAUDACAO.test(d.mensagem) && <p>Olá!</p>}
        {curto(d.mensagem).split(/\n+/).map((p, i) => <p key={i}>{p}</p>)}
        <p className="email-assinatura">Equipe de Atendimento<br />Marketplace</p>
      </div>
    </div>
  );
}

function Portal({ d }: { d: DadosPrevia }) {
  return (
    <div className="portal">
      <div className="portal-topo"><Store size={16} /> <b>Portal do Parceiro</b><span className="portal-sino"><Bell size={15} /><i>1</i></span></div>
      <div className="portal-aviso">
        <div className="portal-aviso-cabeca"><Package size={18} /><div><b>Atenção ao pedido {d.pedido}</b><small>{d.em ? fmtData(d.em, true) : "agora"}</small></div></div>
        {d.limitePostagem && <div className="portal-prazo">Limite de postagem: <b>{fmtData(d.limitePostagem)}</b> · <span>vencido</span></div>}
        <p>{curto(d.mensagem)}</p>
        <div className="portal-acoes"><span className="portal-botao">Informar postagem</span><span className="portal-botao fantasma">Falar com o gestor</span></div>
      </div>
    </div>
  );
}

// Chat interno da empresa (canal da equipe). Layout de chat corporativo, sem marca de nenhum produto.
const EQUIPE = "Operação Marketplace";
const CANAIS = ["geral", "cx-decisoes", "contas-sellers", "gestao-operacoes"];

function Chat({ d, fechar }: { d: DadosPrevia; fechar: () => void }) {
  const canal = CANAL[d.responsavel || ""] || "geral";
  const prioridade = d.prioridade === "media" ? "média" : d.prioridade;
  return (
    <div className="tc">
      <nav className="tc-trilho" aria-hidden>
        <span><Bell size={18} /><small>Atividade</small></span>
        <span><MessageSquare size={18} /><small>Chat</small></span>
        <span className="ativo"><Users size={18} /><small>Equipes</small></span>
        <span><CalendarDays size={18} /><small>Agenda</small></span>
      </nav>
      <aside className="tc-canais" aria-hidden>
        <b className="tc-equipe"><span className="tc-equipe-logo">OM</span>{EQUIPE}</b>
        {CANAIS.map((c) => <span key={c} className={c === canal ? "ativo" : ""}><Hash size={13} />{c}{c === canal && <i className="tc-nao-lida">1</i>}</span>)}
      </aside>
      <section className="tc-principal">
        <header className="tc-cabeca">
          <span className="tc-equipe-logo pequeno">OM</span>
          <div><b>{canal}</b><small>{EQUIPE}</small></div>
          <nav><span className="ativo">Publicações</span><span>Arquivos</span></nav>
        </header>
        <div className="tc-mural">
          <article className="tc-post">
            <span className="tc-avatar"><Bell size={16} /></span>
            <div className="tc-post-corpo">
              <div className="tc-quem"><b>Olist Agents</b><span className="tc-app">Aplicativo</span><time>{d.em ? fmtData(d.em, true) : "agora"}</time></div>
              <p className="tc-texto"><span className="tc-mencao"><AtSign size={12} />{d.responsavel}</span> há uma decisão esperando vocês.</p>
              <div className={`tc-cartao p-${d.prioridade || "media"}`}>
                <div className="tc-cartao-topo"><Bell size={15} /> Nova decisão para {d.responsavel}</div>
                <dl>
                  <dt>Assunto</dt><dd>{d.assunto || "—"}</dd>
                  {d.pedido && <><dt>Pedido</dt><dd>{d.pedido}</dd></>}
                  {prioridade && <><dt>Prioridade</dt><dd className="tc-prio">{prioridade}</dd></>}
                </dl>
                <blockquote>{curto(d.mensagem)}</blockquote>
                <div className="tc-acoes">
                  {d.casoId && <button className="tc-botao forte" onClick={() => { fechar(); ir("/decisoes"); }}>Abrir decisão</button>}
                  {d.casoId && <button className="tc-botao" onClick={() => { fechar(); ir(`/casos/${d.casoId}`); }}>Ver o caso</button>}
                </div>
              </div>
              <div className="tc-reacoes"><span>👀 1</span></div>
            </div>
          </article>
          <div className="tc-responder"><MoreHorizontal size={15} /> Responder</div>
        </div>
        <footer className="tc-escrever" aria-hidden>
          <span>Iniciar uma publicação em #{canal}</span>
          <i><Paperclip size={15} /><Smile size={15} /><SendHorizontal size={15} /></i>
        </footer>
      </section>
    </div>
  );
}

// Botão pequeno que abre a pré-visualização.
export function BotaoPrevia({ dados, rotulo, carregar }: { dados?: DadosPrevia; rotulo?: string; carregar?: () => Promise<DadosPrevia | null> }) {
  const [aberto, setAberto] = useState<DadosPrevia | null>(null);
  const [carregando, setCarregando] = useState(false);
  const abrir = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (dados) return setAberto(dados);
    if (!carregar) return;
    setCarregando(true);
    try {
      const d = await carregar();
      if (d) setAberto(d);
    } finally {
      setCarregando(false);
    }
  };
  const parte = dados?.parte;
  return (
    <>
      <button className="botao-previa" onClick={abrir} disabled={carregando}>
        <Eye size={13} /> {rotulo || (parte === "seller" ? "ver como o seller recebe" : parte === "equipe" ? "ver o alerta" : "ver como o cliente recebe")}
      </button>
      {aberto && <JanelaPrevia d={aberto} fechar={() => setAberto(null)} />}
    </>
  );
}

const REDATOR: Record<string, string> = { J1: "Especialista em atendimento", J2: "Especialista em atendimento", L1: "Especialista em logística" };
const pedidoCurto = (titulo?: string) => (titulo || "").match(/[0-9a-f]{8}/)?.[0];

// Monta a pré-visualização de um contato a partir do caso (usado no feed e na linha do tempo).
export async function previaDoCaso(casoId: string, parte: "cliente" | "seller"): Promise<DadosPrevia | null> {
  const [det, ficha] = await Promise.all([
    get<DetalheCaso>(`/casos/${casoId}`),
    get<Record<string, any>>(`/casos/${casoId}/ficha`).catch(() => ({} as Record<string, any>)),
  ]);
  const contato = det.contatos.find((c) => c.parte === parte);
  const rascunho = det.aprovacoes.flatMap((a) => (a.proposta?.rascunhos || []) as { parte: string; mensagem: string }[]).find((r) => r.parte === parte);
  const mensagem = contato?.mensagem || rascunho?.mensagem;
  if (!mensagem) return null;
  const respostas: { modo: string; saida: Record<string, any> }[] = det.caso.resultado?.respostas || [];
  const modos = parte === "cliente" ? ["J1", "J2"] : ["L1"];
  const autor = respostas.filter((r) => modos.includes(r.modo)).pop();
  const aprovada = det.aprovacoes.find((a) => a.status === "aprovada");
  return {
    parte, mensagem, pedido: pedidoCurto(det.caso.titulo) || ficha.order_id?.slice(0, 8), em: det.caso.data_historica || contato?.em, enviada: !!contato,
    redator: autor ? REDATOR[autor.modo] : undefined, aprovador: aprovada?.decidida_por || null,
    avaliacao: ficha.avaliacao ? { nota: ficha.avaliacao.nota, comentario: ficha.avaliacao.comentario } : null,
    limitePostagem: ficha.pedido?.limite_postagem,
  };
}

