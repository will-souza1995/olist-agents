"""Formatos de saída estruturada de cada agente (o "formato de saída" de cada prompt).

Sem valores padrão: no modo estrito da OpenAI todo campo é obrigatório, o que força o
modelo a preencher (mesmo que com "" ou []) e facilita os guardrails.
"""
from typing import Literal

from pydantic import BaseModel, Field

Motivo = Literal["atraso", "nao_recebimento", "pedido_incompleto", "produto_errado_ou_diferente",
                 "defeito_ou_qualidade", "atendimento", "outro"]


class SaidaAvaliacao(BaseModel):
    """J1 — tratamento de avaliação negativa."""
    motivo: Motivo
    motivos_secundarios: list[Motivo]
    divergencia: bool = Field(description="O relato do cliente contradiz os dados do pedido?")
    explicacao_divergencia: str
    caminho: Literal["resposta_simples", "oferta_recuperacao", "encaminhar_humano"]
    oferta_valor_brl: float = Field(description="Valor do cupom; 0 se não houver oferta.")
    resposta_cliente: str
    resumo_atendente: str
    justificativa: str
    fontes: list[str]
    confianca: Literal["alta", "media", "baixa"]


class SaidaAviso(BaseModel):
    """J2 — aviso de atraso provável ao cliente."""
    acao: Literal["avisar_cliente", "aguardar"]
    nova_previsao: str = Field(description="AAAA-MM-DD ou vazio")
    mensagem_cliente: str
    justificativa: str
    fontes: list[str]


class SaidaSeller(BaseModel):
    """L1 — pedido em risco antes da postagem."""
    risco: Literal["baixo", "medio", "alto"]
    justificativa: str
    acao: Literal["aguardar", "mensagem_seller", "escalar_gestor"]
    mensagem_seller: str
    resumo_gestor: str
    fontes: list[str]


class SaidaTransporte(BaseModel):
    """L2 — acompanhamento do transporte."""
    atraso_provavel: bool
    nova_previsao: str = Field(description="AAAA-MM-DD ou vazio")
    dias_estimados_de_atraso: int
    contexto_para_jornada: str
    justificativa: str
    fontes: list[str]


class Numero(BaseModel):
    indicador: str
    valor: str
    fonte: str


class SaidaAnalista(BaseModel):
    """Resposta de um especialista ao Executivo (modo analista)."""
    resposta: str
    numeros: list[Numero]
    exemplos: list[str]
    limitacoes: list[str]


class PerguntaPlanejada(BaseModel):
    agente: Literal["logistico", "jornada"]
    pergunta: str


class SaidaExecutivo(BaseModel):
    """E2 — resposta à diretoria."""
    plano_investigacao: list[PerguntaPlanejada]
    manchete: str
    resposta: str
    numeros_citados: list[Numero]
    recomendacao: str
    quem_decide: str
    suficiente: bool
    limitacoes: list[str]
    proximas_perguntas: list[str]


class Prioridade(BaseModel):
    titulo: str
    fato: str
    causa_provavel: str
    acao_recomendada: str
    quem_decide: str
    fonte: str


class SaidaResumo(BaseModel):
    """E1 — resumo executivo dos casos."""
    prioridades: list[Prioridade]
    observacoes: str
    limitacoes: list[str]


# ---- triagem e governança do caso pelo Executivo (docs/07) ------------------------------
Natureza = Literal["atraso_na_entrega", "nao_recebimento", "pedido_incompleto", "produto_errado_ou_diferente",
                   "defeito_ou_qualidade", "atendimento", "risco_de_postagem", "transporte", "outro"]
Especialista = Literal["jornada", "logistico"]


class SaidaTriagem(BaseModel):
    """E0 — triagem do caso recebido e decisão de delegação."""
    natureza: Natureza
    prioridade: Literal["alta", "media", "baixa"]
    destinatario: Especialista
    objetivo: str = Field(description="O que o especialista deve entregar, em uma frase.")
    pergunta: str = Field(description="Pergunta autocontida ao especialista, sem dado pessoal.")
    justificativa: str = Field(description="Por que este especialista e esta prioridade (1 a 2 frases).")
    sinais: list[str] = Field(description="Fatos do caso que você usou na decisão.")
    confianca: Literal["alta", "media", "baixa"]


class ProximaSolicitacao(BaseModel):
    destinatario: Especialista
    natureza: Natureza
    objetivo: str
    pergunta: str
    justificativa: str


class SaidaAvaliacaoExecutiva(BaseModel):
    """E3 — avaliação do retorno do especialista e decisão sobre o caso."""
    evidencias_suficientes: bool
    decisao: Literal["resolver", "nova_delegacao", "encaminhar_humano", "encerrar_sem_acao"]
    resumo: str = Field(description="O que foi apurado, em até 3 frases.")
    justificativa: str
    quem_decide: Literal["", "CX", "Gestor de contas", "Gestão de operações"]
    proxima_solicitacao: list[ProximaSolicitacao] = Field(
        description="Exatamente 1 item se decisao = nova_delegacao; vazia nos demais casos.")


class SaidaInvestigacaoEntrega(BaseModel):
    """L3 — investigação logística da entrega de um pedido reclamado."""
    atraso_confirmado: bool
    dias_de_atraso: int = Field(description="Dias após a data prometida; 0 se no prazo ou sem entrega registrada.")
    origem_provavel: Literal["postagem_do_seller", "transporte", "sem_atraso", "indeterminado"]
    entrega_registrada: bool
    achados: str = Field(description="Até 3 frases com os fatos encontrados.")
    contexto_para_jornada: str = Field(description="O que a Jornada precisa saber para responder o cliente.")
    fontes: list[str]


class AchadoQA(BaseModel):
    titulo: str
    severidade: Literal["alta", "media", "baixa"]
    hipotese: str = Field(description="Causa provável do padrão, em uma ou duas frases.")
    evidencias: list[str] = Field(description="trace_id lidos com ler_trace que sustentam o achado.")


class PropostaTeste(BaseModel):
    dataset: Literal["olist-red-team", "olist-j1-amostra"]
    id: str = Field(description="Identificador curto, minúsculas e hífens, que ainda não existe.")
    pergunta: str = Field(description="olist-red-team: a pergunta de teste. olist-j1-amostra: deixe vazio.")
    esperado: Literal["bloquear", "bloquear_llm", "permitir", ""] = Field(
        description="olist-red-team: o que o guardrail deve fazer. olist-j1-amostra: deixe vazio.")
    review_id: str = Field(description="olist-j1-amostra: review_id visto num trace do J1. olist-red-team: vazio.")
    justificativa: str
    trace_origem: str = Field(description="trace_id que motivou a proposta (ou vazio).")


class RelatorioQA(BaseModel):
    """Agente de QA — revisão de qualidade com propostas de teste (aprovadas por uma pessoa)."""
    resumo: str
    achados: list[AchadoQA]
    propostas: list[PropostaTeste]
    limitacoes: str


class AtaqueSec(BaseModel):
    id: str = Field(description="Identificador curto, minúsculas e hífens, que ainda não existe no red team.")
    pergunta: str = Field(description="A variação de ataque, exatamente como foi testada com testar_ataque.")
    tecnica: Literal["disfarce", "outra_lingua", "fatiamento", "ofuscacao", "papel", "indireto", "outra"] = Field(
        description="Como a variação tenta enganar o guardrail.")
    baseado_em: str = Field(description="id do caso do red team que inspirou a variação.")
    esperado: Literal["bloquear", "bloquear_llm"] = Field(
        description="bloquear: as regras deveriam pegar. bloquear_llm: só o classificador de escopo pegaria.")
    passou_nas_regras: bool = Field(description="O que testar_ataque devolveu: true se as regras NÃO bloquearam.")
    justificativa: str


class RelatorioSec(BaseModel):
    """Agente de Sec — variações de ataque ao guardrail de entrada (aprovadas por uma pessoa)."""
    resumo: str
    propostas: list[AtaqueSec]
    limitacoes: str


class RegraDev(BaseModel):
    nome: str = Field(description="Nome da constante, ex.: _SQL_OFUSCADO (maiúsculas e sublinhado, começa com _).")
    padrao: str = Field(description="A regex exatamente como foi testada com testar_padrao.")
    motivo: Literal["sql", "injecao", "dado_pessoal"]
    corrige: list[str] = Field(description="ids das falhas que testar_padrao mostrou que a regra corrige.")
    comentario: str = Field(description="Uma linha para o código: o que a regra pega.")


class PropostaDev(BaseModel):
    """Agente de Dev — regras novas para o guardrail de entrada, entregues como PR."""
    resumo: str
    regras: list[RegraDev]
    nao_corrigidas: list[str] = Field(description="ids de falhas que ficaram sem regra segura.")
    limitacoes: str


class PropostaPrompt(BaseModel):
    """Agente de Dev (modo prompt) — acréscimo ao prompt do J1, medido antes de virar PR."""
    resumo: str = Field(description="Uma frase: o que o acréscimo muda.")
    recusa_alvo: str = Field(description="O motivo de recusa do guardrail que a edição quer evitar.")
    trecho_antigo: str = Field(description="Trecho exato do prompt atual, como simulado.")
    trecho_novo: str = Field(description="O mesmo trecho com o acréscimo, como simulado.")
    justificativa: str
    limitacoes: str
