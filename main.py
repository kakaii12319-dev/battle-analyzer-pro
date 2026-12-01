
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from TikTokLive import TikTokLiveClient
from TikTokLive.events import ConnectEvent, GiftEvent, CommentEvent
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
status = {"connected": False, "profile": None, "message": "Aguardando conexão"}

@app.get("/")
def home():
    return {"app": "Battle Analyzer Pro", "status": status}

@app.get("/api/status")
def get_status():
    return status

@app.get("/api/events")
def get_events():
    return events[-50:]

@app.post("/api/connect")
async def connect(data: dict):
    global client, task

    username = data.get("username", "jvdo71").replace("@", "").strip()
    if not username:
        return {"error": "Informe um perfil"}

    if task and not task.done():
        return {"error": "Já existe uma conexão ativa"}

    client = TikTokLiveClient(unique_id="@" + username)
    status.update(connected=False, profile=username, message="Conectando...")

    @client.on(ConnectEvent)
    async def on_connect(event):
        status.update(connected=True, message="LIVE conectada!")

    @client.on(GiftEvent)
    async def on_gift(event):
        gift = event.gift
        if gift:
            events.append({
                "type": "gift",
                "user": event.user.nickname,
                "gift": gift.name,
                "count": event.repeat_count
            })

    @client.on(CommentEvent)
    async def on_comment(event):
        events.append({
            "type": "comment",
            "user": event.user.nickname,
            "comment": event.comment
        })

    task = asyncio.create_task(client.start())
    return {"message": "Conexão iniciada", "profile": username}

@app.post("/api/disconnect")
async def disconnect():
    global client, task
    if client:
        await client.disconnect()
    client = None
    task = None
    status.update(connected=False, message="Desconectado")
    return {"message": "Desconectado"}
