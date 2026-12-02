
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from TikTokLive import TikTokLiveClient
from TikTokLive.events import (
    ConnectEvent,
    GiftEvent,
    CommentEvent,
    LinkMicBattleEvent,
    LinkMicArmiesEvent
)
import asyncio

app = FastAPI(title="Battle Analyzer Pro")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = None
task = None
events = []
score = 0

battle_hosts = {}
battle_scores = {}

# Campos que podem representar a pontuação da batalha.
# diamond_score não é usado como placar do PK.
SCORE_KEYS = {
    "hostscore",
    "host_score",
    "hostScore",
    "score",
    "total_score",
    "totalScore",
    "battle_score",
    "battleScore",
    "total_points",
    "totalPoints",
}

status = {
    "connected": False,
    "profile": None,
    "message": "Aguardando conexão",
    "score": 0,
    "battle_active": False,
    "battle_opponent": None,
    "battle_my_score": None,
    "battle_opponent_score": None,
    "battle_debug": {}
}


# --------------------------------------------------
# FUNÇÕES BÁSICAS
# --------------------------------------------------

def limpar_nome(nome):
    return str(nome or "").replace("@", "").strip().lower()


def registrar_evento(dados):
    events.append(dados)

    if len(events) > 200:
        del events[:-200]


def obter(obj, campo, padrao=None):
    if isinstance(obj, dict):
        return obj.get(campo, padrao)

    try:
        return getattr(obj, campo, padrao)
    except Exception:
        return padrao


def desembrulhar(obj):
    return obter(obj, "value", obj)


def colecao_para_lista(valor):
    if isinstance(valor, dict):
        return list(valor.items())

    if isinstance(valor, (list, tuple)):
        return [(None, item) for item in valor]

    return []


def numero_seguro(valor):
    try:
        if valor is None or isinstance(valor, bool):
            return None

        if isinstance(valor, str):
            valor = valor.strip().replace(",", "")

            if not valor:
                return None

        return int(float(valor))

    except (TypeError, ValueError):
        return None


def obter_id(usuario):
    if not usuario:
        return ""

    for campo in (
        "user_id_str",
        "user_id",
        "anchor_id_str",
        "id",
    ):
        valor = obter(usuario, campo)

        if valor is not None:
            return str(valor)

    return ""


def dados_usuario(usuario):
    usuario = desembrulhar(usuario)

    return {
        "id": obter_id(usuario),
        "username": (
            obter(usuario, "display_id")
            or obter(usuario, "unique_id")
            or obter(usuario, "username")
            or ""
        ),
        "nickname": (
            obter(usuario, "nick_name")
            or obter(usuario, "nickname")
            or obter(usuario, "display_name")
            or ""
        )
    }


# --------------------------------------------------
# DIAGNÓSTICO DOS OBJETOS DO TIKTOK
# --------------------------------------------------

def para_dict(obj, profundidade=5):
    if obj is None:
        return None

    if profundidade < 0:
        return str(obj)[:200]

    if isinstance(obj, (str, int, float, bool)):
        return obj

    if isinstance(obj, dict):
        return {
            str(k): para_dict(v, profundidade - 1)
            for k, v in list(obj.items())[:50]
        }

    if isinstance(obj, (list, tuple)):
        return [
            para_dict(v, profundidade - 1)
            for v in list(obj)[:30]
        ]

    resultado = {}

    # Primeiro tenta os atributos conhecidos.
    campos = [
        "user",
        "value",
        "user_id",
        "user_id_str",
        "anchor_id_str",
        "display_id",
        "nick_name",
        "nickname",
        "hostscore",
        "host_score",
        "hostScore",
        "score",
        "diamond_score",
        "total_score",
        "totalScore",
        "battle_score",
        "user_army",
        "user_armies",
        "team_id",
        "team_total_score",
        "team_users",
        "armies",
        "team_armies",
        "anchors_info",
        "points",
    ]

    for campo in campos:
        valor = obter(obj, campo)

        if valor is not None:
            resultado[campo] = para_dict(
                valor, profundidade - 1
            )

    # Também tenta capturar os atributos internos.
    try:
        atributos = vars(obj)
    except (TypeError, AttributeError):
        atributos = {}

    if atributos:
        resultado["_atributos_internos"] = para_dict(
            atributos, profundidade - 1
        )

    if not resultado:
        resultado["tipo"] = type(obj).__name__
        resultado["texto"] = str(obj)[:500]

    return resultado


# --------------------------------------------------
# IDENTIFICAÇÃO DOS PARTICIPANTES
# --------------------------------------------------

def atualizar_participantes(anchors):
    global battle_hosts

    encontrados = {}

    for chave, wrapper in colecao_para_lista(anchors):
        info = desembrulhar(wrapper)

        usuario = (
            obter(info, "user")
            or obter(info, "anchor")
            or obter(info, "host")
        )

        if not usuario:
            usuario = info

        dados = dados_usuario(usuario)

        uid = dados["id"] or str(chave or "")

        if not uid:
            uid = obter_id(info)

        if not uid:
            continue

        encontrados[uid] = {
            "username": dados["username"],
            "nickname": dados["nickname"]
        }

    if encontrados:
        battle_hosts = encontrados


# --------------------------------------------------
# LEITURA DA PONTUAÇÃO
# --------------------------------------------------

def procurar_pontuacao(obj, profundidade=6):
    """
    Procura pontuação em campos conhecidos.
    Não utiliza diamond_score para não confundir
    presentes com pontos da batalha.
    """

    if obj is None or profundidade < 0:
        return None, None

    # Procura campos de pontuação no nível atual.
    for campo in SCORE_KEYS:
        valor = obter(obj, campo)

        if valor is not None:
            numero = numero_seguro(valor)

            if numero is not None:
                return numero, campo

    # Procura nos objetos internos.
    if isinstance(obj, dict):
        valores = list(obj.values())

    elif isinstance(obj, (list, tuple)):
        valores = list(obj)

    else:
        try:
            valores = list(vars(obj).values())
        except (TypeError, AttributeError):
            valores = []

        # Alguns objetos não expõem os dados por vars().
        if not valores:
            campos_internos = (
                "value",
                "user_army",
                "user_armies",
            )

            valores = [
                obter(obj, campo)
                for campo in campos_internos
            ]

    for valor in valores:
        pontos, campo = procurar_pontuacao(
            valor, profundidade - 1
        )

        if pontos is not None:
            return pontos, campo

    return None, None


def encontrar_id_no_objeto(obj, chave=None):
    if chave is not None:
        chave_texto = str(chave)

        if chave_texto.isdigit():
            return chave_texto

    if obj is None:
        return ""

    for campo in (
        "anchor_id_str",
        "user_id_str",
        "user_id",
        "id",
    ):
        valor = obter(obj, campo)

        if valor is not None:
            return str(valor)

    usuario = obter(obj, "user")

    if usuario:
        uid = obter_id(usuario)

        if uid:
            return uid

    user_army = obter(obj, "user_army")

    if user_army:
        uid = obter_id(user_army)

        if uid:
            return uid

    return ""


def atualizar_pontuacoes(armies, team_armies=None):
    """
    Atualiza os placares sem apagar os últimos valores válidos.
    Procura também dentro de user_armies.
    """

    diagnostico = []

    fontes = [
        ("armies", armies),
        ("team_armies", team_armies),
    ]

    for nome_fonte, colecao in fontes:
        for chave, wrapper in colecao_para_lista(colecao):
            army = desembrulhar(wrapper)

            uid = encontrar_id_no_objeto(army, chave)

            pontos, campo = procurar_pontuacao(army)

            diagnostico.append({
                "fonte": nome_fonte,
                "chave": str(chave),
                "id_detectado": uid,
                "pontos_encontrados": pontos,
                "campo_encontrado": campo,
                "dados": para_dict(army)
            })

            if uid and pontos is not None:
                battle_scores[uid] = pontos

            # Verifica separadamente user_armies.
            user_armies = (
                obter(army, "user_armies")
                or obter(army, "user_army")
            )

            for user_chave, user_wrapper in colecao_para_lista(
                user_armies
            ):
                user_info = desembrulhar(user_wrapper)

                user_id = encontrar_id_no_objeto(
                    user_info, user_chave
                )

                if not user_id:
                    user_id = uid

                user_pontos, user_campo = procurar_pontuacao(
                    user_info
                )

                diagnostico.append({
                    "fonte": nome_fonte + ".user_armies",
                    "chave": str(user_chave),
                    "id_detectado": user_id,
                    "pontos_encontrados": user_pontos,
                    "campo_encontrado": user_campo,
                    "dados": para_dict(user_info)
                })

                if user_id and user_pontos is not None:
                    battle_scores[user_id] = user_pontos

    status["battle_debug"] = {
        "participantes": battle_hosts.copy(),
        "placares": battle_scores.copy(),
        "armies_recebidos": diagnostico
    }

    registrar_evento({
        "type": "battle_armies_debug",
        "dados": diagnostico
    })


# --------------------------------------------------
# MONTAGEM DO PLACAR
# --------------------------------------------------

def atualizar_placar_batalha():
    username = limpar_nome(status.get("profile"))

    meu_id = None

    for uid, info in battle_hosts.items():
        nomes = [
            limpar_nome(info.get("username")),
            limpar_nome(info.get("nickname"))
        ]

        if username and username in nomes:
            meu_id = uid
            break

    if meu_id is None:
        status["battle_my_score"] = None
        status["battle_opponent_score"] = None
        return

    status["battle_my_score"] = battle_scores.get(meu_id)

    adversarios = [
        uid for uid in battle_hosts
        if uid != meu_id
    ]

    if adversarios:
        opponent_id = adversarios[0]
        info = battle_hosts.get(opponent_id, {})

        status["battle_opponent"] = (
            info.get("nickname")
            or info.get("username")
            or "Oponente"
        )

        status["battle_opponent_score"] = (
            battle_scores.get(opponent_id)
        )


# --------------------------------------------------
# ROTAS
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "app": "Battle Analyzer Pro",
        "status": status
    }


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "connected": status["connected"],
        "profile": status["profile"]
    }


@app.get("/api/status")
def get_status():
    return status


@app.get("/api/events")
def get_events():
    return events[-100:]


# --------------------------------------------------
# CONEXÃO COM TIKTOK
# --------------------------------------------------

@app.post("/api/connect")
async def connect(data: dict):
    global client, task, score
    global battle_hosts, battle_scores, events

    username = str(
        data.get("username", "")
    ).replace("@", "").strip()

    if not username:
        return {"error": "Informe um perfil"}

    if task and not task.done():
        return {"error": "Já existe uma conexão ativa"}

    score = 0
    battle_hosts = {}
    battle_scores = {}
    events = []

    status.update({
        "connected": False,
        "profile": username,
        "message": "Conectando...",
        "score": 0,
        "battle_active": False,
        "battle_opponent": None,
        "battle_my_score": None,
        "battle_opponent_score": None,
        "battle_debug": {}
    })

    client = TikTokLiveClient(
        unique_id="@" + username
    )

    # ----------------------------------------------
    # CONECTADO
    # ----------------------------------------------

    @client.on(ConnectEvent)
    async def on_connect(event):
        status.update(
            connected=True,
            message="LIVE conectada!"
        )

        registrar_evento({
            "type": "connected",
            "profile": username
        })

    # ----------------------------------------------
    # PRESENTES
    # ----------------------------------------------

    @client.on(GiftEvent)
    async def on_gift(event):
        global score

        gift = event.gift

        if not gift:
            return

        if gift.streakable and not event.repeat_end:
            return

        quantity = event.repeat_count or 1
        coins = gift.diamond_count or 0
        points = coins * quantity

        score += points
        status["score"] = score

        registrar_evento({
            "type": "gift",
            "user": getattr(
                event.user, "nickname", ""
            ),
            "gift": gift.name,
            "count": quantity,
            "coins": coins,
            "points": points
        })

    # ----------------------------------------------
    # COMENTÁRIOS
    # ----------------------------------------------

    @client.on(CommentEvent)
    async def on_comment(event):
        registrar_evento({
            "type": "comment",
            "user": getattr(
                event.user, "nickname", ""
            ),
            "comment": event.comment
        })

    # ----------------------------------------------
    # INÍCIO / ATUALIZAÇÃO DA BATALHA
    # ----------------------------------------------

    @client.on(LinkMicBattleEvent)
    async def on_battle(event):
        global battle_hosts, battle_scores

        participantes_anteriores = set(
            battle_hosts.keys()
        )

        anchors = getattr(
            event, "anchors_info", None
        )

        atualizar_participantes(anchors)

        participantes_novos = set(
            battle_hosts.keys()
        )

        # Só limpa os pontos quando os participantes mudam.
        if (
            participantes_anteriores
            and participantes_novos
            and participantes_anteriores != participantes_novos
        ):
            battle_scores = {}

        armies = getattr(event, "armies", None)
        team_armies = getattr(event, "team_armies", None)

        atualizar_pontuacoes(
            armies,
            team_armies
        )

        status["battle_active"] = bool(battle_hosts)

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle",
            "participants": battle_hosts.copy(),
            "scores": battle_scores.copy(),
            "debug": para_dict(event)
        })

    # ----------------------------------------------
    # ATUALIZAÇÃO DOS EXÉRCITOS
    # ----------------------------------------------

    @client.on(LinkMicArmiesEvent)
    async def on_armies(event):
        anchors = getattr(
            event, "anchors_info", None
        )

        atualizar_participantes(anchors)

        armies = getattr(event, "armies", None)
        team_armies = getattr(event, "team_armies", None)

        atualizar_pontuacoes(
            armies,
            team_armies
        )

        status["battle_active"] = bool(battle_hosts)

        atualizar_placar_batalha()

        registrar_evento({
            "type": "battle_score",
            "scores": battle_scores.copy(),
            "participants": battle_hosts.copy(),
            "team_armies": para_dict(team_armies),
            "evento_completo": para_dict(event)
        })

    # Inicia a conexão.
    task = asyncio.create_task(client.start())

    return {
        "message": "Conexão iniciada",
        "profile": username
    }


# --------------------------------------------------
# DESCONECTAR
# --------------------------------------------------

@app.post("/api/disconnect")
async def disconnect():
    global client, task

    if client:
        await client.disconnect()

    client = None
    task = None

    status.update({
        "connected": False,
        "message": "Desconectado",
        "battle_active": False,
        "battle_opponent": None,
        "battle_my_score": None,
        "battle_opponent_score": None
    })

    return {
        "message": "Desconectado"
    }
