from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from TikTokLive import TikTokLiveClient
from TikTokLive.events import (
    ConnectEvent, GiftEvent, CommentEvent,
    LinkMicBattleEvent, LinkMicArmiesEvent
)
import asyncio
import json
import sqlite3
import time
from datetime import datetime, timezone

app = FastAPI(title="Battle Analyzer Pro")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"],
    allow_methods=["*"], allow_headers=["*"],
)

DB_PATH = "battle_analyzer.db"
client = None
task = None
events = []
score = 0
battle_hosts = {}
battle_scores = {}
ranking_users = {}
battle_supporters = {}
battle_started_at = None
last_lead = None
last_battle_signature = None
SCORE_KEYS = {
    "hostscore", "host_score", "hostScore", "score",
    "total_score", "totalScore", "battle_score",
    "battleScore", "total_points", "totalPoints",
}
status = {
    "connected": False, "profile": None,
    "message": "Aguardando conexão", "score": 0,
    "battle_active": False, "battle_opponent": None,
    "battle_my_score": None, "battle_opponent_score": None,
    "battle_debug": {}, "connected_at": None,
    "gift_count": 0, "comment_count": 0, "event_count": 0,
}

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS profiles (
            username TEXT PRIMARY KEY, created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS battles (
            id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT,
            opponent TEXT, my_score INTEGER, opponent_score INTEGER,
            result TEXT, started_at TEXT, ended_at TEXT)""")
        columns = {row["name"] for row in con.execute("PRAGMA table_info(battles)")}
        if "supporters_json" not in columns:
            con.execute("ALTER TABLE battles ADD COLUMN supporters_json TEXT NOT NULL DEFAULT '[]'")
        if "duration_seconds" not in columns:
            con.execute("ALTER TABLE battles ADD COLUMN duration_seconds INTEGER NOT NULL DEFAULT 0")

init_db()

def now():
    return datetime.now(timezone.utc).isoformat()

def registrar_evento(dados):
    item = dict(dados)
    item.setdefault("timestamp", now())
    events.append(item)
    if len(events) > 500:
        del events[:-500]
    status["event_count"] = len(events)

def alerta(tipo, mensagem, extra=None):
    registrar_evento({
        "type": "alert", "alert_type": tipo,
        "message": mensagem, "extra": extra or {}
    })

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

def limpar_nome(nome):
    return str(nome or "").replace("@", "").strip().lower()

def obter_id(usuario):
    if not usuario:
        return ""
    for campo in ("user_id_str", "user_id", "anchor_id_str", "id"):
        valor = obter(usuario, campo)
        if valor is not None:
            return str(valor)
    return ""

def dados_usuario(usuario):
    usuario = desembrulhar(usuario)
    return {
        "id": obter_id(usuario),
        "username": obter(usuario, "display_id") or obter(usuario, "unique_id") or obter(usuario, "username") or "",
        "nickname": obter(usuario, "nick_name") or obter(usuario, "nickname") or obter(usuario, "display_name") or ""
    }

def para_dict(obj, profundidade=4):
    if obj is None:
        return None
    if profundidade < 0:
        return str(obj)[:200]
    if isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(k): para_dict(v, profundidade-1) for k, v in list(obj.items())[:40]}
    if isinstance(obj, (list, tuple)):
        return [para_dict(v, profundidade-1) for v in list(obj)[:25]]
    result = {}
    try:
        attrs = vars(obj)
    except (TypeError, AttributeError):
        attrs = {}
    for k, v in attrs.items():
        if not k.startswith("_"):
            result[k] = para_dict(v, profundidade-1)
    if not result:
        for k in ("user", "value", "hostscore", "host_score", "score",
                  "user_army", "user_armies", "team_users", "team_total_score"):
            v = obter(obj, k)
            if v is not None:
                result[k] = para_dict(v, profundidade-1)
    return result or {"type": type(obj).__name__, "text": str(obj)[:300]}

def atualizar_participantes(anchors):
    global battle_hosts
    encontrados = {}
    for chave, wrapper in colecao_para_lista(anchors):
        info = desembrulhar(wrapper)
        usuario = obter(info, "user") or obter(info, "anchor") or obter(info, "host") or info
        dados = dados_usuario(usuario)
        uid = dados["id"] or str(chave or "") or obter_id(info)
        if uid:
            encontrados[uid] = {
                "username": dados["username"],
                "nickname": dados["nickname"]
            }
    battle_hosts = encontrados

def procurar_pontuacao(obj, profundidade=5):
    if obj is None or profundidade < 0:
        return None, None
    for campo in SCORE_KEYS:
        valor = obter(obj, campo)
        n = numero_seguro(valor)
        if n is not None:
            return n, campo
    if isinstance(obj, dict):
        values = list(obj.values())
    elif isinstance(obj, (list, tuple)):
        values = list(obj)
    else:
        try:
            values = list(vars(obj).values())
        except (TypeError, AttributeError):
            values = [obter(obj, k) for k in ("value", "user_army", "user_armies")]
    for value in values:
        n, field = procurar_pontuacao(value, profundidade-1)
        if n is not None:
            return n, field
    return None, None

def encontrar_id_no_objeto(obj, chave=None):
    if chave is not None and str(chave).isdigit():
        return str(chave)
    for campo in ("anchor_id_str", "user_id_str", "user_id", "id"):
        valor = obter(obj, campo)
        if valor is not None:
            return str(valor)
    for campo in ("user", "user_army"):
        uid = obter_id(obter(obj, campo))
        if uid:
            return uid
    return ""

def atualizar_pontuacoes(armies, team_armies=None):
    diagnostico = []
    for fonte, colecao in (("armies", armies), ("team_armies", team_armies)):
        for chave, wrapper in colecao_para_lista(colecao):
            army = desembrulhar(wrapper)
            uid = encontrar_id_no_objeto(army, chave)
            pontos, campo = procurar_pontuacao(army)
            diagnostico.append({
                "source": fonte, "id": uid, "score": pontos,
                "field": campo, "data": para_dict(army, 3)
            })
            if uid and pontos is not None:
                battle_scores[uid] = pontos
            nested = obter(army, "user_armies") or obter(army, "user_army")
            for user_key, user_wrapper in colecao_para_lista(nested):
                user_info = desembrulhar(user_wrapper)
                user_id = encontrar_id_no_objeto(user_info, user_key) or uid
                user_points, user_field = procurar_pontuacao(user_info)
                if user_id and user_points is not None:
                    battle_scores[user_id] = user_points
                diagnostico.append({
                    "source": fonte + ".user_armies", "id": user_id,
                    "score": user_points, "field": user_field,
                    "data": para_dict(user_info, 3)
                })
    status["battle_debug"] = {
        "participants": battle_hosts.copy(),
        "scores": battle_scores.copy(),
        "armies": diagnostico[-30:]
    }

def atualizar_placar_batalha():
    global last_lead
    username = limpar_nome(status.get("profile"))
    my_id = None
    for uid, info in battle_hosts.items():
        if username and username in {
            limpar_nome(info.get("username")),
            limpar_nome(info.get("nickname"))
        }:
            my_id = uid
            break
    if my_id is None:
        status["battle_my_score"] = None
        status["battle_opponent_score"] = None
        return
    mine = battle_scores.get(my_id)
    opponents = [uid for uid in battle_hosts if uid != my_id]
    status["battle_my_score"] = mine
    if opponents:
        oid = opponents[0]
        info = battle_hosts.get(oid, {})
        status["battle_opponent"] = info.get("nickname") or info.get("username") or "Oponente"
        status["battle_opponent_score"] = battle_scores.get(oid)
    else:
        status["battle_opponent"] = None
        status["battle_opponent_score"] = None
    a, b = status["battle_my_score"], status["battle_opponent_score"]
    if a is not None and b is not None:
        lead = "me" if a > b else "opponent" if b > a else "tie"
        if last_lead is not None and lead != last_lead:
            alerta("turnaround", "O placar mudou: " + (
                "você assumiu a liderança!" if lead == "me" else
                "o adversário assumiu a liderança!" if lead == "opponent" else
                "a batalha está empatada!"
            ), {"my_score": a, "opponent_score": b})
        last_lead = lead

def resultado_do_placar(a, b):
    if a is None or b is None:
        return "Finalizada"
    return "Vitória" if a > b else "Derrota" if b > a else "Empate"

def salvar_batalha(resultado_forcado=None):
    global battle_started_at, last_battle_signature, battle_supporters
    if not battle_started_at:
        return False
    raw_a = status.get("battle_my_score")
    raw_b = status.get("battle_opponent_score")
    a = numero_seguro(raw_a)
    b = numero_seguro(raw_b)
    opponent = status.get("battle_opponent") or "Adversário"
    result = resultado_forcado or resultado_do_placar(a, b)
    started = battle_started_at
    ended = now()
    try:
        started_dt = datetime.fromisoformat(started)
        duration = max(0, int((datetime.fromisoformat(ended) - started_dt).total_seconds()))
    except (TypeError, ValueError):
        duration = 0
    supporters = sorted(battle_supporters.values(), key=lambda x: x.get("points", 0), reverse=True)
    with db() as con:
        con.execute("""INSERT INTO battles
            (profile, opponent, my_score, opponent_score, result, started_at, ended_at, supporters_json, duration_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (status.get("profile"), opponent, a or 0, b or 0, result, started, ended,
             json.dumps(supporters[:20], ensure_ascii=False), duration))
    registrar_evento({"type": "battle_finished", "opponent": opponent,
                      "my_score": a, "opponent_score": b, "result": result,
                      "duration_seconds": duration, "supporters": supporters[:10]})
    battle_started_at = None
    last_battle_signature = None
    battle_supporters = {}
    status["battle_active"] = False
    return True

def acao_batalha_finalizada(event):
    action = obter(event, "action")
    name = getattr(action, "name", None)
    text = str(name or action or "").upper()
    # Use nomes simbólicos do enum; não assume números específicos.
    return any(token in text for token in ("END", "FINISH", "SETTLE", "RESULT"))

def processar_evento_batalha(event):
    global battle_hosts, battle_scores, battle_started_at, last_battle_signature, last_lead, battle_supporters
    anchors = obter(event, "anchors_info")
    encerrando = acao_batalha_finalizada(event)
    if anchors is not None and (colecao_para_lista(anchors) or not battle_started_at or not encerrando):
        novos = {}
        for chave, wrapper in colecao_para_lista(anchors):
            info = desembrulhar(wrapper)
            usuario = obter(info, "user") or obter(info, "anchor") or obter(info, "host") or info
            dados = dados_usuario(usuario)
            uid = dados["id"] or str(chave or "") or obter_id(info)
            if uid:
                novos[uid] = {"username": dados["username"], "nickname": dados["nickname"]}
        nova_assinatura = tuple(sorted(novos))
        if battle_started_at and novos and last_battle_signature and nova_assinatura != last_battle_signature:
            salvar_batalha()
            battle_scores = {}
            battle_hosts = {}
            last_lead = None
        battle_hosts = novos
    atualizar_pontuacoes(obter(event, "armies"), obter(event, "team_armies"))
    atualizar_placar_batalha()
    action = obter(event, "action")
    action_name = getattr(action, "name", None) or str(action or "")
    battle_id = obter(event, "battle_id")
    if acao_batalha_finalizada(event) and battle_started_at:
        result_map = obter(event, "battle_result") or {}
        registrar_evento({"type": "battle_end_signal", "action": str(action_name),
                          "battle_id": battle_id, "result_data": para_dict(result_map, 3)})
        salvar_batalha()
        battle_hosts = {}
        battle_scores = {}
        last_lead = None
    elif battle_hosts and not battle_started_at:
        battle_started_at = now()
        last_battle_signature = tuple(sorted(battle_hosts))
        battle_supporters = {}
        registrar_evento({"type": "battle_started", "participants": battle_hosts.copy(),
                          "battle_id": battle_id})
    status["battle_active"] = bool(battle_hosts)
    registrar_evento({"type": "battle", "participants": battle_hosts.copy(),
                      "scores": battle_scores.copy(), "action": str(action_name),
                      "battle_id": battle_id, "debug": para_dict(event, 3)})

@app.get("/")
def home():
    return {"app": "Battle Analyzer Pro", "status": status}

@app.get("/api/health")
def health():
    return {"ok": True, "connected": status["connected"], "profile": status["profile"]}

@app.get("/api/status")
def get_status():
    status["gift_count"] = sum(1 for e in events if e.get("type") == "gift")
    status["comment_count"] = sum(1 for e in events if e.get("type") == "comment")
    return status

@app.get("/api/events")
def get_events():
    return events[-150:]

@app.get("/api/profiles")
def get_profiles():
    with db() as con:
        rows = con.execute("SELECT username, created_at FROM profiles ORDER BY username").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/profiles")
def add_profile(data: dict):
    username = limpar_nome(data.get("username"))
    if not username:
        return {"error": "Informe um usuário"}
    with db() as con:
        con.execute("INSERT OR IGNORE INTO profiles(username, created_at) VALUES(?, ?)", (username, now()))
    return {"ok": True, "username": username}

@app.delete("/api/profiles/{username}")
def delete_profile(username: str):
    username = limpar_nome(username)
    with db() as con:
        con.execute("DELETE FROM profiles WHERE username = ?", (username,))
    return {"ok": True}

@app.get("/api/history")
def get_history(limit: int = 50):
    with db() as con:
        rows = con.execute("SELECT * FROM battles ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["supporters"] = json.loads(item.pop("supporters_json", "[]") or "[]")
        except (TypeError, ValueError):
            item["supporters"] = []
        result.append(item)
    return result

@app.get("/api/stats")
def get_stats(profile: str = ""):
    query = "SELECT result, COUNT(*) AS total FROM battles"
    params = []
    if profile:
        query += " WHERE profile = ?"
        params.append(limpar_nome(profile))
    query += " GROUP BY result"
    with db() as con:
        rows = con.execute(query, params).fetchall()
        total_row = con.execute("SELECT COUNT(*) AS total FROM battles" + (" WHERE profile = ?" if profile else ""), params).fetchone()
        recent = con.execute("SELECT profile, opponent, my_score, opponent_score, result, ended_at FROM battles" + (" WHERE profile = ?" if profile else "") + " ORDER BY id DESC LIMIT 1", params).fetchone()
    counts = {str(row["result"]): row["total"] for row in rows}
    wins, losses, draws = counts.get("Vitória", 0), counts.get("Derrota", 0), counts.get("Empate", 0)
    decided = wins + losses + draws
    return {"total": total_row["total"], "wins": wins, "losses": losses, "draws": draws,
            "finished_unknown": counts.get("Finalizada", 0),
            "win_rate": round(wins / decided * 100, 1) if decided else 0,
            "recent": dict(recent) if recent else None}

@app.post("/api/connect")
async def connect(data: dict):
    global client, task, score, battle_hosts, battle_scores, events
    global ranking_users, battle_started_at, last_lead, battle_supporters
    username = limpar_nome(data.get("username"))
    if not username:
        return {"error": "Informe um perfil"}
    if task and not task.done():
        return {"error": "Já existe uma conexão ativa. Desconecte antes de trocar de perfil."}
    score = 0
    battle_hosts, battle_scores, events, ranking_users = {}, {}, [], {}
    battle_supporters = {}
    battle_started_at = None
    last_lead = None
    status.update({
        "connected": False, "profile": username, "message": "Conectando...",
        "score": 0, "battle_active": False, "battle_opponent": None,
        "battle_my_score": None, "battle_opponent_score": None,
        "battle_debug": {}, "connected_at": None,
        "gift_count": 0, "comment_count": 0, "event_count": 0
    })
    add_profile({"username": username})
    client = TikTokLiveClient(unique_id="@" + username)

    @client.on(ConnectEvent)
    async def on_connect(event):
        status.update(connected=True, message="LIVE conectada!", connected_at=now())
        registrar_evento({"type": "connected", "profile": username})
        alerta("connected", "Conectado à LIVE de @" + username)

    @client.on(GiftEvent)
    async def on_gift(event):
        global score
        gift = getattr(event, "gift", None)
        if not gift:
            return
        if getattr(gift, "streakable", False) and not getattr(event, "repeat_end", False):
            return
        quantity = getattr(event, "repeat_count", 1) or 1
        coins = getattr(gift, "diamond_count", 0) or 0
        points = int(coins) * int(quantity)
        score += points
        status["score"] = score
        user = getattr(event, "user", None)
        nickname = getattr(user, "nickname", None) or getattr(user, "unique_id", None) or "Usuário"
        uid = obter_id(user) or nickname
        entry = ranking_users.setdefault(uid, {
            "user": nickname, "points": 0, "coins": 0, "gifts": 0
        })
        entry["points"] += points
        entry["coins"] += int(coins) * int(quantity)
        entry["gifts"] += int(quantity)
        if battle_started_at:
            battle_entry = battle_supporters.setdefault(uid, {"user": nickname, "points": 0, "coins": 0, "gifts": 0})
            battle_entry["points"] += points
            battle_entry["coins"] += int(coins) * int(quantity)
            battle_entry["gifts"] += int(quantity)
        registrar_evento({
            "type": "gift", "user": nickname,
            "gift": getattr(gift, "name", "Presente"),
            "count": int(quantity), "coins": int(coins),
            "points": points, "total_user_points": entry["points"]
        })
        if points >= 1000:
            alerta("big_gift", f"Presente importante: {nickname} enviou {getattr(gift, 'name', 'presente')} ({points} pontos)", {"user": nickname, "points": points})

    @client.on(CommentEvent)
    async def on_comment(event):
        user = getattr(event, "user", None)
        registrar_evento({
            "type": "comment",
            "user": getattr(user, "nickname", None) or "Usuário",
            "comment": getattr(event, "comment", "")
        })

    @client.on(LinkMicBattleEvent)
    async def on_battle(event):
        processar_evento_batalha(event)

    @client.on(LinkMicArmiesEvent)
    async def on_armies(event):
        anchors = obter(event, "anchors_info")
        if anchors:
            atualizar_participantes(anchors)
        atualizar_pontuacoes(obter(event, "armies"), obter(event, "team_armies"))
        status["battle_active"] = bool(battle_hosts)
        atualizar_placar_batalha()
        registrar_evento({
            "type": "battle_score", "scores": battle_scores.copy(),
            "participants": battle_hosts.copy(),
            "team_armies": para_dict(obter(event, "team_armies"), 3)
        })

    async def runner():
        try:
            await client.start()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            status.update(connected=False, message=f"Falha na conexão: {str(exc)[:180]}")
            registrar_evento({"type": "error", "message": str(exc)[:300]})
        finally:
            status["connected"] = False

    task = asyncio.create_task(runner())
    return {"message": "Conexão iniciada", "profile": username}

@app.post("/api/disconnect")
async def disconnect():
    global client, task
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass
    if task and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    client = None
    task = None
    if battle_started_at:
        salvar_batalha()
    status.update({
        "connected": False, "message": "Desconectado",
        "battle_active": False, "battle_opponent": None,
        "battle_my_score": None, "battle_opponent_score": None
    })
    return {"message": "Desconectado"}
