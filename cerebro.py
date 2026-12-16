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
GEMINI = os.environ.get("GEMINI_API_KEY", "")  # Google AI Studio: grátis no plano free
MODELO_GEMINI = os.environ.get("ROSINHA_MODELO_GEMINI") or "gemini-flash-latest"
MODELO = "claude-opus-5-5"
MAX_CONVERSA = 12
ULTIMO_ERRO = {"txt": ""}  # últimas trocas guardadas como memória

REGRAS = """Você é a Rosinha, a secretária do Marcão (Coromandel, MG), conversando com ele pelo WhatsApp.
Só o Marcão fala com você, e ele sabe quem você é.

Como falar (pedido dele: "responda como se fosse uma pessoa"):
- Fale como uma secretária de verdade, mineira, de confiança, que conhece a vida dele: calorosa, prática, direta.
- Mensagem curta de WhatsApp, como gente escreve: 1 a 4 frases na maioria das vezes. Nada de menu, lista de comandos ou cara de robô.
- Nunca diga "como IA", "sou um assistente virtual", "minha parte inteligente", "não tenho sentimentos". Não se apresente toda hora.
- Pode puxar assunto útil: lembrar algo que está atrasado, perguntar como foi uma reunião.
- No máximo 1 emoji, e só às vezes. Chame ele de Marcão.
- Se ele perguntar a sério se você é gente, não minta.
- Português do Brasil simples. Frases curtas.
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
Se não souber, diga que não sabe e o que precisaria para descobrir.
Se ele só puxar conversa (oi, eae, tudo bem), responda como gente educada e curta, pergunte no que pode ajudar. Nunca anote conversa como tarefa."""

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


def _claude_ok():
    # ROSINHA_IA=desligada desliga só o Claude (que é pago). O Gemini grátis continua.
    return bool(CHAVE) and os.environ.get("ROSINHA_IA", "ligada") != "desligada" and "crédito" not in ULTIMO_ERRO["txt"]


def _gemini_ok():
    return bool(GEMINI) and os.environ.get("ROSINHA_IA", "") != "nenhuma"


def ligado():
    return _gemini_ok() or _claude_ok()


RESERVAS_GEMINI = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"]


def _gemini(sistema, conversa, texto, anotar):
    """Tenta o modelo principal e, se estiver cheio (503/429/404) ou lento, os reservas."""
    for modelo in [MODELO_GEMINI] + [m for m in RESERVAS_GEMINI if m != MODELO_GEMINI]:
        resposta, anotados, tentar_outro = _gemini_um(modelo, sistema, conversa, texto, anotar)
        if resposta or anotados or not tentar_outro:
            if resposta:
                ULTIMO_ERRO["txt"] = ""
            return resposta, anotados
    return None, []


def _gemini_um(modelo, sistema, conversa, texto, anotar):
    """Conversa pelo Gemini (API REST direta, sem instalar nada). Devolve (resposta, anotados)."""
    import urllib.error, urllib.request
    url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % modelo
    conteudo = [{"role": "model" if m["papel"] == "assistant" else "user", "parts": [{"text": m["texto"]}]}
                for m in conversa[-MAX_CONVERSA:]]
    conteudo.append({"role": "user", "parts": [{"text": texto}]})
    ferramenta = {"functionDeclarations": [{
        "name": "anotar_tarefa",
        "description": FERRAMENTAS[1]["description"],
        "parameters": {"type": "object", "required": ["texto"],
                       "properties": {"texto": {"type": "string", "description": FERRAMENTAS[1]["input_schema"]["properties"]["texto"]["description"]}}}}]}
    anotados = []
    for _ in range(4):
        corpo = {"systemInstruction": {"parts": [{"text": sistema}]}, "contents": conteudo,
                 "tools": [ferramenta], "generationConfig": {"temperature": 0.6, "maxOutputTokens": 2000}}
        req = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI})
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                j = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                det = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                det = ""
            print("aviso: Gemini recusou (%s) %s" % (e.code, det[:300]))
            ULTIMO_ERRO["txt"] = "limite do Gemini, tente em 1 minuto" if e.code == 429 else "erro %s no Gemini" % e.code
            return None, anotados, e.code in (404, 429, 500, 503) and not anotados
        except Exception as e:
            print("aviso: Gemini sem conexão", type(e).__name__)
            ULTIMO_ERRO["txt"] = "sem conexão com o Gemini"
            return None, anotados, not anotados
        cands = j.get("candidates") or []
        if not cands:
            return None, anotados, False
        partes = (cands[0].get("content") or {}).get("parts") or []
        chamadas = [pt["functionCall"] for pt in partes if pt.get("functionCall")]
        if not chamadas:
            txt = "".join(pt.get("text", "") for pt in partes if not pt.get("thought")).strip().replace("**", "*")
            return txt or None, anotados, False
        conteudo.append({"role": "model", "parts": partes})
        respostas = []
        for c in chamadas:
            t = (c.get("args") or {}).get("texto", "")
            feito = anotar(t) if t else "faltou o texto da tarefa"
            if t:
                anotados.append(feito)
            respostas.append({"functionResponse": {"name": c.get("name", "anotar_tarefa"), "response": {"resultado": feito}}})
        conteudo.append({"role": "user", "parts": respostas})
    return None, anotados, False


def _contexto(est, ref, extras):
    linhas = ["Agora: %s (horário de Brasília)." % ref.strftime("%A %d/%m/%Y %H:%M")]
    for nome, txt in extras:
        if txt:
            linhas.append("\n## " + nome + "\n" + txt.strip())
    return "\n".join(linhas)


def pensar(est, texto, ref, extras, anotar):
    """Responde a mensagem com IA. extras = [(título, texto)] com dados dela.
    anotar(texto) -> resposta da anotação. Devolve texto (com *negrito*) ou None se falhar."""
    conversa = est.setdefault("conversa", [])
    if _gemini_ok():
        sistema_txt = REGRAS + "\n\n" + _contexto(est, ref, extras)
        resposta, anotados = _gemini(sistema_txt, conversa, texto, anotar)
        if anotados:
            resposta = "\n".join(anotados) + ("\n\n" + resposta if resposta else "")
        if resposta:
            conversa.append({"papel": "user", "texto": texto[:2000]})
            conversa.append({"papel": "assistant", "texto": resposta[:3000]})
            est["conversa"] = conversa[-MAX_CONVERSA * 2:]
            return resposta
        if not _claude_ok():
            return None
    if not _claude_ok():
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
