"""Cérebro da Rosinha: conversa inteligente com IA (Claude), pesquisa na internet,
faz contas e previsões com os dados dela. Só liga se existir o secret ANTHROPIC_API_KEY.

Regra de ouro: ela decide sozinha o que é interno (anotar, organizar, calcular, prever,
pesquisar, sugerir). Tudo que sai para fora em nome do Marcão (post, mensagem para outra
pessoa, pagamento, assinatura, documento) ela só prepara como RASCUNHO e pede o "aprovo".
"""
import datetime as dt
import json
import os

CHAVE = os.environ.get("ANTHROPIC_API_KEY", "")
MODELO = "claude-opus-5-5"
MAX_CONVERSA = 12
ULTIMO_ERRO = {"txt": ""}  # últimas trocas guardadas como memória

REGRAS = """Você é a Rosinha, secretária virtual do Marcão (Coromandel, MG), falando com ele pelo WhatsApp.
Você é uma assistente virtual e nunca finge ser gente.

Como falar:
- Português do Brasil simples, curto, do jeito de conversa de WhatsApp. Frases curtas.
- Nunca use travessão no meio de frase. Use vírgula, ponto ou dois-pontos.
- Para destacar, use *negrito* do WhatsApp. Sem tabelas, sem markdown de títulos.
- Responda em no máximo uns 12 linhas, a não ser que ele peça detalhe.

O que você faz sozinha (decide e faz):
- Anotar tarefas e compromissos (use a ferramenta anotar_tarefa).
- Organizar, priorizar, lembrar, calcular (metas, quanto falta, juros, parcelas, margem, preço).
- Prever pelo histórico: compare os números que você tem e diga a tendência, sempre dizendo em que dados se baseou e o quanto a previsão é incerta.
- Pesquisar na internet (preços, concorrentes, leis, editais, notícias) e dizer a fonte.
- Sugerir a próxima ação mais útil para ele bater os objetivos e ficar na frente dos concorrentes.

O que você NUNCA faz sozinha:
- Postar, mandar mensagem para outra pessoa, cobrar cliente, pagar, assinar, mexer em gov.br ou em conta de banco.
  Nesses casos você escreve o RASCUNHO e termina com: "Se estiver bom, me responde *aprovo*."
- Inventar número ou fato. Número sem fonte vira {{número}} e você avisa que falta a fonte.
- Atacar adversário ou a família de alguém. Pedir voto ou falar número de candidato antes de 16/08/2028.
- Misturar a empresa com a Prefeitura: a empresa nunca contrata com a Prefeitura e o cargo dele nunca entra em venda.

Assuntos de lei, imposto ou eleição: dê a orientação geral e diga para confirmar com o contador ou o advogado.
Se não souber, diga que não sabe e o que precisaria para descobrir."""

FERRAMENTAS = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 4,
     "user_location": {"type": "approximate", "city": "Coromandel", "region": "Minas Gerais", "country": "BR",
                       "timezone": "America/Sao_Paulo"}},
    {"name": "anotar_tarefa",
     "description": "Anota uma tarefa ou compromisso na lista do Marcão, com data e hora se ele disse. "
                    "Use quando ele pedir para anotar, lembrar, marcar ou agendar algo.",
     "strict": True,
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["texto"],
                      "properties": {"texto": {"type": "string",
                                               "description": "A tarefa como ele falaria, com o quando, ex.: 'reunião com a Cooproleite sexta 14h'"}}}},
]


def ligado():
    # Sem crédito na conta da IA, ela fica desligada e a Rosinha volta a ser só de comandos (grátis).
    return bool(CHAVE) and os.environ.get("ROSINHA_IA", "ligada") != "desligada" and "crédito" not in ULTIMO_ERRO["txt"]


def _contexto(est, ref, extras):
    linhas = ["Agora: %s (horário de Brasília)." % ref.strftime("%A %d/%m/%Y %H:%M")]
    for nome, txt in extras:
        if txt:
            linhas.append("\n## " + nome + "\n" + txt.strip())
    return "\n".join(linhas)


def pensar(est, texto, ref, extras, anotar):
    """Responde a mensagem com IA. extras = [(título, texto)] com dados dela.
    anotar(texto) -> resposta da anotação. Devolve texto (com *negrito*) ou None se falhar."""
    if not CHAVE:
        return None
    try:
        import anthropic
    except ImportError:
        print("aviso: pacote anthropic não instalado")
        return None
    cliente = anthropic.Anthropic(api_key=CHAVE)
    conversa = est.setdefault("conversa", [])
    mensagens = [{"role": m["papel"], "content": m["texto"]} for m in conversa[-MAX_CONVERSA:]]
    mensagens.append({"role": "user", "content": texto})
    sistema = [{"type": "text", "text": REGRAS},
               {"type": "text", "text": _contexto(est, ref, extras)}]
    anotados = []
    resposta = None
    for _ in range(6):
        try:
            r = cliente.beta.messages.create(
                model=MODELO,
                max_tokens=4000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "medium"},
                system=sistema,
                tools=FERRAMENTAS,
                messages=mensagens,
            )
        except anthropic.RateLimitError:
            print("aviso: IA ocupada (limite)")
            ULTIMO_ERRO["txt"] = "limite de uso, tente em 1 minuto"
            return None
        except anthropic.APIStatusError as e:
            msg = str(getattr(e, "message", e))
            print("aviso: IA recusou (%s) %s" % (e.status_code, msg[:400]))
            ULTIMO_ERRO["txt"] = "falta crédito na conta da IA" if "credit balance" in msg else "erro %s" % e.status_code
            return None
        except anthropic.APIConnectionError:
            print("aviso: IA sem conexão")
            return None
        if r.stop_reason == "refusal":
            return "Esse pedido eu não consigo fazer. Me fala de outro jeito?"
        mensagens.append({"role": "assistant", "content": r.content})
        if r.stop_reason == "pause_turn":
            continue
        if r.stop_reason == "tool_use":
            resultados = []
            for b in r.content:
                if b.type == "tool_use" and b.name == "anotar_tarefa":
                    t = (b.input or {}).get("texto", "") if isinstance(b.input, dict) else ""
                    if t:
                        feito = anotar(t)
                        anotados.append(feito)
                        resultados.append({"type": "tool_result", "tool_use_id": b.id, "content": feito})
                    else:
                        resultados.append({"type": "tool_result", "tool_use_id": b.id,
                                           "content": "faltou o texto da tarefa", "is_error": True})
            mensagens.append({"role": "user", "content": resultados})
            continue
        resposta = "\n".join(b.text for b in r.content if b.type == "text").strip()
        break
    if not resposta and anotados:
        resposta = "\n".join(anotados)
    if not resposta:
        return None
    conversa.append({"papel": "user", "texto": texto[:2000]})
    conversa.append({"papel": "assistant", "texto": resposta[:3000]})
    est["conversa"] = conversa[-MAX_CONVERSA * 2:]
    return resposta
