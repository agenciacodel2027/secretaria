# Robô secretária da agência.
# Roda sozinho no GitHub Actions (de 5 em 5 minutos), sem PC ligado e sem o Claude.
# - Lê as mensagens (texto ou áudio) que você manda no WhatsApp e anota na agenda.
# - Lembra com antecedência: na véspera à noite, de manhã no dia e 1 hora antes.
# - De manhã manda o resumo: atrasadas, hoje, amanhã, clientes para retornar, sites fora do ar.
# A agenda fica no repositório PRIVADO agencia-dados (secretaria.json).
# Nada pessoal é impresso no log (o repositório do robô é público).
import cerebro
import base64, datetime as dt, html, json, os, re, sys, unicodedata, urllib.error, urllib.parse, urllib.request

GH = os.environ.get("DADOS_TOKEN", "")
REPO_DADOS = os.environ.get("REPO_DADOS", "agenciacodel2027/agencia-dados")
ARQ = "secretaria.json"
FUSO = dt.timezone(dt.timedelta(hours=-3))  # Brasília (sem horário de verão desde 2019)
HORA_MANHA, HORA_NOITE, HORA_PADRAO = 7, 19, 8
SEM = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
DIAS_SEMANA = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}


def agora():
    return dt.datetime.now(FUSO).replace(second=0, microsecond=0)


# ---------------- GitHub (agenda guardada no repositório privado) ----------------
def gh(metodo, caminho, dados=None, token=None, repo=None):
    url = "https://api.github.com/repos/" + (repo or REPO_DADOS) + caminho
    req = urllib.request.Request(url, method=metodo, data=json.dumps(dados).encode() if dados is not None else None,
                                 headers={"Authorization": "Bearer " + (token or GH), "Accept": "application/vnd.github+json",
                                          "User-Agent": "secretaria"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def carregar():
    st, j = gh("GET", "/contents/" + ARQ)
    if st == 404:
        return novo_estado(), None
    if st != 200:
        sys.exit("ERRO: não li a agenda (GitHub respondeu %s)" % st)
    return json.loads(base64.b64decode(j["content"]).decode("utf-8")), j["sha"]


FILA = "secretaria-fila.json"


def limpar_fila(vistos):
    """Tira da caixa de entrada as mensagens já tratadas. Se a ponte gravou ao mesmo tempo, tenta na próxima rodada."""
    st, j = gh("GET", "/contents/" + FILA)
    if st != 200:
        return
    try:
        fila = json.loads(base64.b64decode(j["content"]).decode("utf-8") or "[]")
    except ValueError:
        fila = []
    resto = [m for m in fila if m.get("id") not in vistos]
    if len(resto) == len(fila):
        return
    gh("PUT", "/contents/" + FILA, {"message": "Caixa de entrada da secretária", "sha": j["sha"],
                                    "content": base64.b64encode(json.dumps(resto, ensure_ascii=False).encode()).decode()})


def novo_estado():
    return {"dono": None, "offset": 0, "seq": 0, "tarefas": [], "projetos": [], "ultimo": {}, "em": 0}


def guardar(est, sha):
    est["em"] = int(dt.datetime.now().timestamp() * 1000)
    corpo = {"message": "Agenda da secretária", "content": base64.b64encode(json.dumps(est, ensure_ascii=False, indent=1).encode()).decode()}
    if sha:
        corpo["sha"] = sha
    st, _ = gh("PUT", "/contents/" + ARQ, corpo)
    if st not in (200, 201):
        sys.exit("ERRO: não guardei a agenda (GitHub respondeu %s). Tenta de novo na próxima rodada." % st)


def ler_dados_plataforma():
    st, j = gh("GET", "/contents/dados.json")
    if st != 200:
        return {}
    try:
        return json.loads(base64.b64decode(j["content"]).decode("utf-8"))
    except Exception:
        return {}


# ---------------- WhatsApp (API oficial da Meta) ----------------
WA_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WA_FONE = os.environ.get("WHATSAPP_PHONE_ID", "")
WA_DONO = re.sub(r"\D", "", os.environ.get("WHATSAPP_DONO", ""))


def sem9(n):
    """Celular do Brasil chega às vezes sem o 9 (55 34 9721-1050): compara sem ele."""
    n = re.sub(r"\D", "", str(n or ""))
    return n[:4] + n[5:] if len(n) == 13 and n.startswith("55") and n[4] == "9" else n
WA_MODELO = os.environ.get("WHATSAPP_MODELO", "lembrete_agenda")
GRAPH = "https://graph.facebook.com/v21.0/"


def graph(metodo, caminho, dados=None):
    req = urllib.request.Request(GRAPH + caminho, method=metodo, data=json.dumps(dados).encode() if dados is not None else None,
                                 headers={"Authorization": "Bearer " + WA_TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {}


def para_whats(texto):
    """O texto do robô vem com <b> e <i>; o WhatsApp usa *negrito* e _itálico_."""
    t = re.sub(r"</?b>", "*", texto)
    t = re.sub(r"</?i>", "_", t)
    return html.unescape(t)


JANELA = {"aberta": False}


def enviar(chat, texto):
    """Dentro de 24 h da última mensagem dele, manda texto livre. Fora disso, o WhatsApp só aceita modelo aprovado."""
    corpo = para_whats(texto)
    if JANELA["aberta"]:
        for i in range(0, len(corpo), 4000):
            st, j = graph("POST", WA_FONE + "/messages", {"messaging_product": "whatsapp", "to": chat, "type": "text",
                                                          "text": {"body": corpo[i:i + 4000], "preview_url": False}})
            if st >= 300:
                print("aviso: WhatsApp recusou texto (%s) %s" % (st, str((j or {}).get("error", {}).get("code", ""))))
        return
    linha_unica = re.sub(r"\s*\n+\s*", " · ", corpo).strip(" ·")[:1000]
    st, j = graph("POST", WA_FONE + "/messages", {"messaging_product": "whatsapp", "to": chat, "type": "template",
                                                  "template": {"name": WA_MODELO, "language": {"code": "pt_BR"},
                                                               "components": [{"type": "body", "parameters": [{"type": "text", "text": linha_unica}]}]}})
    if st >= 300:
        print("aviso: WhatsApp recusou o modelo (%s)" % st)


def baixar_audio(media_id):
    st, j = graph("GET", media_id)
    if st != 200 or not j.get("url"):
        return None
    req = urllib.request.Request(j["url"], headers={"Authorization": "Bearer " + WA_TOKEN, "User-Agent": "secretaria"})
    caminho = "/tmp/audio_%s.ogg" % re.sub(r"\W", "", media_id)
    with urllib.request.urlopen(req, timeout=60) as r, open(caminho, "wb") as f:
        f.write(r.read())
    return caminho


def transcrever(caminho):
    """Áudio vira texto no próprio robô (Whisper livre, sem IA paga)."""
    try:
        import subprocess
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "faster-whisper"], check=True, timeout=240)
        from faster_whisper import WhisperModel
        modelo = WhisperModel("small", device="cpu", compute_type="int8", download_root="/tmp/whisper")
        partes, _ = modelo.transcribe(caminho, language="pt", vad_filter=True)
        return " ".join(p.text.strip() for p in partes).strip()
    except Exception as e:
        print("aviso: não transcrevi o áudio (%s)" % type(e).__name__)
        return ""


# ---------------- Entender a frase (sem IA) ----------------
def sem_acento(t):
    # troca letra por letra, sem mudar o tamanho do texto (as posições continuam valendo)
    return "".join(unicodedata.normalize("NFD", c)[0] for c in t.lower())


NUM = r"(\d{1,2})"


def entender(texto, ref=None):
    """Tira data, hora e antecedência da frase. Devolve (texto_limpo, quando, tem_hora, antes_min)."""
    ref = ref or agora()
    n = sem_acento(texto)
    cortes = []
    dia = None
    hora = None
    antes = None

    def pega(padrao):
        m = re.search(padrao, n)
        if m:
            cortes.append(m.span())
        return m

    m = pega(r"\b(?:me )?(?:avis[ae]|lembr[ae])(?:-me| me)? (?:com )?(\d+) (minutos?|horas?|dias?|semanas?) (?:de antecedencia|antes)\b")
    if m:
        k = {"m": 1, "h": 60, "d": 1440, "s": 10080}[m.group(2)[0]]
        antes = int(m.group(1)) * k

    m = pega(r"\b(?:daqui a|daqui|em) (\d+|uma?|duas|meia) (minutos?|horas?|dias?|semanas?)\b")
    if m:
        q = {"um": 1, "uma": 1, "duas": 2, "meia": 0.5}.get(m.group(1)) or int(m.group(1) if m.group(1).isdigit() else 1)
        u = m.group(2)[0]
        alvo = ref + dt.timedelta(minutes=q) if u == "m" else ref + dt.timedelta(hours=q) if u == "h" else None
        if alvo:
            dia, hora = alvo.date(), (alvo.hour, alvo.minute)
        else:
            dia = (ref + dt.timedelta(days=q * (7 if u == "s" else 1))).date()

    if dia is None:
        if pega(r"\bdepois de amanha\b"):
            dia = ref.date() + dt.timedelta(days=2)
        elif pega(r"\bamanha\b"):
            dia = ref.date() + dt.timedelta(days=1)
        elif pega(r"\bhoje\b"):
            dia = ref.date()
        elif pega(r"\b(semana que vem|proxima semana)\b"):
            dia = ref.date() + dt.timedelta(days=7 - ref.weekday())  # próxima segunda
    if dia is None:
        m = pega(r"\b(?:dia )?" + NUM + r"/" + NUM + r"(?:/(\d{2,4}))?\b")
        if m:
            d, me, a = int(m.group(1)), int(m.group(2)), m.group(3)
            a = int(a) + (2000 if a and len(a) == 2 else 0) if a else ref.year
            try:
                dia = dt.date(a, me, d)
                if not m.group(3) and dia < ref.date():
                    dia = dt.date(a + 1, me, d)
            except ValueError:
                dia = None
    if dia is None:
        m = pega(r"\b(?:dia )?" + NUM + r" de (" + "|".join(MESES) + r")(?: de (\d{4}))?\b")
        if m:
            d, me = int(m.group(1)), MESES.index(m.group(2)) + 1
            a = int(m.group(3)) if m.group(3) else ref.year
            try:
                dia = dt.date(a, me, d)
                if not m.group(3) and dia < ref.date():
                    dia = dt.date(a + 1, me, d)
            except ValueError:
                dia = None
    if dia is None:
        m = pega(r"\bdia " + NUM + r"\b")
        if m:
            d = int(m.group(1))
            a, me = ref.year, ref.month
            for _ in range(3):
                try:
                    dia = dt.date(a, me, d)
                    if dia >= ref.date():
                        break
                except ValueError:
                    pass
                dia = None
                me += 1
                if me > 12:
                    me, a = 1, a + 1
    if dia is None:
        m = pega(r"\b(?:(?:n[ao]|nest[ae]|proxim[ao]|na proxima|no proximo) )?(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:[- ]feira)?\b")
        if m:
            alvo = DIAS_SEMANA[m.group(1)]
            dif = (alvo - ref.weekday()) % 7 or 7
            dia = ref.date() + dt.timedelta(days=dif)

    if hora is None:
        m = pega(r"\b(?:a )?meio[- ]dia(?: e meia)?\b")
        if m:
            hora = (12, 30 if "meia" in m.group(0) else 0)
    if hora is None:
        m = pega(r"\b(?:as |a |ate as )?" + NUM + r"(?:h|:|hs)(\d{2})?(?:\s*(?:h|hs|horas?))?(?:\s*(?:da|de) (manha|tarde|noite))?(?!\w)")
        if not m:
            m = pega(r"\b(?:as|ate as) " + NUM + r"()(?:\s*(?:horas?))?(?:\s*(?:da|de) (manha|tarde|noite))?\b")
        if not m:
            m = pega(r"\b" + NUM + r"()\s*(?:horas?)?\s*(?:da|de) (manha|tarde|noite)\b")
        if m:
            h, mi, per = int(m.group(1)), int(m.group(2) or 0), m.group(3)
            if per in ("tarde", "noite") and h < 12:
                h += 12
            if h < 24 and mi < 60:
                hora = (h, mi)
            else:
                cortes.pop()

    # texto limpo: tira os pedaços de data/hora e as palavras de comando do começo
    limpo = list(texto)
    for a, b in cortes:
        for i in range(a, b):
            limpo[i] = "\0"
    t = "".join(limpo).replace("\0", " ")
    t = re.sub(r"^\s*(me )?(lembr[ae]r?|avis[ae]r?|anot[ae]r?|agend[ae]r?|marc[ae]r?)( me)?( de| que| pra| para| a)?\s+", "", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" ,.;-")
    t = re.sub(r"\s+(n[ao]|em|às|as|a|de|do|da|dia|pra|para|e)$", "", t, flags=re.I).strip(" ,.;-")
    t = t[:1].upper() + t[1:] if t else texto.strip()

    if hora and dia is None:
        dia = ref.date() if hora > (ref.hour, ref.minute) else ref.date() + dt.timedelta(days=1)
    if dia is None:
        return t, "", False, antes
    if hora:
        return t, "%sT%02d:%02d" % (dia.isoformat(), hora[0], hora[1]), True, antes
    return t, dia.isoformat(), False, antes


def momento(q):
    if not q:
        return None
    if "T" in q:
        return dt.datetime.fromisoformat(q).replace(tzinfo=FUSO)
    return dt.datetime.fromisoformat(q + "T%02d:00" % HORA_PADRAO).replace(tzinfo=FUSO)


def quando_br(q, ref=None):
    if not q:
        return "sem data"
    ref = ref or agora()
    m = momento(q)
    d = m.date()
    nome = "hoje" if d == ref.date() else "amanhã" if d == ref.date() + dt.timedelta(days=1) else SEM[d.weekday()] + ", " + d.strftime("%d/%m") + ("" if d.year == ref.year else "/%d" % d.year)
    return nome + (" às " + m.strftime("%H:%M") if "T" in q else "")


def antes_br(minutos):
    if minutos % 10080 == 0:
        n, u = minutos // 10080, "semana"
    elif minutos % 1440 == 0:
        n, u = minutos // 1440, "dia"
    elif minutos % 60 == 0:
        n, u = minutos // 60, "hora"
    else:
        n, u = minutos, "minuto"
    return "%d %s%s" % (n, u, "s" if n > 1 else "")


def falta_br(minutos):
    h, m = divmod(minutos, 60)
    if not h:
        return "%d min" % m
    return ("%d hora%s" % (h, "s" if h > 1 else "")) + (" e %d min" % m if m else "")


# ---------------- Agenda ----------------
def pendentes(est):
    ts = [t for t in est["tarefas"] if not t.get("feito")]
    return sorted(ts, key=lambda t: (t.get("quando") == "", momento(t.get("quando")) or dt.datetime.max.replace(tzinfo=FUSO), t["n"]))


PESSOAL = r"\b(pessoal|particular|medico|medica|dentista|exame|consulta|familia|filho|filha|esposa|mae|pai|aniversario|academia|igreja|missa|culto|escola|banco|cartorio|contador|imposto|irpf|serasa|divida|dividas|devendo|devo|pagar|boleto|conta de luz|conta de agua|aluguel|carro|oficina|mecanico|cabelo|barbeiro)\b"


def tipo_de(texto):
    return "pessoal" if re.search(PESSOAL, sem_acento(texto)) else "trabalho"


def linha(t, ref=None):
    return "<b>%d</b> · %s%s — <i>%s</i>" % (t["n"], "👤 " if t.get("tipo") == "pessoal" else "", html.escape(t["texto"]), quando_br(t.get("quando"), ref))


def achar(est, n):
    return next((t for t in est["tarefas"] if t["n"] == n and not t.get("feito")), None)


# ---------------- Rascunhos (posts e site) que esperam o "aprovo" ----------------
RASC = {"arq": "secretaria-rascunhos.json", "lista": None, "sha": None, "mudou": False}


def rasc_carregar():
    st, j = gh("GET", "/contents/" + RASC["arq"])
    if st == 200:
        RASC["lista"] = json.loads(base64.b64decode(j["content"]).decode("utf-8"))
        RASC["sha"] = j["sha"]
    else:
        RASC["lista"] = []


def rasc_guardar():
    if not RASC["mudou"]:
        return
    corpo = {"message": "Rosinha: rascunhos", "content": base64.b64encode(
        json.dumps(RASC["lista"], ensure_ascii=False, indent=1).encode("utf-8")).decode()}
    if RASC["sha"]:
        corpo["sha"] = RASC["sha"]
    st, _ = gh("PUT", "/contents/" + RASC["arq"], corpo)
    if st >= 300:
        print("aviso: não salvei os rascunhos (%s)" % st)


def rasc_previa(r):
    onde = {"instagram": "📸 Instagram", "facebook": "📘 Facebook", "site": "🌐 Site", "tiktok": "🎵 TikTok"}.get(
        (r.get("canal") or "").lower(), "📝 " + (r.get("canal") or "Post"))
    perfil = (" · " + html.escape(r["perfil"])) if r.get("perfil") else ""
    quando = (" · <i>" + html.escape(r["quando"]) + "</i>") if r.get("quando") else ""
    img = ("\n🖼 " + html.escape(r["imagem"])) if r.get("imagem") else ""
    return ("<b>Rascunho R%d</b> · %s%s%s\n\n%s%s\n\nPara publicar: <b>aprovo R%d</b> · Para descartar: <b>recuso R%d</b>"
            % (r["n"], onde, perfil, quando, html.escape(r.get("texto") or ""), img, r["n"], r["n"]))


def rasc_novos():
    """Rascunhos que chegaram (de mim, do robô de redes ou do site): avisa o Marcão uma vez."""
    saida = []
    for r in RASC["lista"] or []:
        if r.get("status") == "novo":
            saida.append(rasc_previa(r))
            r["status"] = "avisado"
            RASC["mudou"] = True
    return saida


def rasc_comando(n, ref):
    m = re.match(r"^(aprovo|aprovado|aprova|recuso|recusado|descarta|nao aprovo)\s*r?\s*(\d+)?$", n)
    if n in ("rascunhos", "rascunho", "posts", "aprovar"):
        ps = [r for r in RASC["lista"] or [] if r.get("status") in ("novo", "avisado")]
        if not ps:
            return "Nenhum rascunho esperando o seu OK. ✅"
        return "\n\n".join(rasc_previa(r) for r in ps)
    if not m:
        return None
    espera = [r for r in RASC["lista"] or [] if r.get("status") in ("novo", "avisado")]
    if m.group(2):
        alvo = [r for r in espera if r["n"] == int(m.group(2))]
    else:
        alvo = espera if len(espera) == 1 else []
    if not alvo:
        if not espera:
            return "Não tem rascunho esperando. ✅"
        return "Qual deles? Mande <b>aprovo R%d</b> (ou veja todos com <b>rascunhos</b>)." % espera[0]["n"]
    r = alvo[0]
    aprovou = m.group(1).startswith("aprov")
    r["status"] = "aprovado" if aprovou else "recusado"
    r["decidido"] = ref.isoformat()
    RASC["mudou"] = True
    if aprovou:
        return "✅ <b>R%d aprovado.</b> Vai para a fila de publicação%s." % (
            r["n"], (" no horário marcado (" + html.escape(r["quando"]) + ")") if r.get("quando") else "")
    return "🗑 R%d descartado. Nada foi publicado." % r["n"]


AJUDA = ("Oi! Sou a Rosinha, sua secretária. 🌹 Pode escrever ou mandar áudio:\n\n"
         "• <i>reunião com a Nova Kasa amanhã às 14h</i>\n"
         "• <i>pagar o DAS dia 20</i>\n"
         "• <i>ligar pro Emanuel sexta 9h, me avisa 2 horas antes</i>\n"
         "• <i>anota registrar o domínio da agência</i> (sem data: comece com <b>anota</b>)\n"
         "• <i>pessoal: dentista quinta 15h</i> (marca como pessoal 👤)\n\n"
         "Comandos:\n"
         "<b>lista</b> · tudo o que falta\n<b>pessoal</b> · só os compromissos pessoais (👤)\n<b>hoje</b> · <b>amanhã</b> · <b>semana</b>\n"
         "<b>feito 3</b> · marca a 3 como feita\n<b>adiar 3 sexta 10h</b> · muda a data\n<b>apagar 3</b> · tira da agenda\n<b>dívidas</b> · o que você deve (<b>devo 500 pro Fulano</b>, <b>paguei 200 pro Fulano</b>)\n<b>despesas</b> · as contas fixas do mês\n<b>plano</b> · o plano para sair das dívidas\n<b>rascunhos</b> · posts e mudanças do site esperando o seu OK (<b>aprovo R2</b>, <b>recuso R2</b>)\n\n"
         "Eu te lembro na véspera às 19h, de manhã no dia (7h) e 1 hora antes do horário. "
         "Pode mandar áudio que eu escuto e anoto.")


# ---------------- Dívidas ----------------
def valor(txt):
    t = sem_acento(txt or "").replace("r$", "").strip()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(mil)?", t)
    if not m:
        return None
    v = float(m.group(1).replace(".", "").replace(",", ".") if m.group(1).count(".") and len(m.group(1).split(".")[-1]) == 3 else m.group(1).replace(",", "."))
    return v * 1000 if m.group(2) else v


def reais(v):
    return "R$ " + ("%.2f" % v).replace(".", ",").replace(",00", "") if v is not None else "valor PENDENTE"


def lista_dividas(est):
    ds = [d for d in est.get("dividas", []) if not d.get("quitada")]
    if not ds:
        return "Nenhuma dívida anotada."
    tot = sum(d["valor"] for d in ds if d.get("valor"))
    lin = ["💸 <b>Dívidas (%d)</b>" % len(ds)]
    for i, d in enumerate(ds, 1):
        lin.append("<b>D%d</b> · %s — %s%s" % (i, html.escape(d["credor"]), reais(d.get("valor")), (" · <i>" + html.escape(d["obs"]) + "</i>") if d.get("obs") else ""))
    lin.append("\nTotal conhecido: <b>%s</b>" % reais(tot))
    lin.append("Pagou? Mande <b>paguei 300 pro Valtene</b>. Nova: <b>devo 500 pro Fulano</b>.")
    return "\n".join(lin)


def lista_fixas(est):
    fs = est.get("fixas", [])
    if not fs:
        return "Nenhuma despesa fixa anotada."
    tot = sum(f["valor"] for f in fs if f.get("valor"))
    lin = ["🏠 <b>Despesas fixas do mês</b>"]
    for f in fs:
        lin.append("• %s — %s%s" % (html.escape(f["nome"]), reais(f.get("valor")), (" · <i>" + html.escape(f["obs"]) + "</i>") if f.get("obs") else ""))
    lin.append("\nTotal por mês: <b>%s</b>" % reais(tot))
    return "\n".join(lin)


def tratar_divida(est, texto, n):
    est.setdefault("dividas", [])
    if n in ("plano", "plano das dividas", "como resolver", "o plano"):
        p = est.get("plano") or []
        return ("🧭 <b>Plano para resolver as dívidas</b>\n\n" + "\n\n".join(html.escape(x) for x in p)) if p else "Ainda não tem plano anotado."
    if n in ("despesas", "fixas", "despesas fixas", "contas", "contas fixas", "gastos", "gastos fixos"):
        return lista_fixas(est)
    if n in ("dividas", "divida", "o que devo", "o que eu devo", "quanto devo", "quanto eu devo", "devendo"):
        return lista_dividas(est)
    m = re.match(r"^(?:to |tou |estou |eu )?(?:devo|devendo|to devendo)\s+(?:uns |umas |acho que |mais ou menos |cerca de )*(r\$ ?)?([\d.,]+\s*(?:mil)?)?\s*(?:reais )?(?:la |lá |ali )?(?:pro|pra|para|ao|a|à|o|na|no|nas|nos|do|da|dos|das|de)\s+(.+)$", n)
    if m:
        credor = texto.strip()[len(texto.strip()) - len(m.group(3)):].strip(" .")
        credor = credor[:1].upper() + credor[1:]
        v = valor(m.group(2)) if m.group(2) else None
        est["dividas"].append({"credor": credor, "valor": v, "obs": "" if v else "valor a confirmar", "desde": agora().date().isoformat()})
        return "💸 Anotei: você deve %s para %s.\nMande <b>dívidas</b> para ver todas." % (reais(v), html.escape(credor))
    m = re.match(r"^(?:paguei|pago|quitei)\s+(?:r\$ ?)?([\d.,]+\s*(?:mil)?)?\s*(?:reais )?(?:pro|pra|para|ao|a|à|o)\s+(.+)$", n)
    if m:
        alvo = m.group(2).strip(" .")
        d = next((x for x in est["dividas"] if not x.get("quitada") and (alvo in sem_acento(x["credor"]) or sem_acento(x["credor"]).split()[0] in alvo)), None)
        if not d:
            return "Não achei dívida com esse nome. Mande <b>dívidas</b>."
        v = valor(m.group(1)) if m.group(1) else None
        d.setdefault("pagamentos", []).append({"em": agora().date().isoformat(), "valor": v})
        if n.startswith("quitei") or (v and d.get("valor") and v >= d["valor"]):
            d["quitada"] = agora().date().isoformat()
            return "🎉 Quitada a dívida com %s!" % html.escape(d["credor"])
        if v and d.get("valor"):
            d["valor"] = round(d["valor"] - v, 2)
        return "✔ Pagamento de %s para %s anotado. Falta: %s." % (reais(v), html.escape(d["credor"]), reais(d.get("valor")))
    return None


SO_ANOTAR = {"sim": False}
CONHECIMENTO = {"txt": ""}


def anotar_tarefa(est, texto, ref):
    """A IA pediu para anotar: usa o caminho normal de anotação."""
    SO_ANOTAR["sim"] = True
    try:
        return tratar(est, texto, ref)
    finally:
        SO_ANOTAR["sim"] = False


def tratar(est, texto, ref):
    """Responde uma mensagem do dono. Devolve o texto da resposta."""
    n = sem_acento(texto.strip()).strip(" .!?")
    if RASC["lista"] is not None:
        rr = rasc_comando(n.lower(), ref)
        if rr:
            return rr
    if n.lower() in ("/start", "/ajuda", "ajuda", "menu", "comandos"):
        return AJUDA
    conversa_solta = bool(re.match(r"^(oi+|ola|eae|eai|e ai|opa|fala|salve|bom dia|boa tarde|boa noite|tudo bem|tudo bom|blz|beleza|obrigad[oa]|valeu|rosinha|secretaria)\b", n.lower())) and len(n) < 40
    if n in ("lista", "/lista", "tudo", "o que tenho", "o que eu tenho", "o que falta", "pendencias", "agenda"):
        ps = pendentes(est)
        return ("<b>Tudo o que falta (%d)</b>\n" % len(ps) + "\n".join(linha(t, ref) for t in ps)) if ps else "Nada pendente. 🎉"
    if n in ("hoje", "/hoje", "amanha", "/amanha", "semana", "/semana"):
        fim = {"h": 0, "a": 1, "s": 7}[n.lstrip("/")[0]]
        ini = ref.date() + dt.timedelta(days=1 if fim == 1 else 0)
        lim = ref.date() + dt.timedelta(days=fim)
        ps = [t for t in pendentes(est) if t.get("quando") and ini <= momento(t["quando"]).date() <= lim]
        if fim == 0:
            ps = [t for t in pendentes(est) if t.get("quando") and momento(t["quando"]).date() <= lim]
        tit = {0: "Hoje (e atrasadas)", 1: "Amanhã", 7: "Próximos 7 dias"}[fim]
        return ("<b>%s</b>\n" % tit + "\n".join(linha(t, ref) for t in ps)) if ps else tit + ": nada marcado."
    m = re.match(r"^(feito|feita|fiz|ok|pronto|concluido|concluida|resolvido)\s+(\d+(?:[ ,e]+\d+)*)$", n)
    if m:
        feitos = []
        for k in re.findall(r"\d+", m.group(2)):
            t = achar(est, int(k))
            if t:
                t["feito"] = ref.isoformat()
                feitos.append(t["texto"])
        return ("✔ Feito: " + "; ".join(html.escape(f) for f in feitos)) if feitos else "Não achei esse número. Mande <b>lista</b>."
    m = re.match(r"^(apagar|apaga|apague|excluir|tirar|cancelar|cancela)\s+(\d+)$", n)
    if m:
        t = achar(est, int(m.group(2)))
        if not t:
            return "Não achei esse número. Mande <b>lista</b>."
        est["tarefas"].remove(t)
        return "🗑 Tirei da agenda: " + html.escape(t["texto"])
    m = re.match(r"^(adiar|adia|mudar|muda|remarcar|remarca|passar|passa)\s+(\d+)\s+(?:pra |para )?(.+)$", n)
    if m:
        t = achar(est, int(m.group(2)))
        if not t:
            return "Não achei esse número. Mande <b>lista</b>."
        _, q, _, antes = entender(texto.strip()[len(texto.strip()) - len(m.group(3)):], ref)
        if not q:
            return "Não entendi a nova data. Exemplo: <b>adiar %d sexta 10h</b>" % t["n"]
        t["quando"], t["avisos"] = q, {}
        if antes:
            t["antes"] = antes
        return "📅 Remarquei: " + linha(t, ref)
    r = tratar_divida(est, texto, n)
    if r:
        return r
    if n in ("pessoal", "pessoais", "particular", "trabalho", "agencia"):
        tp = "trabalho" if n in ("trabalho", "agencia") else "pessoal"
        ps = [t for t in pendentes(est) if (t.get("tipo") or "trabalho") == tp]
        tit = "Compromissos pessoais" if tp == "pessoal" else "Trabalho"
        return ("<b>%s (%d)</b>\n" % (tit, len(ps)) + "\n".join(linha(t, ref) for t in ps)) if ps else tit + ": nada pendente."
    if cerebro.ligado() and not SO_ANOTAR["sim"]:
        ps = pendentes(est)
        extras = [("Tarefas pendentes (%d)" % len(ps), "\n".join(linha(t, ref) for t in ps[:60])),
                  ("Dívidas", lista_dividas(est)),
                  ("O que a Rosinha sabe (empresas, metas, regras)", CONHECIMENTO["txt"])]
        r = cerebro.pensar(est, texto, ref, extras, lambda t: anotar_tarefa(est, t, ref))
        if r:
            return r
        if not re.match(r"^(anota|anotar|lembra|lembrar|marca|marcar|agenda|agendar|reuniao|reunião)\b", sem_acento(texto.strip()), flags=re.I):
            print("aviso: IA falhou:", cerebro.ULTIMO_ERRO["txt"] or "sem conexão")
            return "Marcão, deu um probleminha aqui e não consegui pensar direito agora. Me manda de novo daqui a pouco? Se for pra anotar, começa com <b>anota</b>."
    elif not SO_ANOTAR["sim"]:
        # Sem IA: conversa não vira tarefa. Só anota se ele pedir ou se tiver data/hora.
        pedido = re.match(r"^(anota|anotar|anote|lembra|lembrar|lembre|marca|marcar|agenda|agendar|reuniao|pagar|ligar|pessoal|trabalho|agencia)\b", sem_acento(texto.strip()).lower())
        if conversa_solta:
            return "Oi, Marcão! Tô aqui. Me fala o que precisa que eu anoto ou te passo a agenda."
        if not pedido and (texto.strip().endswith("?") or not entender(texto.strip(), ref)[1]):
            return ("Marcão, agora não consigo te responder direito. Se for pra anotar, me manda começando com <b>anota</b>, "
                    "tipo <i>anota ligar pro Emanuel sexta 9h</i>.")
    # tarefa nova
    bruto = re.sub(r"^(anota|anotar|anote)\s*(a[ií]|pra mim|ai)?\s*[:,\-]?\s*", "", texto.strip(), flags=re.I) or texto.strip()
    forcado = None
    mp = re.match(r"^(pessoal|particular|trabalho|agencia|agência)\s*[:\-]\s*", bruto, flags=re.I)
    if mp:
        forcado = "trabalho" if sem_acento(mp.group(1)) in ("trabalho", "agencia") else "pessoal"
        bruto = bruto[mp.end():]
    txt, q, tem_hora, antes = entender(bruto, ref)
    est["seq"] = est.get("seq", 0) + 1
    t = {"n": est["seq"], "texto": txt, "quando": q, "criado": ref.isoformat(), "feito": "", "avisos": {}, "origem": "whatsapp", "tipo": forcado or tipo_de(bruto)}
    if antes:
        t["antes"] = antes
    est["tarefas"].append(t)
    if not q:
        return "📝 Anotado na lista (sem data): <b>%d</b> · %s\nSe quiser data, mande: <b>adiar %d sexta 10h</b>" % (t["n"], html.escape(txt), t["n"])
    avisos = ["na véspera às 19h", "às 7h do dia"]
    if tem_hora:
        avisos.append(antes_br(antes or 60) + " antes")
    elif antes:
        avisos.append(antes_br(antes) + " antes")
    if momento(q) < ref:
        return "📝 Anotado: <b>%d</b> · %s — <i>%s</i>\n⚠ Essa data já passou. Para mudar: <b>adiar %d amanhã 9h</b>" % (t["n"], html.escape(txt), quando_br(q, ref), t["n"])
    return "📅 Agendado: <b>%d</b> · %s — <i>%s</i>\nVou te lembrar %s." % (t["n"], html.escape(txt), quando_br(q, ref), ", ".join(avisos))


def lembretes(est, ref):
    """Devolve as mensagens de lembrete que já passaram da hora e ainda não foram mandadas."""
    saida = []
    for t in pendentes(est):
        if not t.get("quando"):
            continue
        m = momento(t["quando"])
        av = t.setdefault("avisos", {})
        tem_hora = "T" in t["quando"]
        antes = t.get("antes") or (60 if tem_hora else 0)
        if antes and "antes" not in av and ref >= m - dt.timedelta(minutes=antes) and ref < m:
            av["antes"] = ref.isoformat()
            saida.append("⏰ <b>Daqui a %s:</b> %s — <i>%s</i>" % (falta_br(int((m - ref).total_seconds() // 60) or 1) if antes < 1440 else antes_br(antes), html.escape(t["texto"]), quando_br(t["quando"], ref)))
        if tem_hora and "hora" not in av and ref >= m and ref < m + dt.timedelta(hours=3):
            av["hora"] = ref.isoformat()
            saida.append("🔔 <b>Agora:</b> %s (<b>%d</b>)\nQuando terminar, mande <b>feito %d</b>." % (html.escape(t["texto"]), t["n"], t["n"]))
    return saida


def sites_fora(est):
    fora = []
    for p in est.get("projetos", []):
        url = p.get("site")
        if not url or p.get("checar") is False:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 secretaria"})
            with urllib.request.urlopen(req, timeout=25) as r:
                ok = r.status < 400
        except Exception:
            ok = False
        p["ultima_checagem"] = agora().isoformat()
        p["no_ar"] = ok
        if not ok:
            fora.append(p.get("nome") or url)
    return fora


def resumo_manha(est, ref):
    ps = pendentes(est)
    hoje = ref.date()
    atras = [t for t in ps if t.get("quando") and momento(t["quando"]).date() < hoje]
    dhoje = [t for t in ps if t.get("quando") and momento(t["quando"]).date() == hoje]
    amanha = [t for t in ps if t.get("quando") and momento(t["quando"]).date() == hoje + dt.timedelta(days=1)]
    semdata = [t for t in ps if not t.get("quando")]
    partes = ["☀️ <b>Bom dia! Sua agenda de %s, %s</b>" % (["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"][hoje.weekday()], hoje.strftime("%d/%m"))]
    if atras:
        partes.append("\n⚠️ <b>Atrasadas</b>\n" + "\n".join(linha(t, ref) for t in atras))
    partes.append("\n📌 <b>Hoje</b>\n" + ("\n".join(linha(t, ref) for t in dhoje) if dhoje else "Nada marcado."))
    if amanha:
        partes.append("\n🗓 <b>Amanhã</b>\n" + "\n".join(linha(t, ref) for t in amanha))
    # avisos com antecedência longa (ex.: "me avisa 3 dias antes")
    longe = [t for t in ps if t.get("quando") and t.get("antes", 0) >= 1440 and (momento(t["quando"]).date() - hoje).days > 1 and (momento(t["quando"]).date() - hoje).days * 1440 <= t["antes"]]
    if longe:
        partes.append("\n🔭 <b>Vem aí</b>\n" + "\n".join(linha(t, ref) for t in longe))
    dados = ler_dados_plataforma()
    clis = {c.get("id"): c.get("nome") for c in dados.get("clientes", [])}
    ret = [a for a in dados.get("atendimentos", []) if a.get("proximo") and a["proximo"] <= hoje.isoformat() and a.get("etapa") not in ("fechado", "perdido")]
    if ret:
        partes.append("\n📞 <b>Clientes para retornar</b>\n" + "\n".join("• %s — %s" % (html.escape(clis.get(a.get("clienteId"), "cliente")), html.escape(a.get("titulo") or a.get("servico") or "")) for a in ret))
    fora = sites_fora(est)
    if fora:
        partes.append("\n🚨 <b>Fora do ar agora</b>\n" + "\n".join("• " + html.escape(f) for f in fora))
    elif est.get("projetos"):
        partes.append("\n✅ Todos os %d sites e sistemas estão no ar." % len([p for p in est["projetos"] if p.get("site")]))
    if semdata:
        partes.append("\n📝 <b>Sem data</b> (%d)\n" % len(semdata) + "\n".join(linha(t, ref) for t in semdata[:8]) + ("\n… mande <b>lista</b> para ver tudo." if len(semdata) > 8 else ""))
    partes.append("\nPara marcar como feita: <b>feito 3</b>")
    return "\n".join(partes)


def resumo_noite(est, ref):
    amanha = ref.date() + dt.timedelta(days=1)
    ps = [t for t in pendentes(est) if t.get("quando") and momento(t["quando"]).date() == amanha]
    if not ps:
        return None
    return "🌙 <b>Para amanhã (%s), já se prepare:</b>\n" % amanha.strftime("%d/%m") + "\n".join(linha(t, ref) for t in ps)


def manter_vivo(ref):
    """Repositório público fica sem rodar depois de 60 dias parado: o robô escreve um arquivinho a cada 20 dias."""
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not tok:
        return
    st, j = gh("GET", "/contents/vivo.txt", token=tok, repo=repo)
    if st == 200:
        try:
            ult = dt.date.fromisoformat(base64.b64decode(j["content"]).decode().strip()[:10])
            if (ref.date() - ult).days < 20:
                return
        except Exception:
            pass
    corpo = {"message": "Robô em funcionamento", "content": base64.b64encode(ref.date().isoformat().encode()).decode()}
    if st == 200:
        corpo["sha"] = j["sha"]
    gh("PUT", "/contents/vivo.txt", corpo, token=tok, repo=repo)


def rodar():
    if cerebro.ligado():
        st_c, j_c = gh("GET", "/contents/secretaria-conhecimento.md")
        if st_c == 200 and j_c.get("content"):
            CONHECIMENTO["txt"] = base64.b64decode(j_c["content"]).decode("utf-8", "replace")
    if not WA_TOKEN or not WA_FONE or not GH:
        sys.exit("ERRO: faltam as chaves WHATSAPP_TOKEN, WHATSAPP_PHONE_ID e DADOS_TOKEN.")
    rasc_carregar()
    est, sha = carregar()
    ref = agora()
    mudou = False
    novas = 0
    if WA_DONO and est.get("dono") != WA_DONO:
        est["dono"] = WA_DONO
        mudou = True
    ult = est.get("ultima_entrada")
    JANELA["aberta"] = bool(ult) and ref - dt.datetime.fromisoformat(ult) < dt.timedelta(hours=23, minutes=30)
    # 1) mensagens novas (a ponte do WhatsApp entrega aqui)
    try:
        entrada = json.loads(os.environ.get("ENTRADA") or "[]")
    except ValueError:
        entrada = []
    # caixa de entrada da ponte (secretaria-fila.json): nada se perde se um disparo for cancelado
    st_f, j_f = gh("GET", "/contents/" + FILA)
    if st_f == 200:
        try:
            entrada = entrada + json.loads(base64.b64decode(j_f["content"]).decode("utf-8") or "[]")
        except ValueError:
            pass
    vistos = est.setdefault("vistos", [])
    for msg in entrada:
        if msg.get("id") in vistos:
            continue
        vistos.append(msg.get("id"))
        del vistos[:-80]
        mudou = True
        chat = re.sub(r"\D", "", str(msg.get("de", "")))
        if not chat:
            continue
        if est.get("dono") is None:
            est["dono"] = chat
        if sem9(chat) != sem9(est["dono"]):
            continue  # número de outra pessoa: o robô é só seu
        chat = est["dono"]  # responde sempre no número cadastrado (o WhatsApp manda sem o 9)
        est["ultima_entrada"] = ref.isoformat()
        JANELA["aberta"] = True
        texto = msg.get("texto") or ""
        if msg.get("audio"):
            arq = baixar_audio(msg["audio"])
            texto = transcrever(arq) if arq else ""
            if not texto:
                enviar(chat, "Não consegui entender o áudio. Pode mandar de novo ou escrever?")
                continue
            resp = tratar(est, texto, ref)
            enviar(chat, "🎙 <i>Entendi:</i> " + html.escape(texto) + "\n\n" + resp)
            novas += 1
            continue
        if not texto.strip():
            enviar(chat, "Por enquanto eu entendo texto e áudio. 🙂")
            continue
        novas += 1
        if msg.get("anotar"):  # a ponte já conversou com ele; aqui só anota e confirma com número e data
            enviar(chat, anotar_tarefa(est, texto, ref))
            continue
        enviar(chat, tratar(est, texto, ref))
    dono = est.get("dono")
    if dono:
        # 1b) rascunhos novos esperando aprovação
        for t in rasc_novos():
            enviar(dono, t)
        # 2) lembretes na hora
        for t in lembretes(est, ref):
            enviar(dono, t)
            mudou = True
        # 3) resumo da manhã e da noite
        dia = ref.date().isoformat()
        if ref.hour >= HORA_MANHA and ref.hour < 12 and est["ultimo"].get("manha") != dia:
            enviar(dono, resumo_manha(est, ref))
            est["ultimo"]["manha"] = dia
            mudou = True
        if ref.hour >= HORA_NOITE and est["ultimo"].get("noite") != dia:
            txt = resumo_noite(est, ref)
            if txt:
                enviar(dono, txt)
            est["ultimo"]["noite"] = dia
            mudou = True
    if mudou:
        guardar(est, sha)
    rasc_guardar()
    limpar_fila(est.get("vistos", []))
    manter_vivo(ref)
    print("ok: %d mensagens, %d pendentes" % (novas, len(pendentes(est))))


if __name__ == "__main__":
    rodar()
