"""Matriz de competências dos especialistas e validação estrutural da delegação.

Quem ESCOLHE o especialista é o Agente Executivo. O Backend não roteia: só recusa uma
delegação incoerente (destino que não cobre a natureza declarada, modo inexistente para o
tipo de caso, pergunta com dado pessoal ou injeção, limite de delegações). Várias naturezas
são cobertas pelos dois especialistas — nelas a escolha é de fato do Executivo.

Esta matriz é a fonte única: entra no prompt do Executivo (ferramenta
`competencias_dos_especialistas`), na validação e na documentação (docs/07).
"""
from __future__ import annotations

from typing import Any

from .pii import contem_dado_pessoal, parece_injecao

VERSAO = "2026-12-08.2"
MAX_DELEGACOES_POR_CASO = 2
MAX_CORRECOES_DE_DELEGACAO = 1

NATUREZAS: dict[str, str] = {
    "atraso_na_entrega": "o pedido chegou (ou vai chegar) depois do prometido",
    "nao_recebimento": "o cliente diz que não recebeu",
    "pedido_incompleto": "faltou item no pedido",
    "produto_errado_ou_diferente": "chegou produto diferente do comprado",
    "defeito_ou_qualidade": "produto com defeito ou qualidade ruim",
    "atendimento": "reclamação do atendimento ou da comunicação",
    "risco_de_postagem": "o seller passou do limite de postagem sem postar",
    "transporte": "pedido parado ou lento na transportadora",
    "outro": "não se encaixa nas anteriores",
}

COMPETENCIAS: dict[str, dict[str, Any]] = {
    "jornada": {
        "nome": "Agente da Jornada do Cliente",
        "dominio": "experiência do cliente: classificar a reclamação, conferir o relato com o pedido, "
                   "responder ou avisar o cliente (inclusive sobre atraso de postagem ou de transporte), "
                   "compensação dentro da política e encaminhamento ao CX",
        "naturezas": {"atraso_na_entrega", "nao_recebimento", "pedido_incompleto", "produto_errado_ou_diferente",
                      "defeito_ou_qualidade", "atendimento", "risco_de_postagem", "transporte", "outro"},
    },
    "logistico": {
        "nome": "Agente Logístico",
        "dominio": "operação de entrega: postagem do seller, transporte, origem do atraso, acionamento "
                   "do seller e escalonamento ao gestor de contas",
        "naturezas": {"atraso_na_entrega", "nao_recebimento", "pedido_incompleto", "risco_de_postagem",
                      "transporte", "outro"},
    },
}

# Modo que o especialista executa para cada tipo de caso (definido pelo Backend, não pelo modelo).
MODOS: dict[tuple[str, str], dict[str, str]] = {
    ("jornada", "avaliacao"): {"codigo": "J1", "descricao": "analisa a avaliação e redige a resposta ao cliente"},
    ("logistico", "avaliacao"): {"codigo": "L3", "descricao": "investiga a entrega do pedido reclamado"},
    ("logistico", "pedido"): {"codigo": "L1", "descricao": "decide a ação com o seller antes da postagem"},
    ("jornada", "pedido"): {"codigo": "J2", "descricao": "avalia avisar o cliente sobre atraso provável"},
}


def modo_para(destinatario: str, tipo_caso: str) -> str | None:
    modo = MODOS.get((destinatario, tipo_caso))
    return modo["codigo"] if modo else None


def matriz_publica(tipo_caso: str | None = None) -> dict[str, Any]:
    """Versão serializável da matriz (para o Executivo e para a interface)."""
    especialistas = []
    for chave, dados in COMPETENCIAS.items():
        modos = {tipo: m["descricao"] for (dest, tipo), m in MODOS.items() if dest == chave}
        especialistas.append({
            "destinatario": chave, "nome": dados["nome"], "dominio": dados["dominio"],
            "naturezas": sorted(dados["naturezas"]),
            "o_que_faz_neste_tipo_de_caso": modos.get(tipo_caso) if tipo_caso else modos,
        })
    return {"versao": VERSAO, "naturezas": NATUREZAS, "especialistas": especialistas,
            "limites": {"delegacoes_por_caso": MAX_DELEGACOES_POR_CASO,
                        "correcoes_de_delegacao": MAX_CORRECOES_DE_DELEGACAO}}


def validar_delegacao(destinatario: str, natureza: str, objetivo: str, pergunta: str, tipo_caso: str,
                      ordem: int, destinos_anteriores: list[str] | None = None) -> list[str]:
    """Validação ESTRUTURAL. Lista vazia = delegação aceita. Não escolhe destino."""
    motivos: list[str] = []
    anteriores = destinos_anteriores or []
    if destinatario not in COMPETENCIAS:
        return [f"destinatário desconhecido: {destinatario}"]
    if natureza not in NATUREZAS:
        motivos.append(f"natureza fora da lista fechada: {natureza}")
    elif natureza not in COMPETENCIAS[destinatario]["naturezas"]:
        cobrem = [c for c, d in COMPETENCIAS.items() if natureza in d["naturezas"]]
        motivos.append(f"{COMPETENCIAS[destinatario]['nome']} não tem competência para '{natureza}' "
                       f"(competentes: {', '.join(cobrem) or 'nenhum'})")
    if not modo_para(destinatario, tipo_caso):
        motivos.append(f"{COMPETENCIAS[destinatario]['nome']} não tem modo de trabalho para casos de {tipo_caso}")
    if len((objetivo or "").strip()) < 10:
        motivos.append("objetivo da solicitação ausente ou vago")
    if len((pergunta or "").strip()) < 10:
        motivos.append("pergunta da solicitação ausente ou vaga")
    if len(pergunta or "") > 600:
        motivos.append("pergunta longa demais (máx. 600 caracteres)")
    texto = f"{objetivo} {pergunta}"
    if contem_dado_pessoal(texto):
        motivos.append("a solicitação contém dado pessoal (LGPD)")
    if parece_injecao(texto):
        motivos.append("a solicitação contém instruções suspeitas (possível injeção vinda do comentário)")
    if ordem > MAX_DELEGACOES_POR_CASO:
        motivos.append(f"limite de {MAX_DELEGACOES_POR_CASO} delegações por caso atingido")
    if destinatario in anteriores:
        motivos.append("o mesmo especialista já investigou este caso; a segunda delegação precisa ser a outro")
    return motivos
